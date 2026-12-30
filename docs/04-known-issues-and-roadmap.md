# 已知问题、后续路线与版本记录

> **2026-12-30 晚更新**：画质根因已定位、条码实测已完成，详见 [`05-image-quality-and-barcode.md`](05-image-quality-and-barcode.md)。本文件保留整体路线与版本时间线。

## 1. 已知问题

### 1.1 画质（根因已定位，未修）

- 画面**偏暗、有竖条纹、发虚**，部分场景上下颠倒；三档分辨率下表现一致。
- **主因（实锤）**：OV5640 是 AF 模组，官方例程用 USR 按键触发 `OV5640_auto_focus()`；当前 `firmware/src/hal_entry.c` 被换成极简 LED 版后按键监听与 AF 触发全被删，`camera_init()` 只加载 AF 固件、**从不触发对焦**，镜头一直停在默认位置。这是历次"离焦发虚"和条码识别失败的共同根因。
- **竖条纹**：时间稳定的列固定模式偏置（8 帧列残差互相关均值 0.699），源于采集链（OV5640 列读出 / MIPI 2-lane 交织 / VIN 的 YCbCr→RGB565 转换）。`color_space_convert_bypass=0` 且配全套 YC→RGB 系数，VIN 输出确为 RGB565；已排除字节序错位与 50 Hz 工频闪烁。PC 端列偏置标定可降 68%，但不解决根因。
- **其他配置问题**：`0x3406=0x01` 手动 AWB 增益锁死与 `0x5001=0xA3` 自动 AWB 冲突、`0x3820=0x41` 开 vflip、`0x5302=0x5f` 强降噪、AEC 增益上限 8x、软件隔点最近邻抽样。
- **不是**传输链路或 PC 解码问题：26 fps、`incomplete=0`，PC 端 `<u2` 小端 RGB565 与官方 LCD 逐行 memcpy 路径一致。
- 修复方向见 [`05-image-quality-and-barcode.md`](05-image-quality-and-barcode.md) 第 5 节；第一步是触发 AF 并用 ISP 彩条（`camera_init(true)`，`0x503D=0x80`）做二分验证。

### 1.2 发送端硬阈值（未修）

- 每帧分片数超过 110~172 之间某个值后，每片耗时从 0.35 ms 退化到约 3.5 ms，绝对发送速率锁死在 0.36~0.43 MB/s。
- 线索：`g_ether0_tx_descriptor_array0/1[3+1]`（每队列 3 个 TX 描述符）、12 个 1536 B ether buffer、`LWIP_NO_TX_THREAD` 同步发送、`sendto` 失败 1 ms 重试、`RT_LWIP_PBUF_NUM=256`。
- **结论**：当前发送架构下 QVGA 320×240 是唯一可用工作点；要提高分辨率必须先修发送端，选中间分辨率无效（400×300 已证伪）。

### 1.3 使用侧注意

- 板子刚上线时订阅可能失效，`TSUB` 必须每 0.5 s 重发。
- 烧录完成后必须"松开 USR + 按 RST"回应用模式，否则板子一直停在 USB Boot，网络侧零公告。
- USB CDC 链路保留为回退，但仅 1.6 fps，不适合实时查看。
- **官方 USR 键原本用于对焦**，当前固件未监听该按键；改固件前按 USR 不会有画面变化。
- 诊断工具 `detect_barcode_live.py` / `barcode_tune_helper.py` 与 `pc_udp_viewer.py` 共用 UDP 50000，不能同时运行。

### 1.4 条码识别（进行中，未达稳定识别）

- 三轮实测：仿真标定、第一轮真机、第二轮真机 + 实时调参窗口。尺寸与亮度在第二轮已达标（条码约 186 px ≈1.9 px/module，mean 110.1），**唯一剩余瓶颈是对焦锐度**（实测 focus 54.65，标定阈值 66，差约 15~20%）。
- 约 11000 帧调参窗口中出现 1 次 zbar 命中（`CODE128`，payload 为空，frame 2372），属疑似误报/部分解码，不算稳定识别。
- 几何硬约束：EAN-13 需 115 modules，QVGA 320 px 宽 → 每模块最多 2.78 px，条码须占画幅 72%~100%。
- 详见 [`05-image-quality-and-barcode.md`](05-image-quality-and-barcode.md) 第 4 节。

## 2. 后续路线（按当前收益排序）

**A. 先修对焦与拍摄条件（P0，投入产出比最高）**
1. 恢复官方按键 AF 逻辑或上电后自动触发一次 `OV5640_auto_focus()`；
2. 补光、正对镜头、把条码放大到 ≥190 px；
3. 用 `barcode_tune_helper.py` 看实时 focus / 宽度 / 对比 / 解码结果，验收：focus ≥66 且出现非空 payload 稳定命中。

**B. 画质根因验证与配置修复（P1）**
1. `camera_init(true)` 打开 ISP 八色彩条做二分定位；
2. 修 AWB（`0x3406`）、亮度/降噪配置，PC 端 `cv2.flip` 处理倒置；
3. PC 端列偏置标定，或关 VIN dithering / 检查隔行场配置 / 2-lane 单 lane 对照；
4. 抽样改 2×2 平均或传感器 scaling 直出 QVGA。

**C. 修发送端后再提分辨率（P2，需更高清晰度时）**
1. `hal_data.c` / `configuration.xml`：TX 描述符 3 → 16~32，ether buffer 12 → 32；
2. 去掉 `LWIP_NO_TX_THREAD`，启用异步 TX 线程；
3. `cam_eth_stream.c` 的 `send_frame()` 去掉 `rt_thread_mdelay(1)` 重试惩罚，改为让 lwIP 背压；
4. `RT_LWIP_PBUF_NUM` 256 → 512；
5. 再试 400×300 乃至 VGA，每轮需 USR+RST 烧录实测。

**D. 换协议/压缩**：MJPEG 或灰度/YUV 降低每帧字节数，可在不扩发送端的前提下提升分辨率；需 PC 端解码适配。

**E. 维持现状**：QVGA 26 fps 稳定工作，适合实时监控/教学演示。

## 3. 版本记录（时间线）

| 阶段 | 内容 | 结果 |
|---|---|---|
| 方案调研 | A(OpenMV+SD) / B(USB CDC) / C(UVC) 三方案；无 SD 卡否决 A，选 B | — |
| SDK demo | 新增 `cam_usb_stream.c/.h`、`pc_viewer.py`；`usb_pcdc.c` 加钩子 | 编译通过 |
| USB FS 烧录 | 安装 RFP V3.19，USB Boot 成功，应用 CDC `045B:5310` | 31 KB/s / 0.2 fps |
| 切 USB HS | `g_basic0_cfg` + XML 改 HS/USB_IP1，P413 拉高 | 118~238 KB/s / 1.5~1.6 fps |
| 瓶颈分析 | 4 种读法吞吐一致，定位 `usbser.sys` 4096 B URB / 16 ms | 结论：换链路 |
| 以太网方案 | 合并 ETH/lwIP 配置，新增 `cam_eth_stream.c/.h`、`pc_udp_viewer.py`、`probe_udp_stream.py` | 编译通过 |
| 以太网跑通 | 修采集门控 + 持续订阅 + `diag_udp.py` 诊断 | **26.18 fps / 3961 KB/s** |
| VGA 实验 | `DOWNSAMPLE=1`，缓冲移 SDRAM，hex CRC `AD354D33` | 0.70 fps，不实用 |
| 400×300 实验 | 任意比例抽样，缓冲回片上 RAM，hex CRC `83D4CC07` | 1.50 fps，证伪 |
| **稳妥收尾** | 源码与固件回退 QVGA，hex md5 `91218ea…` / CRC `C1A4B4BA` | **25.05 fps / 3789.7 KB/s**，实时窗口稳定 26~27.6 fps |
| GitHub 仓库 | 建 `Exxfire/titan-mini-camera-stream`，推 63 文件，`68260e1`；23:04 改公开 | 可作后续工作基线 |
| 竖纹定位 | 8 帧 VGA 列残差互相关 0.699，列模板相减降 68% | 判定为采集侧列固定模式偏置，非传输 |
| 条码仿真 | 自写 EAN-13 + 实测画质退化，12 种子 | 模块 ≥2 px 时 12/12；离焦与几何是硬约束 |
| 条码真机一轮 | `detect_barcode_live.py` 抓 60 帧 + 14 变体 + 288 组合 | 0 命中；条码仅 58 px、离焦、倾斜 |
| 画质根因排查 | 比对官方 `hal_entry.c.orig` 与当前固件 | **AF 从未触发**，解释离焦与 0 命中 |
| 条码真机二轮 | 改善灯光/取景，60 帧 + 2940 组合 + 调参窗口 | focus 54.65（阈值 66），1 次空 payload 命中；只差 15~20% 锐度 |

## 4. 当前交付状态

- 板子运行 QVGA 以太网 UDP 固件，DHCP `192.168.31.98`；
- `python host/pc_udp_viewer.py --ip 192.168.31.98` 可实时查看，窗口标题 `titan mini ov5640 (UDP)`，按 q / ESC 退出；
- 诊断工具：`host/detect_barcode_live.py`（批量抓帧+多预处理解码）、`host/barcode_tune_helper.py`（实时调参窗口）；依赖 `pyzbar` 见 `host/requirements.txt`；
- 可用固件 `firmware/prebuilt/rtthread.qvga.hex`，源码 `firmware/src/`，SDK 补丁 `firmware/sdk-patches/`；
- 历史版本与原始日志在 `archive/`，代表性抓帧在 `samples/`（含列校正效果、二轮亮场、调参命中帧）。

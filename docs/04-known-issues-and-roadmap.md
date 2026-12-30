# 已知问题、后续路线与版本记录

## 1. 已知问题

### 1.1 画质（未修）

- 画面**偏暗、有竖条纹**，部分场景上下颠倒；三档分辨率下表现一致。
- 定位：OV5640 曝光/寄存器表 + VIN/CEU 采集侧的固定模式噪声或数据对齐问题，**不是**传输链路问题。
- 修复方向：动 `libraries/Common/ports/mipicsi_camera/camera_layer_config.h` 的 OV5640 寄存器表（曝光 `0x3500~`、输出尺寸 `0x3808/0x380a`、时钟 `0x3035/0x3036/0x3037` 等）与 CEU 采集格式；PC 端临时可做提亮/翻转，但不解决根因。

### 1.2 发送端硬阈值（未修）

- 每帧分片数超过 110~172 之间某个值后，每片耗时从 0.35 ms 退化到约 3.5 ms，绝对发送速率锁死在 0.36~0.43 MB/s。
- 线索：`g_ether0_tx_descriptor_array0/1[3+1]`（每队列 3 个 TX 描述符）、12 个 1536 B ether buffer、`LWIP_NO_TX_THREAD` 同步发送、`sendto` 失败 1 ms 重试、`RT_LWIP_PBUF_NUM=256`。
- **结论**：当前发送架构下 QVGA 320×240 是唯一可用工作点；要提高分辨率必须先修发送端，选中间分辨率无效（400×300 已证伪）。

### 1.3 使用侧注意

- 板子刚上线时订阅可能失效，`TSUB` 必须每 0.5 s 重发。
- 烧录完成后必须"松开 USR + 按 RST"回应用模式，否则板子一直停在 USB Boot，网络侧零公告。
- USB CDC 链路保留为回退，但仅 1.6 fps，不适合实时查看。

## 2. 后续路线

**A. 修发送端后再提分辨率（推荐若需更高清晰度）**

1. `hal_data.c` / `configuration.xml`：TX 描述符 3 → 16~32，ether buffer 12 → 32；
2. 去掉 `LWIP_NO_TX_THREAD`，启用异步 TX 线程；
3. `cam_eth_stream.c` 的 `send_frame()` 去掉 `rt_thread_mdelay(1)` 重试惩罚，改为让 lwIP 背压；
4. `RT_LWIP_PBUF_NUM` 256 → 512；
5. 再试 400×300 乃至 VGA，每轮需 USR+RST 烧录实测。

**B. 修画质**：按 1.1 方向动寄存器表与 CEU 配置，不改传输。

**C. 换协议/压缩**：MJPEG 或灰度/YUV 降低每帧字节数，可在不扩发送端的前提下提升分辨率；需 PC 端解码适配。

**D. 维持现状**：QVGA 26 fps 稳定工作，适合实时监控/教学演示。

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
| **稳妥收尾（当前）** | 源码与固件回退 QVGA，hex md5 `91218ea…` / CRC `C1A4B4BA` | **25.05 fps / 3789.7 KB/s**，实时窗口稳定 26~27.6 fps |

## 4. 当前交付状态

- 板子运行 QVGA 以太网 UDP 固件，DHCP `192.168.31.98`；
- `python host/pc_udp_viewer.py --ip 192.168.31.98` 可实时查看，窗口标题 `titan mini ov5640 (UDP)`，按 q / ESC 退出；
- 可用固件 `firmware/prebuilt/rtthread.qvga.hex`，源码 `firmware/src/`，SDK 补丁 `firmware/sdk-patches/`；
- 历史版本与原始日志在 `archive/`，代表性抓帧在 `samples/`。

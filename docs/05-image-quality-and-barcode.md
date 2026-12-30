# 画质诊断与条码识别实测记录（2026-12-30 晚）

本文件是**最新进展与待解决问题**的交接底稿。所有数字均来自真机实测或基于实测参数的标定，未改动固件（QVGA 26 fps 工作点保持不变）。

## 结论速览

- **画质差的主因已定位，且属于使用方式问题**：OV5640 是 AF 模组，官方例程用 USR 按键触发自动对焦；当前工程把 `hal_entry.c` 换成极简版后，**`OV5640_auto_focus()` 从未被调用**，镜头一直停在默认位置。
- 竖条纹是**时间稳定的列固定模式偏置**，源于采集链（OV5640 列读出 / MIPI 2-lane 交织 / VIN 的 YCbCr→RGB565 转换），与 UDP 传输、PC 端解码无关。
- 传输与解码侧**已排除**：26 fps、`incomplete=0`，PC 端 `<u2` 小端 RGB565 与官方 LCD 显示路径完全一致。
- 条码识别三轮实测：尺寸、亮度已达标，**剩余瓶颈是对焦锐度（约差 15~20%）**；实时调参窗口出现过 1 次 zbar 命中但为空 payload，尚未形成稳定识别。

---

## 1. 画质根因：自动对焦从未触发（实锤）

| 项 | 证据 |
|---|---|
| 官方例程 | `archive/sdk-originals/hal_entry.c.orig` 中 `KEY_PIN = BSP_IO_PORT_02_PIN_01`（USR），主循环检测按键后调 `OV5640_auto_focus()`，600 ms 后检查 `0x3029 == 0x10` 再写 `0x3022 = 0x06` 释放 |
| 官方说明 | SDK 工程 `README_zh.md`：「通过按下usr按键可以实现对画面的对焦」 |
| 当前工程 | `firmware/src/hal_entry.c` 只剩 LED 闪烁，按键监听与 AF 触发全部被删 |
| SDK 全局 | 只有 `project/Titan_Mini_npu_ai_face_detection/src/hal_entry.c:173` 调用 `OV5640_auto_focus()` |
| 初始化链 | `camera_init()` 内仅 `OV5640_af_init()` **加载 AF 固件**（`camera_layer.c:710`），不触发对焦；`cam_usb_stream.c:196` 调 `camera_init(false)` |

最小修复（`cam_usb_stream.c` 已 include `camera_layer.h`，无需新增声明）：

```c
if (camera_init(false) != FSP_SUCCESS) { /* ... */ }
OV5640_auto_focus();      /* 0x3022 = 0x03 */
rt_thread_mdelay(700);    /* 官方释放延时 600 ms */
```

更贴近官方的做法是把 `archive/sdk-originals/hal_entry.c.orig` 的按键 AF 段搬回来，按 USR 键对焦一次。

**与其他结论的呼应**：仿真标定显示合成 EAN-13 @1.9 px/module 在 `focus >= 66` 可解、`focus 54` 失败；真机第二轮条码带实测 `focus = 54.65`，正好卡在临界下方约 15~20%。触发 AF 大概率能一次补上这段锐度，是投入产出比最高的一步。

## 2. 其他已确认的配置/使用问题

| 现象 | 位置 | 建议 |
|---|---|---|
| 上下颠倒 | `camera_layer.c:455` `0x3820 = 0x41` 开 sensor vflip | PC 端 `cv2.flip(img, 0)`（工具已内置 vflip 变体），或改 `0x3820` |
| 偏红棕、白平衡不自适应 | `camera_layer.c:501` `0x3406 = 0x01` 手动 AWB 增益锁在 `0x0680/0x0400/0x0600`，而 `:605` `0x5001 = 0xA3` 又开自动 AWB | 把 `0x3406` 置 0，让自动 AWB 生效 |
| 欠曝、发糊 | 全局均值仅 30~45、p99 87~180；AEC 开（`0x3a00 = 0x3c`）但增益上限 8x（`0x3a19 = 0x80`）；`:525` `0x5302 = 0x5f` 强降噪；`CAMERA_CONFIG_BRIGHTNESS = ZERO` | 补光收益最大；其次 `CONFIG_BRIGHTNESS_PLUS_2`、`0x5302` 回 `0x3f` |
| 摩尔纹/混叠 | `cam_usb_stream.c:151` `build_frame()` 隔点最近邻抽样 | 改 2×2 平均，或让传感器 scaling 直接出 QVGA（改 `0x3808/0x380a`） |

## 3. 竖条纹定量定位

- 8 帧 VGA 抓帧的列残差（去低频光照渐变后）互相关均值 **0.699**，前三帧达 **0.99** → 时间稳定的列偏置，不是随机噪声。
- 短尺度列噪声 std 约 **1.0~1.3**；暗区/亮区列残差 std 同为 1.25 → 加性偏置，暗部相对更显眼，**欠曝是放大器而非成因**。
- 用 8 帧均值估列模板后相减：短尺度列噪声 **1.026 → 0.325（降 68%）**；另一组测量 `colres_std 1.29 → 0.49`。效果见 `samples/vga_640x480_colcorrected.png`。
- 主导周期约 **10~11 源像素**，QVGA 隔点抽样后变 **5.5 px**；奇偶列均值差 ~0、2 像素周期 FFT 能量 ~0。
- **排除**：YUYV 误当 RGB565 的字节序错位（`captured_frame_be.png` 那种彩虹噪点才是错字节序，正常应为 `<u2` 小端）；50 Hz 工频闪烁（那是横纹）；UDP 传输（三档分辨率表现一致）。
- 关键配置：`camera_layer.c:495` `0x4300 = 0x32`（YUV422 YUYV）、`:491` `0x300e = 0x44`（2 lane）、`:499` `0x5000 = 0xa7`；`common_data.c` 中 `color_space_convert_bypass = 0` 且配全套 YC→RGB 系数（`y_mul = 4767` 等），`dithering_mode = WITH_ADDITION`、`yuv444_conversion = INTERPOLATE`、`interlace_mode = ODD_EVEN_FIELD_CAPTURE`（而 OV5640 逐行输出）、`VIN_CFG_IMAGE_STRIDE = 640`。

## 4. 条码识别实测时间线

| 轮次 | 条件 | 结果 |
|---|---|---|
| 仿真标定 | 自写 EAN-13（6901234567892），按实测画质退化：亮度压到 [20,65]、实测列偏置模板、上下翻转、QVGA 2× 抽样、噪声；12 随机种子 | 模块宽 ≥2 px 时 12/12 成功；**杀手是离焦模糊与几何余量**，竖纹/欠曝/颠倒/噪声在实测幅度下都不影响 |
| 第一轮真机 | 60 帧，mean 31.3，p1/p99 = 0/173，列模板 std 2.03 | 14 变体 × 60 帧 + 288 种旋转/放大组合 = **0 命中**。条码仅约 58×15 px（0.6 px/module，需 ≥190 px 宽），离焦、倾斜约 20°、上下颠倒 |
| 第二轮真机 | 调整取景/灯光后 60 帧：mean **110.1**、p99 253（标签区 p10/p90 = 193/247），条码约 **186 px ≈1.9 px/module** | 14 变体 × 60 帧 + 2940 种组合仍 **0 命中**；zbar 触发 PDF417 assertion，说明已检测到条空特征。尺寸与亮度已达标，只剩锐度 |
| 实时调参窗口 | `host/barcode_tune_helper.py` 持续订阅 UDP，显示目标框(190×60)、focus 分数(阈值 60)、宽度/对比/亮度与实时解码 | 约 11000 帧中出现 **1 次 zbar 命中**：`*** DECODED: CODE128  (frame 2372) ***`，payload 为空，存 `samples/barcode_tune_hit_001.png`。属疑似误报/部分解码，**尚不能算稳定识别** |

几何硬约束：EAN-13 需 115 modules，QVGA 320 px 宽 → 每模块最多 2.78 px，条码须占画幅 72%~100%，必须贴很近且对焦清晰。26 fps 帧率不是瓶颈。

## 5. 待解决问题清单（后续工作起点）

| 优先级 | 事项 | 验收判据 |
|---|---|---|
| **P0** | 触发自动对焦（恢复按键 AF 或上电自动一次），重新烧录实测 | 条码带 focus 从 54.65 升到 ≥66；`barcode_tune_helper` 出现非空 payload 的稳定命中 |
| **P0** | 补光 + 正对镜头 + 距离调整，配合调参窗口 | 条码 ≥190 px、条空动态范围 >100 灰级、无倾斜 |
| P1 | 二分验证画质归属：把 `camera_init(false)` 改成 `camera_init(true)` 打开 `0x503D = 0x80` ISP 八色彩条 | 彩条干净 → 问题在传感器/镜头/曝光；彩条也带条纹偏暗 → 问题在 VIN/CEU 转换 |
| P1 | 修 AWB（`0x3406`）、亮度/降噪配置，PC 端 `cv2.flip` 处理倒置 | 画面不偏红棕、mean 提升到 80~120、方向正确 |
| P1 | PC 端列偏置标定（零硬件改动，已验证降 68%），或关 VIN dithering / 检查隔行场配置 / 2-lane 单 lane 对照 | 列残差 std <0.5，细密竖纹肉眼不可见 |
| P2 | 抽样改 2×2 平均或传感器 scaling 直出 QVGA | 摩尔纹消失、条码模块边缘更干净 |
| P2 | 若要提分辨率，仍按发送端硬阈值路线修（TX 描述符 3→16~32、ether buffer 12→32、开异步 TX 线程、去掉 1 ms 重试、`RT_LWIP_PBUF_NUM` 256→512） | 400×300 或 VGA 达到实用帧率 |

## 6. 新增工具用法

```bash
pip install -r host/requirements.txt      # 需 pyzbar（本机已装）

# 批量抓帧 + 14 种预处理跑 pyzbar / QR 检测
python host/detect_barcode_live.py --ip 192.168.31.98 --frames 60 --out frames_barcode

# 实时调参窗口（q/ESC 退出，s 存帧，命中自动存 HIT_*.png）
python host/barcode_tune_helper.py --ip 192.168.31.98
```

> 注意：`detect_barcode_live.py` 与 `barcode_tune_helper.py` 都会占用 UDP 50000，运行前先停掉 `pc_udp_viewer.py`。

原始日志在 `archive/logs/barcode_live_run.log`、`barcode_live_run2.log`、`barcode_tune_helper.log`。

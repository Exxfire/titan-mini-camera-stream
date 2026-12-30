# Titan Mini (RA8P1) OV5640 摄像头采集与网络推流

把 OV5640（MIPI-CSI 排线）接到 RT-Thread Titan Mini 开发板，从 VIN/CEU 拿到 RGB565 帧，通过板载千兆以太网用 UDP 推到局域网 PC 实时显示；同时保留 USB CDC 直传链路作为回退。

**仓库地址**：https://github.com/Exxfire/titan-mini-camera-stream （默认分支 `main`）

**当前代码版本 = QVGA 320×240 以太网 UDP 版（可用工作点）**
实测 **25~27 fps / 约 3.9 MB / s，`incomplete=0`**，相比 USB CDC 的 1.6 fps 提升约 **16 倍**。板子 DHCP 地址 `192.168.31.98`，PC `192.168.31.103`，网关 `192.168.31.1`。

> **最新进展（2026-12-30 晚）**：画质根因已定位为「自动对焦从未触发」，竖条纹确认为采集侧列固定模式偏置；三轮条码实测后，尺寸与亮度已达标，剩余瓶颈是对焦锐度（差约 15~20%）。详见 [`docs/05-image-quality-and-barcode.md`](docs/05-image-quality-and-barcode.md) 的**待解决问题清单**，后续工作从该清单的 P0 开始。

---

## 1. 硬件与环境

| 项 | 说明 |
|---|---|
| 开发板 | RT-Thread Titan Mini，Renesas RA8P1（`R7KA8P1KFLCAC`），Cortex-M85 |
| 摄像头 | OV5640，**MIPI-CSI 排线**，原生输出 VGA 640×480 RGB565 |
| 存储 | **无 SD 卡**（因此 OpenMV 默认存卡方案不可用） |
| 网络 | 板载 RTL8211F 千兆以太网，接路由器，与 PC 同局域网 |
| USB | USB-DEV（Type-C）用于 USB Boot 烧录 / CDC ACM 应用口；P413 控制 USBHS 通道 |
| SDK | `sdk-bsp-ra8p1-titan-mini`（RT-Thread + Renesas FSP），工程 `project/Titan_Mini_display_camera_mipi_csi` |
| 工具链 | `arm-gnu-toolchain-13.3`（`RTT_EXEC_PATH` 指向其 `bin`） |
| 烧录 | Renesas Flash Programmer V3.19（`rfp-cli`），USB Boot 2-wire UART |
| PC 端 | Python 3 + `pyserial` + `numpy` + `opencv-python`（见 `host/requirements.txt`） |

---

## 2. 成果速览：实测性能

| 链路 / 分辨率 | 帧率 | 吞吐 | 每帧数据 | 分片/帧 | 备注 |
|---|---|---|---|---|---|
| USB CDC（FS） | ~0.2 fps | ~31 KB/s | 153600 B | — | 初始状态 |
| USB CDC（HS，切 USB_IP1） | 1.5~1.6 fps | 118~238 KB/s | 153600 B | — | `usbser.sys` 瓶颈 |
| **以太网 UDP 320×240（当前）** | **26.18 fps** | **3961 KB/s** | 153600 B | 110 | 回退后复测 25.05 fps / 3789.7 KB/s |
| 以太网 UDP 400×300 | 1.50 fps | 355.9 KB/s | 240000 B | 172 | 中间档，证伪 |
| 以太网 UDP 640×480 | 0.70 fps | 431.8 KB/s | 614400 B | 439 | VGA，不实用 |

QVGA 每帧 110 个 1412 B 分片（< 1500 MTU）；实时窗口连续 360 帧稳定在 26.0~27.6 fps、`gaps=0`。完整分析见 [`docs/03-benchmarks.md`](docs/03-benchmarks.md)。

**方案演进**：A（OpenMV + SD 卡）→ 因无 SD 卡否决；B（USB CDC 直传，最初选定）→ 受 `usbser.sys` 限制只有 1.6 fps；C（UVC/MJPEG）备选未采用；最终改走**以太网 UDP 推流**，并保留 B 作为回退链路。

---

## 3. 快速开始

### 3.1 准备 SDK 工程

本仓库**不包含** SDK 本体（第三方 BSP，体积大且有自己的许可）。在 SDK 根目录 `$SDK` 下操作：

```bash
# 0) 克隆本仓库（若尚未克隆），REPO 指向本地仓库根目录
git clone https://github.com/Exxfire/titan-mini-camera-stream.git
REPO="$PWD/titan-mini-camera-stream"

# 1) 应用 SDK 补丁（路径均相对 SDK 根目录）
cd "$SDK"
patch -p1 < "$REPO/firmware/sdk-patches/01-usb_pcdc.patch"
patch -p1 < "$REPO/firmware/sdk-patches/02-hal_data_usbhs.patch"
patch -p1 < "$REPO/firmware/sdk-patches/03-configuration_xml.patch"

# 2) 复制应用源码到工程的 src/
cp "$REPO"/firmware/src/* "$SDK/project/Titan_Mini_display_camera_mipi_csi/src/"

# 3) 用参考配置覆盖工程配置（已启用 ETH / lwIP / SAL / POSIX / USB PCDC）
PRJ="$SDK/project/Titan_Mini_display_camera_mipi_csi"
cp "$REPO/firmware/sdk-patches/current-dot-config" "$PRJ/.config"
cp "$REPO/firmware/sdk-patches/current-rtconfig.h" "$PRJ/rtconfig.h"
```

配置改动的准确清单见 [`firmware/sdk-patches/README.md`](firmware/sdk-patches/README.md)。

### 3.2 编译

```bash
cd "$SDK/project/Titan_Mini_display_camera_mipi_csi"
RTT_EXEC_PATH="D:/RT-ThreadDev/tools/arm-gnu-toolchain-13.3/bin" scons -j4
# Windows PowerShell：
$env:RTT_EXEC_PATH="D:\RT-ThreadDev\tools\arm-gnu-toolchain-13.3\bin"; scons -j4
```

当前版本资源占用：RAM 1,337,840 B（约 69.8%）、FLASH 261,300 B。产物 `rtthread.hex` 应与 [`firmware/prebuilt/rtthread.qvga.hex`](firmware/prebuilt/rtthread.qvga.hex) 一致（md5 `91218eaed995e32fbf964a9128ee46c6`，RFP CRC `C1A4B4BA`）。

### 3.3 烧录（USB Boot）

```bash
bash tools/flash_rfp.sh            # 默认烧工程 rtthread.hex
HEX=<path/to/other.hex> bash tools/flash_rfp.sh   # 可指定固件
```

物理时序（板上只有 **USR** 和 **RST** 两颗按键，没有独立的 BOOT 键）：

1. **按住 USR 不放** → 短按一下 **RST** 并松开 → USR 再保持 1~2 秒；
2. 判据：设备管理器出现 `USB 串行设备 (COMx)`，硬件 ID 含 **`VID_045B&PID_0261`**（RA USB Boot CDC）；脚本检测到此口后自动擦写+校验；
3. 烧录完成后**松开 USR，再按一下 RST**（或重新上电）回正常应用模式；
4. 正常模式下应用 CDC 为 `VID_045B&PID_5310`；以太网口 DHCP 上线（实测 `192.168.31.98`）。

详见 [`docs/01-setup-and-flash.md`](docs/01-setup-and-flash.md)。

### 3.4 PC 端查看画面

```bash
pip install -r host/requirements.txt

# 实时窗口（自动发现板子；也可 --ip 指定）
python host/pc_udp_viewer.py --ip 192.168.31.98
# 窗口内按 q / ESC 退出；--seconds N 自动退出；--save DIR --save-every N 抓帧

# 帧率/丢帧测量
python host/probe_udp_stream.py --wait 300 --seconds 20

# 双向单播诊断（判断订阅是否到达板子）
python host/diag_udp.py
```

> **重要**：板子刚上线时可能还没就绪，订阅必须**每 0.5 秒重发**。`pc_udp_viewer.py` 和 `probe_udp_stream.py` 已实现持续订阅；若自己写接收端，只发一次 `TSUB` 很可能拿到零帧。

USB CDC 回退链路：`python host/pc_viewer.py --port COM3`（RGB565 小端，**不要**加 `--swap`）。

### 3.5 画质 / 条码诊断工具

```bash
python host/detect_barcode_live.py --ip 192.168.31.98 --frames 60 --out frames_barcode
python host/barcode_tune_helper.py --ip 192.168.31.98
```

前者批量抓 60 帧并跑 14 种预处理的 pyzbar / QR 解码；后者是实时调参窗口，显示目标框、focus 分数（标定阈值 60）、条码宽度/对比/亮度与实时解码结果，`q`/`ESC` 退出、`s` 存帧、命中自动存 `HIT_*.png`。**两者与 `pc_udp_viewer.py` 共用 UDP 50000，不能同时运行。** 标定依据与实测数据见 [`docs/05-image-quality-and-barcode.md`](docs/05-image-quality-and-barcode.md)。

---

## 4. 协议

| 通道 | 内容 |
|---|---|
| UDP 50000 | `TDIS` 发现（PC 广播）→ `TCAM` 公告（板子，14 B）→ `TSUB` 订阅（PC 单播，需持续重发）→ `TFRM` 分片（板子） |
| 分片头 | `<4sIHH` 共 12 B：`TFRM` + 帧序号 + 分片序号 + 分片总数；payload 1400 B，整包 1412 B |
| 帧头 | `AA 55 AA 55` + `w,h,len,seq`（`<u2` 小端），共 16 B，位于第一片 payload 开头 |
| 像素 | RGB565 裸数据，`<u2` 小端，PC 端 reshape 后 `cv2.cvtColor(..., COLOR_BGR5652BGR)` |
| USB CDC | 同样的 16 B 帧头 + RGB565，串口字节流，靠 `AA55AA55` 同步 |

完整说明见 [`docs/02-protocol.md`](docs/02-protocol.md)。

---

## 5. 目录结构

```
titan-mini-camera-stream/
├── README.md                     本文件
├── docs/                         分主题文档
│   ├── 01-setup-and-flash.md     环境、配置改动、编译、烧录时序与坑
│   ├── 02-protocol.md            USB CDC 与 UDP 帧协议
│   ├── 03-benchmarks.md          实测数据与瓶颈定位
│   ├── 04-known-issues-and-roadmap.md  已知问题、后续路线、版本记录
│   └── 05-image-quality-and-barcode.md 画质诊断、条码实测、待解决问题清单（后续工作起点）
├── firmware/
│   ├── README.md                 源码放置映射
│   ├── src/                      板子侧应用源码（当前 QVGA 版本）
│   ├── sdk-patches/              对 SDK 的补丁与配置参考
│   └── prebuilt/                 当前 QVGA 固件 hex（可直接烧）
├── host/                         PC 端 Python 工具（含 detect_barcode_live / barcode_tune_helper）
├── tools/                        烧录 / 调试脚本
├── samples/                      代表性抓帧（含列校正、条码亮场、调参命中帧）
└── archive/
    ├── variants/                 历史分辨率版本源码
    ├── sdk-originals/            SDK 原始文件备份（补丁上下文）
    └── logs/                     关键编译/烧录/探测日志
```

---

## 6. 已知问题与后续方向

**已定位（未修）**

- **画质主因**：当前 `firmware/src/hal_entry.c` 是极简版，官方通过 USR 键触发 `OV5640_auto_focus()` 的逻辑被删，`camera_init()` 只加载 AF 固件，**镜头从未对焦** → 画面发虚、条码识别失败。这是 P0 待修项。
- **竖条纹**：时间稳定的列固定模式偏置（8 帧列残差互相关 0.699），来自 OV5640 列读出 / MIPI 2-lane 交织 / VIN YCbCr→RGB565 转换；PC 端列偏置标定可降 68%，但不解决根因。与传输链路、PC 解码（`<u2` 小端 RGB565，与官方 LCD 路径一致）无关。
- **其他配置**：`0x3406` 手动 AWB 增益与 `0x5001` 自动 AWB 冲突、`0x3820` 开 vflip 导致上下颠倒、`0x5302=0x5f` 强降噪、AEC 增益上限 8x、软件隔点抽样混叠。
- **条码识别现状**：二轮实测尺寸/亮度达标（186 px ≈1.9 px/module、mean 110.1），唯一瓶颈是 focus 54.65 vs 阈值 66；约 11000 帧调参窗口出现 1 次空 payload 的 `CODE128` 命中，尚非稳定识别。

**未解决 / 路线**

- **分辨率天花板**：存在位于 110~172 分片之间的"慢路径"硬阈值，超过后每片耗时从 0.35 ms 退化到约 3.5 ms。根因线索：`hal_data.c` 中每组 TX 队列仅 3 个描述符、12 个 1536 B ether buffer，叠加 `LWIP_NO_TX_THREAD` 同步发送与 `sendto` 失败后的 1 ms 重试。
- **要提分辨率必须先修发送端**（增大 TX 描述符/ether buffer、启用异步 TX 线程、去掉 1 ms 重试、`RT_LWIP_PBUF_NUM` 256→512），而不是选中间分辨率。中间档 400×300 已实测证伪。
- **下一步优先级**：P0 触发 AF + 补光/取景 → P1 ISP 彩条二分验证 + AWB/亮度/列校正 → P2 抽样与发送端改造。完整验收判据见 [`docs/05-image-quality-and-barcode.md`](docs/05-image-quality-and-barcode.md) 第 5 节。
- 路线与版本时间线见 [`docs/04-known-issues-and-roadmap.md`](docs/04-known-issues-and-roadmap.md)。

---

## 7. 说明与致谢

- 依赖 [RT-Thread](https://github.com/RT-Thread/rt-thread) 与 Renesas FSP / RA8P1 BSP，SDK 部分的修改以补丁形式提供，遵循上游原有许可。
- 本仓库仅收录本项目新增/修改的代码、脚本、文档与抓帧，不含 SDK 本体。
- 所有性能数字均来自真机实测，日志归档在 `archive/logs/`。

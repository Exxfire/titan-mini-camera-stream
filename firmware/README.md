# firmware/ —— 板子侧应用源码

本目录收录**本项目新增/修改**的 RT-Thread 应用源码，需放进 SDK 工程对应位置后编译。SDK 本体不在本仓库内。

## 文件映射

| 本仓库路径 | SDK 内目标路径（相对 `$SDK`） |
|---|---|
| `src/cam_usb_stream.c` / `.h` | `project/Titan_Mini_display_camera_mipi_csi/src/` |
| `src/cam_eth_stream.c` / `.h` | `project/Titan_Mini_display_camera_mipi_csi/src/` |
| `src/hal_entry.c` | `project/Titan_Mini_display_camera_mipi_csi/src/` |
| `sdk-patches/*.patch` | 在 `$SDK` 根目录 `patch -p1 < ...` |
| `sdk-patches/current-dot-config` | `project/Titan_Mini_display_camera_mipi_csi/.config` |
| `sdk-patches/current-rtconfig.h` | `project/Titan_Mini_display_camera_mipi_csi/rtconfig.h` |
| `prebuilt/rtthread.qvga.hex` | 可直接用 RFP 烧录，无需编译 |

## 模块职责

- **`cam_usb_stream.c/.h`**：采集线程 + 帧构建。调用 `camera_layer` 的 `camera_init()` / `camera_image_buffer_initialize()` / `camera_capture_start()` / `camera_capture_post_process()` / `camera_data_ready_buffer_pointer_get()`；`build_frame()` 从 VGA 640×480 源缓冲按 `CAM_USB_DOWNSAMPLE=2` 抽样成 QVGA 320×240，填 16 B 帧头后调用 `cam_eth_submit_frame()`；同时实现 USB CDC 的 TX 状态机与 `cam_usb_set_connected()` / `cam_usb_write_complete()` / `cam_usb_pump()` 三个钩子。
  - 注意：采集线程**无 `g_tx.connected` 门控**（以太网模式下该标志永远为 0，早期版本因此一帧都不采）。
- **`cam_eth_stream.c/.h`**：UDP 发现/公告/订阅/分片发送。`TDIS`/`TCAM`/`TSUB`/`TFRM`，分片头 `<4sIHH`，1400 B payload；帧缓冲 `CAM_ETH_BUF_MAX = 16 + 320*240*2`。
- **`hal_entry.c`**：入口，`CAM_USE_USB_STREAM=0`（默认以太网链路，USB 链路保留回退）、关闭 DCache、拉高 P413 选通 USBHS。
- **`sdk-patches/`**：见该目录 README。

## 编译

```bash
cd "$SDK/project/Titan_Mini_display_camera_mipi_csi"
RTT_EXEC_PATH="D:/RT-ThreadDev/tools/arm-gnu-toolchain-13.3/bin" scons -j4
```

产物 `rtthread.hex`。当前 QVGA 版本：RAM 1,337,840 B、FLASH 261,300 B，hex md5 `91218eaed995e32fbf964a9128ee46c6`。

## 分辨率切换（历史实验，均不推荐）

| 档位 | 改动 | 实测 |
|---|---|---|
| 320×240（当前） | `CAM_USB_DOWNSAMPLE=2`，缓冲在片上 RAM | 26 fps |
| 400×300 | 任意比例最近邻抽样（`CAM_OUT_W/H`），BUF_MAX=16+400*300*2 | 1.50 fps |
| 640×480 | `DOWNSAMPLE=1`，两个 614 KB 缓冲移到 `.sdram_noinit_nocache` | 0.70 fps |

历史源码在 `archive/variants/`。结论：当前发送架构下 QVGA 是唯一可用工作点，提分辨率需先修发送端（见 `docs/04-known-issues-and-roadmap.md`）。

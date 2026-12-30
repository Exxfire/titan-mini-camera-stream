# 环境搭建、编译与烧录

## 1. 硬件连接

| 连接 | 说明 |
|---|---|
| 摄像头 | OV5640 通过 **MIPI-CSI 排线**接板子 CSI 接口（不是 DVP / 并口） |
| USB-DEV | Type-C 数据线接 PC，用于 USB Boot 烧录与 CDC ACM 应用口 |
| 网口 | 网线接路由器，与 PC 同一局域网（实测板 `192.168.31.98`，PC `192.168.31.103/24`，网关 `192.168.31.1`） |
| 按键 | 板上只有 **USR**（USER/BOOT BUTTON）与 **RST**（RESET PUSH-BUTTON）两颗，见原理图第 13 页；**没有第三颗 BOOT 键**，USR 即 boot 键 |
| 供电 | USB-DEV 供电即可；MD 引脚不需要手动拉低，USB Boot 靠按键时序进入 |

无 SD 卡，因此 OpenMV 的默认存卡方案不可用；Flash 变体可行但本项目走直接推流。

## 2. 软件环境

```
D:/RT-ThreadDev/sdk/sdk-bsp-ra8p1-titan-mini/                 SDK 本体
  project/Titan_Mini_display_camera_mipi_csi/                 目标工程
D:/RT-ThreadDev/tools/arm-gnu-toolchain-13.3/bin              交叉工具链（RTT_EXEC_PATH）
C:/Program Files (x86)/Renesas Electronics/Programming Tools/
  Renesas Flash Programmer V3.19/rfp-cli.exe                  烧录 CLI
Python 3 + pyserial + numpy + opencv-python                   PC 端
```

- 无 pyocd 调试探针：USB-DEV 不是调试口，因此烧录只能走 **Renesas Flash Programmer 的 USB Boot**。
- Windows 自带 `usbser.sys` 足以驱动 CDC ACM，不需要额外 TypeA 驱动（曾担心 Code 39，实际未发生）。

## 3. SDK 工程改动

按 [`firmware/sdk-patches/README.md`](../firmware/sdk-patches/README.md) 应用 3 个补丁并覆盖配置；把 [`firmware/src/`](../firmware/src) 的 5 个文件复制到工程 `src/`。核心是：

1. `usb_pcdc.c` 增加摄像头 TX 钩子（该文件的 `usb_pcdc_app()` 独占 `R_USB_EventGet`，不能另起线程调 `R_USB_Write`）；
2. `hal_data.c` / `configuration.xml` 把 USB 从 FS/`USB_IP0` 切成 **HS/`USB_IP1`**；
3. `.config` / `rtconfig.h` 合并 `Titan_Mini_driver_eth` 的 Network/DFS 段，开启 ETH、lwIP 2.1.2、DHCP、SAL、NETDEV、POSIX、USB PCDC。
4. `hal_entry.c` 中 `CAM_USE_USB_STREAM=0`（以太网链路），关闭 DCache、拉高 P413 选通 USBHS。

## 4. 编译

```bash
cd "D:/RT-ThreadDev/sdk/sdk-bsp-ra8p1-titan-mini/project/Titan_Mini_display_camera_mipi_csi"
RTT_EXEC_PATH="D:/RT-ThreadDev/tools/arm-gnu-toolchain-13.3/bin" scons -j4
```

PowerShell 通道更稳定（Bash 下的编译进程曾卡死并触发文件删除保护）：

```powershell
Set-Location "D:\RT-ThreadDev\sdk\sdk-bsp-ra8p1-titan-mini\project\Titan_Mini_display_camera_mipi_csi"
$env:RTT_EXEC_PATH="D:\RT-ThreadDev\tools\arm-gnu-toolchain-13.3\bin"
scons -j4
```

产物 `rtthread.hex`。当前 QVGA 版：RAM 1,337,840 B（69.79%）、FLASH 261,300 B。

## 5. 烧录时序（关键）

```bash
bash tools/flash_rfp.sh                    # 检测 045B:0261 -> -auto 擦写+校验 -> -run
HEX=<path> bash tools/flash_rfp.sh         # 指定固件
bash tools/flash_rfp.sh --check            # 只检测 boot 口
```

1. **按住 USR 不放** → 短按一下 **RST** 并松开 → USR 继续保持 1~2 秒；
2. **就绪判据**：设备管理器「端口 (COM 和 LPT)」出现 `USB 串行设备 (COMx)`，硬件 ID 含 **`VID_045B&PID_0261`**（RA USB Boot CDC）。脚本用 pyserial 按 VID/PID 精确找口，避免误选 COM1 或幽灵 COM3；
3. 整个烧录过程中 USR 保持按住，脚本自动完成连接验证、擦除、写入、校验（日志 `rfp_flash.log`）；
4. 烧录完成后**松开 USR，再按一下 RST**（或拔插 USB-DEV 重新上电）回正常应用模式；
5. 应用模式判据：`045B:0261` 消失、板子网口灯亮、能 ping 通 DHCP 地址、收到 14 B `TCAM` 广播公告。应用 CDC 为 `VID_045B&PID_5310`。

> 踩过的坑：多次出现"烧录成功但板子仍停在 boot 模式"（COM4 仍是 `045B:0261`、ping 不通、零 `TCAM`），原因都是第 4 步没做。此时任何网络侧结论都无效。

## 6. 调试与常见问题

| 现象 | 原因 / 处理 |
|---|---|
| COM3 `VID_045B&PID_5310` 显示 Code 45 / `Present=False` | 应用 CDC 残留的幽灵设备，不能用来烧录；boot 就绪只认 `0261` |
| `hal_data.h` 找不到 | 建立 junction `rt-thread/libraries/ra/ra_cfg/ra_gen` 并复制 `configuration.xml` |
| 编译报 `*/` 相关错误 | `cam_usb_stream.c` 注释里出现嵌套 `*/`，已删 |
| `core_cm85.h` / DCache 相关报错 | 去掉相关 include，`hal_entry.c` 里关闭 DCache |
| USB 只有 0.2 fps | 未切 HS；改 `g_basic0_cfg` 与 XML 后 `objdump` 校验 `02 02 01 80` |
| 帧序号不递增 | 帧完成时补 `g_tx.seq++`；HS 实测 `0..7` 正常 |
| 以太网零分片 | 两个原因：① 采集线程被 `if (!g_tx.connected)` 门控（以太网下恒为 0）→ 已删除门控；② `TSUB` 只发一次且发在板子未就绪时 → 改为每 0.5 s 重发 |
| Windows 防火墙 | Public 网络类别下 UDP 50000 广播/单播未被拦，无需额外放行规则 |

`tools/flash_and_debug.sh` 与 `tools/debug.gdb` 是早期 pyocd/openocd 路线的遗留脚本，本机无探针，仅供参考。

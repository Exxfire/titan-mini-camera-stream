# SDK 补丁与配置改动

所有补丁路径相对 SDK 根目录 `$SDK = sdk-bsp-ra8p1-titan-mini`，用 `patch -p1 < <patch>` 或 `git apply -p1 < <patch>` 应用。原始文件备份在 `archive/sdk-originals/`。

## 补丁清单

| 补丁 | 目标 | 内容 |
|---|---|---|
| `01-usb_pcdc.patch` | `libraries/Common/ports/usb_pcdc/usb_pcdc.c` | 增加 3 个 extern 摄像头钩子；`USB_STATUS_CONFIGURED` 时 `cam_usb_set_connected(1)`、`USB_STATUS_SUSPEND` 时置 0；新增 `USB_STATUS_WRITE_COMPLETE` 分支调用 `cam_usb_write_complete()`；事件循环末尾调用 `cam_usb_pump()` 驱动发送状态机（不阻塞）。`usb_pcdc_app()` 独占 `R_USB_EventGet`，不能另起线程直接 `R_USB_Write`。 |
| `02-hal_data_usbhs.patch` | `FSPConfiguration/ra_gen/hal_data.c` | `g_basic0_cfg`：`.usb_speed` FS→**HS**，`.module_number` 0→**1**（USB_IP1）。`objdump` 校验字节 `02 02 01 80`。 |
| `03-configuration_xml.patch` | `FSPConfiguration/configuration.xml` | FSP 图形配置里同步把 `usb_speed` fs→hs、`usb_modulenumber` 0→1，避免重新生成 `hal_data.c` 时被覆盖。 |

工程目录下另有一份 `project/Titan_Mini_display_camera_mipi_csi/configuration.xml` 副本，改动内容相同；`ra_gen/hal_data.h` 找不到时，需要把 `rt-thread/libraries/ra/ra_cfg/ra_gen` 建 junction 并复制 `configuration.xml`。

## 配置改动（`.config` / `rtconfig.h`）

从 `Titan_Mini_driver_eth` 工程合并 Network / DFS / SAL 段，并开启 USB PCDC。相对原始配置**新增启用**的关键项：

```
# 以太网 / lwIP
CONFIG_BSP_USING_ETH=y            CONFIG_RT_USING_LWIP=y
CONFIG_RT_USING_LWIP212=y         CONFIG_RT_LWIP_DHCP=y
CONFIG_RT_LWIP_UDP=y              CONFIG_RT_LWIP_TCP=y
CONFIG_RT_LWIP_ICMP=y             CONFIG_RT_LWIP_IGMP=y
CONFIG_RT_LWIP_RAW=y              CONFIG_RT_LWIP_DNS=y
CONFIG_RT_LWIP_USING_PING=y       CONFIG_LWIP_NO_TX_THREAD=y
CONFIG_RT_USING_SAL=y             CONFIG_SAL_USING_LWIP=y
CONFIG_SAL_USING_POSIX=y          CONFIG_RT_USING_NETDEV=y
CONFIG_NETDEV_USING_AUTO_DEFAULT=y  CONFIG_NETDEV_USING_IFCONFIG=y
CONFIG_NETDEV_USING_PING=y         CONFIG_NETDEV_USING_NETSTAT=y

# USB CDC
CONFIG_BSP_USING_RA8P1_USB=y      CONFIG_BSP_USING_USB_PCDC=y

# DFS / POSIX（lwIP 与 SAL 的依赖）
CONFIG_RT_USING_DFS=y             CONFIG_RT_USING_DFS_V1=y
CONFIG_RT_USING_DFS_DEVFS=y       CONFIG_DFS_USING_POSIX=y
CONFIG_RT_USING_POSIX_SOCKET=y    CONFIG_RT_USING_POSIX_DEVIO=y
CONFIG_RT_USING_POSIX_FS=y        CONFIG_RT_USING_POSIX_POLL=y
CONFIG_RT_USING_POSIX_SELECT=y    CONFIG_DFS_USING_WORKDIR=y
```

`rtconfig.h` 中对应的关键数值：`RT_LWIP_PBUF_NUM 256`、`LWIP_NO_TX_THREAD`、`RT_LWIP_UDP_PCB_NUM 24`、`RT_MEMP_NUM_NETCONN 16`、`SO_REUSE 1`。完整当前配置见 `current-dot-config` 与 `current-rtconfig.h`。

> 注意 `LWIP_NO_TX_THREAD`（同步发送）是后续高分辨率掉帧的重要成因之一，见 `docs/03-benchmarks.md`。

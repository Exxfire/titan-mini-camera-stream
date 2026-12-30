# archive/ —— 历史版本与原始资料

| 目录 | 内容 |
|---|---|
| `variants/` | 各分辨率实验的源码：`cam_usb_stream.qvga.c`、`cam_eth_stream.qvga.c`（QVGA 320×240）、`cam_usb_stream.vga.c`、`cam_eth_stream.vga.c`（VGA 640×480，缓冲移到 SDRAM）。QVGA 版即当前 `firmware/src/` 的版本。 |
| `sdk-originals/` | 改动前的 SDK 文件备份：`.config.orig`、`rtconfig.h.orig`、`hal_entry.c.orig`、`usb_pcdc.c.orig`、`hal_data.c.fs_orig`、`configuration.xml.fs_orig`，以及 `.pre_eth` / `.pre_hs` 等中间版本。用于生成 `firmware/sdk-patches/` 的补丁上下文或回退。 |
| `logs/` | 关键真机日志：`rfp_flash.log`（烧录）、`scons_*.log`（各版本编译）、`probe_udp_final.log` / `probe_vga_run.log`（帧率探测）、`diag_udp_run.log`（双向诊断）、`viewer_udp_run.log` / `viewer_vga_run.log`（实时窗口）、`throughput_analysis.log`（USB CDC 读法对比）。 |

日志中的性能数字已汇总进 `docs/03-benchmarks.md`。原始大体积抓帧不在此处，仅 `samples/` 保留每个分辨率各一张代表帧。

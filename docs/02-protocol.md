# 帧协议与 PC 端解析

两种链路共用同一套帧头与像素格式，差别只在承载方式。

## 1. 帧头（16 B）

```
偏移  长度  字段        说明
0     4    magic        AA 55 AA 55
4     2    w            宽度，<u2 小端
6     2    h            高度，<u2 小端
8     4    len          像素数据字节数，<u4 小端
12    4    seq          帧序号，<u4 小端
16    len  pixels       RGB565 裸像素
```

PC 端按 `<u2` 小端解析；**不要**加 `--swap`（早期误判过字节序）。`cv2.cvtColor(img, cv2.COLOR_BGR5652BGR)` 转 BGR 显示。

QVGA 320×240：`len = 153600`，整帧含头 153616 B。

## 2. USB CDC 链路（回退方案）

- 板子侧表现为 CDC ACM 串口（`VID_045B&PID_5310`），波特率等 line coding 不影响实际 USB 传输速率。
- PC 端 `host/pc_viewer.py --port COM3` 以 `AA55AA55` 做流同步，按帧头长度读取并 reshape。
- 发送状态机：`cam_usb_set_connected(1/0)` 标记主机连接，`cam_usb_write_complete()` 在 `USB_STATUS_WRITE_COMPLETE` 时推进，`cam_usb_pump()` 在 `usb_pcdc_app()` 事件循环末尾被非阻塞调用。
- 瓶颈在 Windows `usbser.sys`：4096 B URB 固定约 16 ms 节奏，实测 FS ~31 KB/s → HS 118~238 KB/s → 1.5~1.6 fps。详见 [`03-benchmarks.md`](03-benchmarks.md)。

## 3. 以太网 UDP 链路（当前方案）

端口 **50000**，四种报文：

| 报文 | 方向 | 长度 | 作用 |
|---|---|---|---|
| `TDIS` | PC → 广播 | 4 B | 发现板子 |
| `TCAM` | 板 → PC | 14 B | 公告（含板子 IP 与分辨率信息），约每 1 s 一次 |
| `TSUB` | PC → 板（单播） | 4 B | 订阅，**必须每 0.5 s 重发** |
| `TFRM` | 板 → PC（单播） | 1412 B | 一个分片 |

`TCAM` 示例（hex）：`5443414d c0a81f62 4001f000 0200`，其中 `c0a81f62` = 192.168.31.98。

### 分片头（12 B，每个 `TFRM` 包开头）

```
struct.pack("<4sIHH", b"TFRM", frame_seq, frag_index, frag_count)
```

- payload 固定 **1400 B**（最后一片可能更短），整包 1412 B < 1500 MTU，避免 IP 分片；
- QVGA 每帧 153616 B → **110 片**（`count=110`，`1412*110 = 155320`，最后一片较短）；
- 帧头 16 B 位于第 0 片 payload 开头，之后是连续像素数据；
- PC 端按 `frame_seq` 聚合，收齐 `frag_count` 片后拼成完整帧；`incomplete` 统计未收齐的帧，`gaps` 统计帧序号跳变。

### 订阅语义（易踩坑）

板子只在 `g_streaming` 被 `TSUB` 置位后发帧；刚上电时可能尚未就绪，因此**单次订阅极易拿到零帧**。`host/pc_udp_viewer.py` 与 `host/probe_udp_stream.py` 均实现 0.5 s 周期重发；`host/diag_udp.py` 用同样的持续订阅做双向单播诊断，曾一次测出 62.9 MB / 44661 分片 / 约 27 fps，证明链路本身没问题。

PC 端 socket 设 `SO_REUSEADDR`、`SO_BROADCAST`，并将 `SO_RCVBUF` 提到 4 MB，防止高分辨率下内核丢包。

## 4. 关键参数速查

| 参数 | 值 |
|---|---|
| UDP 端口 | 50000 |
| 分片 payload | 1400 B |
| 分片头 | `<4sIHH`，12 B |
| 帧头 | `AA55AA55` + `w,h,len,seq`，16 B |
| 像素 | RGB565 小端 |
| 当前分辨率 | 320×240，110 片/帧 |
| 订阅周期 | 0.5 s |

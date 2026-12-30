/*
 * OV5640 MIPI-CSI -> UDP/Ethernet streaming for Titan Board Mini (RA8P1)
 *
 * Protocol (UDP, port 50000)
 *   "TDIS"  probe  : PC -> board (broadcast allowed); board answers unicast "TCAM"
 *   "TCAM"  announce: board -> 255.255.255.255, 14 bytes, PC reads board IP from src
 *   "TSUB"  subscribe: PC -> board; board records src IP/port as frame destination
 *   "TFRM"  fragment: board -> PC
 *            [0..3]  "TFRM"
 *            [4..7]  frame seq (uint32 LE)
 *            [8..9]  fragment index (uint16 LE)
 *            [10..11] fragment count (uint16 LE)
 *            [12..]  up to 1400 bytes of the raw stream (16B frame header + RGB565)
 *
 * DHCP is started explicitly with netdev_dhcp_enabled(); lwIP only sets the
 * NETDEV_FLAG_DHCP flag at init, it does not call dhcp_start() by itself.
 */

#include <rtthread.h>
#include <rtdevice.h>
#include "hal_data.h"         /* BSP_PLACE_IN_SECTION / BSP_ALIGN_VARIABLE */
#include <arpa/inet.h>        /* netdev's netdev_ipaddr.h: ip_addr_t, hton*, INADDR_BROADCAST */
#include <netdev.h>
#include <sys/socket.h>
#include <sys/time.h>         /* struct timeval for SO_RCVTIMEO */
#include <netinet/in.h>
#include "cam_eth_stream.h"

#define CAM_ETH_PORT        (50000U)
#define CAM_ETH_MTU         (1400U)          /* 12 + 1400 + 28 < 1500 MTU */
#define CAM_ETH_FRAG_HDR    (12U)
#define CAM_ETH_BUF_MAX     (16U + 640U * 480U * 2U)  /* VGA RGB565 + header */
#define CAM_ETH_STACK       (4096U)
#define CAM_ETH_PRIO        (20U)

#define CAM_ETH_MIN(a, b)   (((a) < (b)) ? (a) : (b))

/* 614416 B staging buffer -> SDRAM noinit section (on-chip RAM is tight). */
static uint8_t  g_net_buf[CAM_ETH_BUF_MAX] BSP_PLACE_IN_SECTION(".sdram_noinit_nocache") BSP_ALIGN_VARIABLE(8);
static uint8_t  g_pkt[CAM_ETH_FRAG_HDR + CAM_ETH_MTU];
static uint32_t g_net_len;
static volatile uint8_t  g_net_ready;
static uint32_t g_net_seq;
static uint32_t g_net_sent;
static uint32_t g_net_dropped;
static uint32_t g_net_txerr;
static struct sockaddr_in g_dst;
static volatile uint8_t  g_streaming;
static int g_sock = -1;

static void put_u16(uint8_t *p, uint16_t v)
{
    p[0] = (uint8_t)v; p[1] = (uint8_t)(v >> 8);
}

static void put_u32(uint8_t *p, uint32_t v)
{
    p[0] = (uint8_t)v; p[1] = (uint8_t)(v >> 8);
    p[2] = (uint8_t)(v >> 16); p[3] = (uint8_t)(v >> 24);
}

void cam_eth_submit_frame(const uint8_t *frame, uint32_t len)
{
    if (len > sizeof(g_net_buf)) return;
    if (g_net_ready) { g_net_dropped++; return; }

    rt_memcpy(g_net_buf, frame, len);
    /* Overwrite the seq field of the 16B stream header with our own counter. */
    if (len >= 16) put_u32(&g_net_buf[12], g_net_seq);
    g_net_len   = len;
    g_net_ready = 1;
}

static struct netdev *eth_netdev(void)
{
    struct netdev *dev = netdev_get_by_name("e0");
    if (dev == RT_NULL) dev = netdev_default;
    return dev;
}

static void send_announce(struct netdev *dev)
{
    uint8_t ann[14];
    struct sockaddr_in b;

    ann[0] = 'T'; ann[1] = 'C'; ann[2] = 'A'; ann[3] = 'M';
    put_u32(&ann[4], dev->ip_addr.addr);
    put_u16(&ann[8], 320);
    put_u16(&ann[10], 240);
    put_u16(&ann[12], 2);           /* bytes per pixel */

    rt_memset(&b, 0, sizeof(b));
    b.sin_family = AF_INET;
    b.sin_port   = htons(CAM_ETH_PORT);
    b.sin_addr.s_addr = htonl(INADDR_BROADCAST);
    sendto(g_sock, ann, sizeof(ann), 0, (struct sockaddr *)&b, sizeof(b));
}

static void send_one_announce_unicast(const struct sockaddr_in *to)
{
    uint8_t ann[14];
    struct netdev *dev = eth_netdev();

    ann[0] = 'T'; ann[1] = 'C'; ann[2] = 'A'; ann[3] = 'M';
    put_u32(&ann[4], dev ? dev->ip_addr.addr : 0);
    put_u16(&ann[8], 320); put_u16(&ann[10], 240); put_u16(&ann[12], 2);
    sendto(g_sock, ann, sizeof(ann), 0, (const struct sockaddr *)to, sizeof(*to));
}

static void send_frame(void)
{
    uint32_t count = (g_net_len + CAM_ETH_MTU - 1U) / CAM_ETH_MTU;
    uint32_t i;

    for (i = 0; i < count; i++) {
        uint32_t off = i * CAM_ETH_MTU;
        uint32_t n   = CAM_ETH_MIN(CAM_ETH_MTU, g_net_len - off);
        int r;

        g_pkt[0] = 'T'; g_pkt[1] = 'F'; g_pkt[2] = 'R'; g_pkt[3] = 'M';
        put_u32(&g_pkt[4], g_net_seq);
        put_u16(&g_pkt[8], (uint16_t)i);
        put_u16(&g_pkt[10], (uint16_t)count);
        rt_memcpy(&g_pkt[CAM_ETH_FRAG_HDR], &g_net_buf[off], n);

        r = sendto(g_sock, g_pkt, CAM_ETH_FRAG_HDR + n, 0,
                   (struct sockaddr *)&g_dst, sizeof(g_dst));
        if (r < 0) {
            /* lwIP pbuf pool / eth TX pool temporarily exhausted */
            g_net_txerr++;
            rt_thread_mdelay(1);
            r = sendto(g_sock, g_pkt, CAM_ETH_FRAG_HDR + n, 0,
                       (struct sockaddr *)&g_dst, sizeof(g_dst));
            if (r < 0) { g_net_txerr++; continue; }
        }
    }
    g_net_sent++;
    g_net_seq++;
}

static void cam_eth_thread(void *parameter)
{
    struct sockaddr_in addr, from;
    socklen_t sl;
    struct timeval tv;
    int opt = 1;
    rt_tick_t last_ann = 0;
    uint8_t dhcp_started = 0;

    rt_thread_mdelay(500);   /* let eth_device_init / lwIP settle */

    g_sock = socket(AF_INET, SOCK_DGRAM, 0);
    if (g_sock < 0) {
        rt_kprintf("[cam_eth] socket() failed\n");
        return;
    }
    setsockopt(g_sock, SOL_SOCKET, SO_BROADCAST, &opt, sizeof(opt));
    tv.tv_sec = 0; tv.tv_usec = 10000;
    setsockopt(g_sock, SOL_SOCKET, SO_RCVTIMEO, &tv, sizeof(tv));

    rt_memset(&addr, 0, sizeof(addr));
    addr.sin_family = AF_INET;
    addr.sin_port   = htons(CAM_ETH_PORT);
    addr.sin_addr.s_addr = htonl(INADDR_ANY);
    if (bind(g_sock, (struct sockaddr *)&addr, sizeof(addr)) < 0) {
        rt_kprintf("[cam_eth] bind(%d) failed\n", CAM_ETH_PORT);
        return;
    }
    rt_kprintf("[cam_eth] UDP ready on port %d, waiting for subscriber\n", CAM_ETH_PORT);

    while (1) {
        struct netdev *dev = eth_netdev();
        int n;

        /* lwIP only marks NETDEV_FLAG_DHCP; start the DHCP client explicitly. */
        if (!dhcp_started && dev != RT_NULL) {
            netdev_dhcp_enabled(dev, RT_TRUE);
            dhcp_started = 1;
            rt_kprintf("[cam_eth] DHCP started on %s\n", dev->name);
        }

        sl = sizeof(from);
        n = recvfrom(g_sock, g_pkt, sizeof(g_pkt), 0,
                     (struct sockaddr *)&from, &sl);
        if (n >= 4) {
            if (rt_memcmp(g_pkt, "TSUB", 4) == 0) {
                g_dst = from;
                g_streaming = 1;
            } else if (rt_memcmp(g_pkt, "TDIS", 4) == 0) {
                send_one_announce_unicast(&from);
            }
        }

        if (dev != RT_NULL && dev->ip_addr.addr != 0 &&
            rt_tick_get() - last_ann >= rt_tick_from_millisecond(1000)) {
            last_ann = rt_tick_get();
            send_announce(dev);
        }

        if (g_streaming && g_net_ready) {
            send_frame();
            g_net_ready = 0;
        }
        rt_thread_mdelay(1);
    }
}

int cam_eth_stream_init(void)
{
    rt_thread_t t = rt_thread_create("cam_eth", cam_eth_thread, RT_NULL,
                                     CAM_ETH_STACK, CAM_ETH_PRIO, 10);
    if (t == RT_NULL) {
        rt_kprintf("[cam_eth] thread create failed\n");
        return -RT_ERROR;
    }
    rt_thread_startup(t);
    return RT_EOK;
}
INIT_APP_EXPORT(cam_eth_stream_init);

static void eth_stats(void)
{
    struct netdev *dev = eth_netdev();
    rt_kprintf("[cam_eth] ip=%08x streaming=%d sent=%u dropped=%u seq=%u txerr=%u\n",
               dev ? dev->ip_addr.addr : 0, g_streaming,
               g_net_sent, g_net_dropped, g_net_seq, g_net_txerr);
}
MSH_CMD_EXPORT(eth_stats, ethernet camera stream stats);

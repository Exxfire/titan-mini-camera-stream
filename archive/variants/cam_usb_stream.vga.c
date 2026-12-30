/*
 * cam_usb_stream.c
 *
 * Titan Board Mini (RA8P1) + OV5640 MIPI-CSI -> USB PCDC (virtual COM) -> PC
 *
 * Frame wire format (little endian unless noted):
 *   [0..3]   magic  0xAA 0x55 0xAA 0x55
 *   [4..5]   width       (uint16)
 *   [6..7]   height      (uint16)
 *   [8..11]  payload len (uint32) = width * height * 2
 *   [12..15] frame seq   (uint32)
 *   [16..]   RGB565 pixels, row major
 *
 * Why a downsampled copy: the default camera_layer_config.h captures VGA
 * 640x480 RGB565 = 614400 B/frame. USB FS bulk only moves ~0.8-1 MB/s, so
 * we decimate in software to QVGA 320x240 (153600 B) without touching the
 * OV5640 register tables. Set CAM_USB_DOWNSAMPLE to 1 for full VGA once the
 * USB HS port is enabled (pull P413 high, switch r_usb_basic to High-Speed).
 *
 * ---------------------------------------------------------------------------
 * 3 edits required in libraries/Common/ports/usb_pcdc/usb_pcdc.c:
 *
 *   Forward declarations (no extra include path needed):
 *   extern void cam_usb_pump(void);
 *   extern void cam_usb_write_complete(void);
 *   extern void cam_usb_set_connected(int on);
 *
 *   case USB_STATUS_CONFIGURED:
 *       cam_usb_set_connected(1);                     (inside the case)
 *       ...
 *   case USB_STATUS_WRITE_COMPLETE:
 *       cam_usb_write_complete();  break;             (new case)
 *   case USB_STATUS_DETACH:
 *   case USB_STATUS_SUSPEND:
 *       cam_usb_set_connected(0);                     (inside the case)
 *
 *   ... and at the END of the while(true) loop in usb_pcdc_app():
 *       cam_usb_pump();
 *
 * Do NOT call R_USB_Write / R_USB_EventGet from any other thread: the
 * usb_pcdc_app() thread owns the FSP event queue. Do not type 1 / 2 / Enter
 * into the CDC port while streaming: the demo's print_to_console() menu calls
 * check_for_write_complete(), which consumes the WRITE_COMPLETE event that
 * drives the TX state machine and would stall the stream. pc_viewer.py never
 * sends anything, so the menu stays dormant in normal use.
 * ---------------------------------------------------------------------------
 */

#include <rtthread.h>
#include <rthw.h>
#include <rtdevice.h>
#include <string.h>
#include "hal_data.h"
#include "camera_layer.h"
#include "camera_layer_config.h"
#include "cam_usb_stream.h"
#include "cam_eth_stream.h"

#define CAM_USB_DOWNSAMPLE   (1)      /* 1 = VGA, 2 = QVGA, 4 = QQVGA */
#define CAM_USB_CHUNK        (4096U)  /* bytes per R_USB_Write           */
#define CAM_USB_HDR_SIZE     (16U)
#define CAM_USB_THREAD_STACK (4096U)
#define CAM_USB_THREAD_PRIO  (18U)

#define SRC_W   (CAMERA_CAPTURE_IMAGE_WIDTH)
#define SRC_H   (CAMERA_CAPTURE_IMAGE_HEIGHT)
#define OUT_W   (SRC_W / CAM_USB_DOWNSAMPLE)
#define OUT_H   (SRC_H / CAM_USB_DOWNSAMPLE)
#define SRC_BYTES (SRC_W * SRC_H * 2U)
#define OUT_BYTES (OUT_W * OUT_H * 2U)
#define TX_BYTES  (CAM_USB_HDR_SIZE + OUT_BYTES)

#define CAM_MIN(a, b) (((a) < (b)) ? (a) : (b))

typedef struct cam_usb_tx {
    uint8_t *buf;              /* header + one downsampled frame */
    uint32_t total;            /* bytes to send                  */
    uint32_t off;              /* bytes already submitted        */
    uint8_t  ready;            /* 1 = frame pending              */
    uint8_t  busy;             /* 1 = waiting WRITE_COMPLETE     */
    uint8_t  connected;        /* 1 = USB configured             */
    uint32_t seq;
    uint32_t dropped;          /* frames skipped while busy      */
    uint32_t sent;             /* frames fully sent              */
} cam_usb_tx_t;

/* VGA frame + header = 614416 B. On-chip RAM only has ~579 KB free, so
 * place it in the SDRAM noinit section (same as camera_layer does). */
static uint8_t g_tx_buf[TX_BYTES] BSP_PLACE_IN_SECTION(".sdram_noinit_nocache") BSP_ALIGN_VARIABLE(8);
static cam_usb_tx_t g_tx;
static rt_thread_t g_cam_thread = RT_NULL;

/* ------------------------------------------------------------------ */
/* USB side: runs in usb_pcdc_app() thread context only                  */
/* ------------------------------------------------------------------ */

void cam_usb_set_connected(int on)
{
    g_tx.connected = (uint8_t)(on ? 1 : 0);
    if (!on) {
        g_tx.busy  = 0;
        g_tx.ready = 0;
        g_tx.off   = 0;
    }
}

void cam_usb_write_complete(void)
{
    g_tx.busy = 0;
    if (g_tx.ready && g_tx.off >= g_tx.total) {
        g_tx.ready = 0;
        g_tx.sent++;
        g_tx.seq++;          /* next frame header carries the next seq */
    }
}

void cam_usb_pump(void)
{
    if (!g_tx.connected || g_tx.busy || !g_tx.ready) return;
    if (g_tx.off >= g_tx.total) return;

    uint32_t n = CAM_MIN(CAM_USB_CHUNK, g_tx.total - g_tx.off);
    if (R_USB_Write(&g_basic0_ctrl, &g_tx_buf[g_tx.off], n, USB_CLASS_PCDC)
        == FSP_SUCCESS) {
        g_tx.off  += n;
        g_tx.busy  = 1;
    }
}

/* ------------------------------------------------------------------ */
/* Camera side: builds one frame and hands it to the USB state machine  */
/* ------------------------------------------------------------------ */

static void fill_header(uint8_t *p, uint32_t seq)
{
    p[0] = 0xAA; p[1] = 0x55; p[2] = 0xAA; p[3] = 0x55;
    p[4] = (uint8_t)(OUT_W);       p[5] = (uint8_t)(OUT_W >> 8);
    p[6] = (uint8_t)(OUT_H);       p[7] = (uint8_t)(OUT_H >> 8);
    p[8] = (uint8_t)(OUT_BYTES);   p[9] = (uint8_t)(OUT_BYTES >> 8);
    p[10] = (uint8_t)(OUT_BYTES >> 16); p[11] = (uint8_t)(OUT_BYTES >> 24);
    p[12] = (uint8_t)(seq);        p[13] = (uint8_t)(seq >> 8);
    p[14] = (uint8_t)(seq >> 16);  p[15] = (uint8_t)(seq >> 24);
}

/* Nearest-neighbour decimation. The VIN ready buffer is already a packed
 * RGB565 image (official example indexes it with y * CAMERA_CAPTURE_IMAGE_WIDTH). */
static void build_frame(const uint16_t *src)
{
    uint16_t *dst = (uint16_t *)(g_tx_buf + CAM_USB_HDR_SIZE);
#if CAM_USB_DOWNSAMPLE == 1
    rt_memcpy(dst, src, OUT_BYTES);
#else
    for (uint32_t y = 0; y < OUT_H; y++) {
        const uint16_t *srow = src + (y * CAM_USB_DOWNSAMPLE) * SRC_W;
        uint16_t *drow = dst + y * OUT_W;
        for (uint32_t x = 0; x < OUT_W; x++) {
            drow[x] = srow[x * CAM_USB_DOWNSAMPLE];
        }
    }
#endif
}

static void cam_usb_submit_frame(const uint8_t *frame)
{
    rt_base_t level = rt_hw_interrupt_disable();

    if (g_tx.ready || g_tx.busy) {
        /* Best effort: never queue behind a slow USB link. */
        g_tx.dropped++;
        rt_hw_interrupt_enable(level);
        return;
    }

    /* hal_entry.c disables DCache, so no cache maintenance is needed here.
     * If DCache stays enabled, add
     * SCB_InvalidateDCache_by_Addr((void *)frame, (int32_t)SRC_BYTES); */
    fill_header(g_tx_buf, g_tx.seq);
    build_frame((const uint16_t *)frame);

    /* Only arm the USB state machine when a CDC host is actually attached.
     * When running ethernet-only, g_tx_buf is free every frame and the
     * ethernet backend gets every frame at full camera speed. */
    if (g_tx.connected) {
        g_tx.total = TX_BYTES;
        g_tx.off   = 0;
        g_tx.ready = 1;
    }
    rt_hw_interrupt_enable(level);

    cam_eth_submit_frame(g_tx_buf, TX_BYTES);
}

static void cam_thread_entry(void *parameter)
{
    rt_kprintf("[cam_usb] OV5640 MIPI-CSI -> USB CDC, %dx%d RGB565, %d B/frame\n",
               OUT_W, OUT_H, OUT_BYTES);

    if (camera_init(false) != FSP_SUCCESS) {
        rt_kprintf("[cam_usb] camera_init failed (check MIPI cable and i2c0)\n");
        return;
    }
    camera_image_buffer_initialize();
    camera_capture_start();
    rt_thread_mdelay(100);   /* wait for one full frame; avoids NULL ready pointer */

    while (1) {
        /* Ethernet mode has no CDC host, so g_tx.connected stays 0 forever.
         * Capture unconditionally: cam_usb_submit_frame() only arms the USB
         * state machine when a host is attached, and always hands the frame
         * to the ethernet backend (which gates on a TSUB subscriber). */
        if (!camera_capture_post_process()) {
            rt_thread_mdelay(1);
            continue;
        }
        uint32_t addr = camera_data_ready_buffer_pointer_get();
        if (addr == 0U) {
            rt_thread_mdelay(1);
            continue;
        }
        cam_usb_submit_frame((const uint8_t *)addr);
        rt_thread_mdelay(1);
    }
}

int cam_usb_stream_init(void)
{
    rt_memset(&g_tx, 0, sizeof(g_tx));
    g_tx.buf = g_tx_buf;

    g_cam_thread = rt_thread_create("cam_usb", cam_thread_entry, RT_NULL,
                                    CAM_USB_THREAD_STACK, CAM_USB_THREAD_PRIO, 10);
    if (g_cam_thread == RT_NULL) {
        rt_kprintf("[cam_usb] thread create failed\n");
        return -RT_ERROR;
    }
    rt_thread_startup(g_cam_thread);
    return RT_EOK;
}
INIT_APP_EXPORT(cam_usb_stream_init);

static void cam_stats(void)
{
    rt_kprintf("[cam_usb] connected=%d sent=%u dropped=%u seq=%u off=%u/%u\n",
               g_tx.connected, g_tx.sent, g_tx.dropped, g_tx.seq,
               g_tx.off, g_tx.total);
}
MSH_CMD_EXPORT(cam_stats, camera USB streaming stats);

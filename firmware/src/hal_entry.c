/*
 * Minimal hal_entry.c for the camera demo.
 *
 * Replaces project/Titan_Mini_display_camera_mipi_csi/src/hal_entry.c.
 * The original one drives an RGB LCD and pulls in a ~1.5 MB framebuffer;
 * we do not need a display here and want that SRAM for the VIN buffers.
 *
 * Default: ethernet/UDP streaming (cam_eth_stream.c auto-starts via
 * INIT_APP_EXPORT). Set CAM_USE_USB_STREAM to 1 to go back to the already
 * verified USB CDC path; in that case USB becomes the throughput limiter.
 */
#include <rtthread.h>
#include <rtdevice.h>
#include "hal_data.h"

#if defined(BSP_CFG_DCACHE_ENABLED) && BSP_CFG_DCACHE_ENABLED
#include "core_cm85.h"
#endif

extern void usb_pcdc_app(void);

#define LED_PIN_0 BSP_IO_PORT_00_PIN_12
#define CAM_USE_USB_STREAM 0

void hal_entry(void)
{
#if defined(BSP_CFG_DCACHE_ENABLED) && BSP_CFG_DCACHE_ENABLED
    /* VIN/DMA writes SDRAM, CPU reads it. Simplest correct setting for a demo. */
    SCB_DisableDCache();
    __DSB();
    __ISB();
    rt_kprintf("[cam_usb] DCache disabled\n");
#endif

    /* Titan Mini schematic V1.0 (MCU_PORTS p3 / USB_DEV p5):
     * P413 drives U3 TS3USB221 (USB D+/D-) and U2 CH443K (VBUS).
     * LOW selects USBFS, HIGH selects USBHS. Latch it before the USBHS
     * controller enables its D+ pull-up, i.e. before usb_pcdc_app() starts. */
    if (R_IOPORT_PinCfg(&g_ioport_ctrl, BSP_IO_PORT_04_PIN_13,
                        IOPORT_CFG_PORT_DIRECTION_OUTPUT |
                        IOPORT_CFG_PORT_OUTPUT_HIGH) == FSP_SUCCESS) {
        rt_kprintf("[cam_usb] P413 HIGH -> USBHS port selected\n");
    } else {
        rt_kprintf("[cam_usb] WARNING: P413 config failed, HS may not work\n");
    }

    rt_kprintf("\n[cam] OV5640 MIPI-CSI streaming\n");
#if CAM_USE_USB_STREAM
    rt_kprintf("[cam] USB CDC mode: connect USB-DEV, run pc_viewer.py\n");
    rt_thread_t usb = rt_thread_create("usb_pcdc", usb_pcdc_app, RT_NULL,
                                       1024, 20, 10);
    if (usb != RT_NULL) {
        rt_thread_startup(usb);
    } else {
        rt_kprintf("[cam] usb_pcdc thread create failed!\n");
    }
#else
    rt_kprintf("[cam] Ethernet/UDP mode: connect RJ45, run pc_udp_viewer.py\n");
#endif

    rt_pin_mode(LED_PIN_0, PIN_MODE_OUTPUT);
    while (1) {
        rt_pin_write(LED_PIN_0, PIN_HIGH);
        rt_thread_mdelay(200);
        rt_pin_write(LED_PIN_0, PIN_LOW);
        rt_thread_mdelay(200);
    }
}

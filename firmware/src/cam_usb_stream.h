/*
 * cam_usb_stream.h
 *
 * Titan Board Mini (RA8P1) + OV5640 MIPI-CSI -> USB PCDC virtual COM -> PC
 *
 * Drop this file and cam_usb_stream.c into the application src/ directory of the
 * Titan_Mini_display_camera_mipi_csi project, then apply the 3 small edits to
 * libraries/Common/ports/usb_pcdc/usb_pcdc.c described in the delivery notes.
 */
#ifndef CAM_USB_STREAM_H
#define CAM_USB_STREAM_H

#include <rtthread.h>
#include <stdint.h>

/* Called automatically at startup (INIT_APP_EXPORT). Creates the capture thread. */
int  cam_usb_stream_init(void);

/* Hooks driven from usb_pcdc_app() event loop. */
void cam_usb_pump(void);            /* call once per loop iteration            */
void cam_usb_write_complete(void);  /* call in USB_STATUS_WRITE_COMPLETE       */
void cam_usb_set_connected(int on); /* CONFIGURED -> 1, DETACH/SUSPEND -> 0   */

#endif /* CAM_USB_STREAM_H */

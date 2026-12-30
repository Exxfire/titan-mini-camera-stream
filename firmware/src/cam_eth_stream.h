#ifndef CAM_ETH_STREAM_H__
#define CAM_ETH_STREAM_H__

/* Called from the camera thread with a complete frame:
 *   16B header (AA55AA55 + w + h + len + seq) followed by RGB565 pixels.
 * Copies into a private buffer and lets the network thread fragment it.
 * Best effort: silently drops the frame if the previous one is still pending. */
void cam_eth_submit_frame(const uint8_t *frame, uint32_t len);

#endif

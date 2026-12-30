"""
Titan Mini OV5640 -> USB CDC frame viewer.

    pip install pyserial opencv-python numpy
    python pc_viewer.py --port COM21
    python pc_viewer.py --port /dev/ttyACM0 --swap     # if colours look wrong

Wire format (see cam_usb_stream.c):
    4B magic AA 55 AA 55 | 2B width | 2B height | 4B payload len | 4B seq | RGB565 data

The baud rate is irrelevant for a USB CDC device (bulk endpoints ignore the
line coding); any value works. Keep 115200.
"""
import argparse
import struct
import time

import cv2
import numpy as np
import serial

MAGIC = b"\xAA\x55\xAA\x55"
HDR = struct.Struct("<4sHHII")
MAX_DIM = 640
MAX_LEN = 640 * 480 * 2


def rgb565_to_bgr(raw, w, h, swap):
    fmt = ">u2" if swap else "<u2"
    px = np.frombuffer(raw, dtype=fmt, count=w * h).reshape(h, w).astype(np.uint32)
    r = (((px >> 11) & 0x1F) * 255 // 31).astype(np.uint8)
    g = (((px >> 5) & 0x3F) * 255 // 63).astype(np.uint8)
    b = ((px & 0x1F) * 255 // 31).astype(np.uint8)
    return np.dstack((b, g, r))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", required=True, help="COM21 / /dev/ttyACM0")
    ap.add_argument("--baud", type=int, default=115200)
    ap.add_argument("--swap", action="store_true", help="swap RGB565 byte order")
    ap.add_argument("--save", help="save every Nth frame to this directory")
    args = ap.parse_args()

    ser = serial.Serial(args.port, args.baud, timeout=0.02)
    ser.reset_input_buffer()
    print(f"opened {args.port}, waiting for frames (Ctrl-C / ESC to quit)")

    buf = bytearray()
    last_seq = None
    frames = 0
    lost = 0
    t0 = time.time()
    saved = 0

    try:
        while True:
            n = ser.in_waiting
            buf += ser.read(n if n else 1)
            if len(buf) > MAX_LEN * 2:
                del buf[: len(buf) - MAX_LEN * 2]

            i = buf.find(MAGIC)
            if i < 0:
                continue
            if i:
                del buf[:i]
            if len(buf) < HDR.size:
                continue

            magic, w, h, length, seq = HDR.unpack(buf[: HDR.size])
            if not (0 < w <= MAX_DIM and 0 < h <= MAX_DIM and length == w * h * 2):
                del buf[:1]  # false magic inside pixel data, resync
                continue
            if len(buf) < HDR.size + length:
                continue

            payload = bytes(buf[HDR.size : HDR.size + length])
            del buf[: HDR.size + length]

            if last_seq is not None and seq != (last_seq + 1) & 0xFFFFFFFF:
                lost += 1
            last_seq = seq
            frames += 1

            img = rgb565_to_bgr(payload, w, h, args.swap)
            if args.save and frames % 30 == 0:
                cv2.imwrite(f"{args.save}/frame_{saved:05d}.png", img)
                saved += 1
            cv2.imshow("titan mini ov5640", img)
            key = cv2.waitKey(1) & 0xFF
            if key in (27, ord("q")):
                break

            if frames % 30 == 0:
                fps = 30 / (time.time() - t0)
                print(f"\r{w}x{h}  {fps:5.1f} fps  frames={frames} gaps={lost}", end="")
                t0 = time.time()
    except KeyboardInterrupt:
        pass
    finally:
        cv2.destroyAllWindows()
        ser.close()
        print(f"\ndone: {frames} frames, {lost} sequence gaps")


if __name__ == "__main__":
    main()

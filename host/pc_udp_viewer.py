#!/usr/bin/env python
"""UDP viewer for the Titan Mini OV5640 camera stream.

Discovery is automatic: probe TDIS -> board answers TCAM -> send TSUB ->
board streams TFRM fragments. No serial console or known board IP needed.

Usage:
    python pc_udp_viewer.py                 # auto discover
    python pc_udp_viewer.py --ip 192.168.1.23
    python pc_udp_viewer.py --swap         # if colors look wrong
"""
import argparse
import os
import socket
import struct
import time

import cv2
import numpy as np

PORT = 50000
FRAG = struct.Struct("<4sIHH")
HDR = struct.Struct("<4sHHII")
MAGIC = b"\xaa\x55\xaa\x55"


def rgb565_to_bgr(raw, w, h, swap=False):
    fmt = ">u2" if swap else "<u2"
    px = np.frombuffer(raw, dtype=fmt, count=w * h).reshape(h, w).astype(np.uint32)
    r = (((px >> 11) & 0x1F) * 255 // 31).astype(np.uint8)
    g = (((px >> 5) & 0x3F) * 255 // 63).astype(np.uint8)
    b = ((px & 0x1F) * 255 // 31).astype(np.uint8)
    return np.dstack((b, g, r))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=PORT)
    ap.add_argument("--ip", help="board IP, skip discovery")
    ap.add_argument("--swap", action="store_true", help="swap RGB565 byte order")
    ap.add_argument("--save", help="save every 30th frame to this directory")
    ap.add_argument("--seconds", type=float, default=0, help="auto-exit after N seconds (0 = run forever)")
    ap.add_argument("--save-every", type=int, default=30, help="save one frame every N frames")
    args = ap.parse_args()

    if args.save:
        os.makedirs(args.save, exist_ok=True)

    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4 * 1024 * 1024)
    s.bind(("", args.port))
    s.settimeout(0.2)

    board = args.ip
    pending = {}          # seq -> {count, parts, t}
    frames = 0
    bytes_rx = 0
    incomplete = 0
    lost_frames = 0
    last_seq = None
    t0 = time.time()
    run_start = time.time()
    last_probe = 0
    last_sub = 0
    saved = 0

    print(f"listening UDP :{args.port}, board={board or 'discovering...'}", flush=True)
    try:
        while True:
            now = time.time()
            if args.seconds and now - run_start >= args.seconds:
                break
            if board is None and now - last_probe > 0.5:
                last_probe = now
                try:
                    s.sendto(b"TDIS", ("<broadcast>", args.port))
                except OSError as e:
                    print("probe failed:", e, flush=True)
            if board and now - last_sub > 3.0:
                last_sub = now
                s.sendto(b"TSUB", (board, args.port))

            try:
                data, addr = s.recvfrom(2048)
            except socket.timeout:
                self_clean(pending)
                continue
            bytes_rx += len(data)

            if data[:4] == b"TCAM":
                if board is None:
                    board = addr[0]
                    s.sendto(b"TSUB", (board, args.port))
                    last_sub = time.time()
                    print(f"discovered board {board}, subscribed", flush=True)
                continue
            if data[:4] != b"TFRM" or len(data) < FRAG.size:
                continue

            _, seq, frag, count = FRAG.unpack(data[:FRAG.size])
            if count == 0 or frag >= count:
                continue
            d = pending.setdefault(seq, {"count": count, "parts": {}, "t": now})
            d["parts"][frag] = data[FRAG.size:]
            if len(d["parts"]) != count:
                self_clean(pending)
                continue
            pending.pop(seq, None)
            raw = b"".join(d["parts"][i] for i in range(count))

            if len(raw) < HDR.size:
                incomplete += 1
                continue
            m, w, h, length, fseq = HDR.unpack(raw[:HDR.size])
            if m != MAGIC or length != w * h * 2 or len(raw) < HDR.size + length:
                incomplete += 1
                continue
            if last_seq is not None and fseq != (last_seq + 1) & 0xFFFFFFFF:
                lost_frames += 1
            last_seq = fseq
            frames += 1

            img = rgb565_to_bgr(raw[HDR.size:HDR.size + length], w, h, args.swap)
            cv2.imshow("titan mini ov5640 (UDP)", img)
            if args.save and frames % args.save_every == 0:
                cv2.imwrite(f"{args.save}/frame_{saved:05d}.png", img)
                saved += 1
            if cv2.waitKey(1) & 0xFF in (27, ord("q")):
                break
            if frames % 30 == 0:
                dt = time.time() - t0
                print(f"\r{w}x{h}  {30/dt:5.1f} fps  frames={frames} "
                      f"rx={bytes_rx/dt/1024:6.1f} KB/s  incomplete={incomplete} "
                      f"gaps={lost_frames}", end="", flush=True)
                t0 = time.time()
                bytes_rx = 0
    except KeyboardInterrupt:
        pass
    finally:
        cv2.destroyAllWindows()
        s.close()
        print(f"\ndone: {frames} frames, {lost_frames} gaps, "
              f"{incomplete} incomplete, board={board}")


def self_clean(pending):
    now = time.time()
    for k in [k for k, v in pending.items() if now - v["t"] > 2.0]:
        pending.pop(k, None)


if __name__ == "__main__":
    main()

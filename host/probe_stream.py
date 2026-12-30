"""
Wait for the Titan Mini application CDC (VID_045B:PID_5310) to enumerate,
then sniff the stream and report frame-header statistics.

    python probe_stream.py            # wait up to 240 s, sniff 6 s
    python probe_stream.py --wait 300 --seconds 10

Use this right after releasing USR and pressing RST following an RFP flash.
"""
import argparse
import struct
import time

import serial.tools.list_ports as lp

VID, PID = 0x045B, 0x5310
MAGIC = b"\xAA\x55\xAA\x55"
HDR = struct.Struct("<4sHHII")


def find_app_port(deadline):
    while time.time() < deadline:
        for p in lp.comports():
            if p.vid == VID and p.pid == PID:
                return p.device
        time.sleep(0.5)
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--wait", type=float, default=240, help="seconds to wait for enumeration")
    ap.add_argument("--seconds", type=float, default=6, help="seconds to sniff")
    ap.add_argument("--baud", type=int, default=115200)
    args = ap.parse_args()

    print(f"waiting up to {args.wait:g}s for {VID:04X}:{PID:04X} ...", flush=True)
    port = find_app_port(time.time() + args.wait)
    if not port:
        print("TIMEOUT: application CDC (045B:5310) did not appear")
        print("  -> release USR, press RST once, check Device Manager")
        return 2
    print(f"FOUND {port}", flush=True)

    import serial
    s = serial.Serial(port, args.baud, timeout=0.02)
    s.reset_input_buffer()
    buf = bytearray()
    t0 = time.time()
    while time.time() - t0 < args.seconds:
        n = s.in_waiting
        buf += s.read(n if n else 1)
        if not n:
            time.sleep(0.005)
    s.close()

    print(f"sniffed {len(buf)} bytes in {args.seconds:g}s -> {len(buf)/args.seconds/1024:.1f} KB/s")
    print(f"magic count: {buf.count(MAGIC)}")
    idx = buf.find(MAGIC)
    if idx >= 0 and len(buf) >= idx + HDR.size:
        magic, w, h, length, seq = HDR.unpack(buf[idx:idx + HDR.size])
        print(f"first header: magic={magic.hex()} {w}x{h} len={length} seq={seq}")
        have = len(buf) - idx - HDR.size
        print(f"payload bytes after first header: {have} (need {length})")
        ok = (magic == MAGIC and 0 < w <= 640 and 0 < h <= 480
              and length == w * h * 2 and have >= length)
        print("VERDICT:", "STREAM OK" if ok else "header/frame incomplete")
        return 0 if ok else 1
    print("VERDICT: NO FRAME HEADER (check msh log / cam_stats)")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())

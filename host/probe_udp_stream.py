#!/usr/bin/env python
"""Wait for the Titan Mini UDP camera stream, then measure throughput/fps."""
import argparse
import socket
import struct
import time

FRAG = struct.Struct("<4sIHH")
HDR = struct.Struct("<4sHHII")
MAGIC = b"\xaa\x55\xaa\x55"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=50000)
    ap.add_argument("--wait", type=int, default=300)
    ap.add_argument("--seconds", type=int, default=10)
    ap.add_argument("--ip", help="board IP, skip discovery")
    args = ap.parse_args()

    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4 * 1024 * 1024)
    s.bind(("", args.port))
    s.settimeout(0.2)

    board = args.ip
    t0 = time.time()
    last_probe = 0
    print(f"waiting for board (max {args.wait}s) ...", flush=True)
    while board is None and time.time() - t0 < args.wait:
        now = time.time()
        if now - last_probe > 0.5:
            last_probe = now
            s.sendto(b"TDIS", ("<broadcast>", args.port))
        try:
            data, addr = s.recvfrom(2048)
        except socket.timeout:
            continue
        if data[:4] == b"TCAM":
            board = addr[0]
            print(f"FOUND board {board} after {time.time()-t0:.1f}s, announce {len(data)}B", flush=True)
    if board is None:
        print("TIMEOUT: no TCAM announce (check RJ45 / DHCP / firewall)", flush=True)
        return 2

    s.sendto(b"TSUB", (board, args.port))
    print(f"subscribed -> {board}:{args.port}, sniffing {args.seconds}s ...", flush=True)
    pending = {}
    total = 0
    frames = 0
    incomplete = 0
    seqs = []
    t = time.time()
    last_sub = time.time()
    while time.time() - t < args.seconds:
        now = time.time()
        # The board may not be ready when the first TSUB arrives; keep
        # re-subscribing so g_streaming gets set as soon as it is.
        if now - last_sub > 0.5:
            last_sub = now
            s.sendto(b"TSUB", (board, args.port))
        try:
            data, addr = s.recvfrom(2048)
        except socket.timeout:
            continue
        total += len(data)
        if data[:4] == b"TCAM":
            continue
        if data[:4] != b"TFRM" or len(data) < FRAG.size:
            continue
        _, seq, frag, count = FRAG.unpack(data[:FRAG.size])
        d = pending.setdefault(seq, {"count": count, "parts": {}, "t": time.time()})
        d["parts"][frag] = data[FRAG.size:]
        if len(d["parts"]) == count:
            pending.pop(seq, None)
            raw = b"".join(d["parts"][i] for i in range(count))
            if len(raw) >= HDR.size:
                m, w, h, length, fseq = HDR.unpack(raw[:HDR.size])
                if m == MAGIC and length == w * h * 2 and len(raw) >= HDR.size + length:
                    frames += 1
                    seqs.append(fseq)
                else:
                    incomplete += 1
    dt = time.time() - t
    print(f"\ntotal {total} B / {dt:.2f}s = {total/dt/1024:.1f} KB/s")
    print(f"complete frames {frames} -> {frames/dt:.2f} fps")
    print(f"seq: {seqs[:12]}{' ...' if len(seqs)>12 else ''}")
    print(f"incomplete={incomplete} pending={len(pending)}")
    print(f"VERDICT: {'STREAM OK' if frames > 0 else 'NO FRAMES'}, "
          f"speedup vs USB CDC 1.6fps = {frames/dt/1.6:.1f}x")
    return 0 if frames > 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())

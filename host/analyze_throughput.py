#!/usr/bin/env python
"""Locate the camera-USB-CDC throughput bottleneck on the PC side.

Runs several pyserial read strategies against the same live stream and reports
bytes/s, complete frames, and the arrival-interval distribution of read()
results. No board changes needed.
"""
import time
import struct
import sys
import serial
import serial.tools.list_ports as lp

MAGIC = b"\xaa\x55\xaa\x55"
HDR = struct.Struct("<4sHHII")
SECONDS = 8

MODES = [
    ("poll (viewer style)", None, "poll"),
    ("poll + rx=256KB", 262144, "poll"),
    ("blocking read(64K)", None, "block"),
    ("blocking read + rx=256KB", 262144, "block"),
]


def find_port():
    for p in lp.comports():
        if p.vid == 0x045B and p.pid == 0x5310:
            return p.device
    raise SystemExit("045B:5310 not found")


def run(label, buf_size, style):
    s = serial.Serial(find_port(), 115200, timeout=0.05)
    if buf_size:
        try:
            s.set_buffer_size(rx_size=buf_size, tx_size=buf_size)
            applied = "applied"
        except Exception as e:
            applied = "FAILED(%s)" % e
    else:
        applied = "default"
    s.reset_input_buffer()
    total = 0
    frames = 0
    arrivals = []          # (relative time, bytes)
    t0 = time.time()
    while time.time() - t0 < SECONDS:
        if style == "poll":
            n = s.in_waiting
            data = s.read(n if n else 1)
            if not data:
                time.sleep(0.002)
                continue
        else:
            data = s.read(65536)
            if not data:
                continue
        total += len(data)
        arrivals.append((time.time() - t0, len(data)))
        frames += data.count(MAGIC)
    dt = time.time() - t0
    s.close()
    kbps = total / dt / 1024
    print(f"{label:28s} buffer={applied:9s} {total:9d} B / {dt:.2f}s = "
          f"{kbps:7.1f} KB/s  frames={frames:3d}  ~{frames/dt:.2f} fps")
    return label, kbps, arrivals


def main():
    port = find_port()
    print(f"port={port}  each mode {SECONDS}s\n", flush=True)
    results = []
    all_arrivals = []
    for m in MODES:
        r = run(*m)
        results.append(r[:2])
        if not all_arrivals:
            all_arrivals = r[2]
    print("\n=== best / worst ===")
    best = max(results, key=lambda x: x[1])
    worst = min(results, key=lambda x: x[1])
    print(f"best {best[0]}: {best[1]:.1f} KB/s, worst {worst[0]}: {worst[1]:.1f} KB/s, "
          f"ratio {best[1]/max(worst[1],1):.2f}x")

    print("\n=== read() arrival profile (first mode) ===")
    sizes = [n for _, n in all_arrivals]
    gaps = [all_arrivals[i + 1][0] - all_arrivals[i][0]
            for i in range(len(all_arrivals) - 1)]
    if sizes:
        print(f"read calls={len(sizes)}  avg={sum(sizes)/len(sizes):.0f} B  "
              f"min={min(sizes)}  max={max(sizes)}")
        from collections import Counter
        c = Counter(sizes)
        print("most common sizes:", c.most_common(8))
    if gaps:
        gs = sorted(gaps)
        def pct(p):
            return gs[int(len(gs) * p)]
        print(f"gap ms: p10={pct(.1)*1000:.1f} p50={pct(.5)*1000:.1f} "
              f"p90={pct(.9)*1000:.1f} max={gs[-1]*1000:.1f}")


if __name__ == "__main__":
    main()

#!/usr/bin/env python
"""Bidirectional UDP diagnosis: is unicast to/from the board allowed?"""
import socket
import struct
import time
from collections import Counter

PORT = 50000
BOARD = "192.168.31.98"
FRAG = struct.Struct("<4sIHH")

s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
s.bind(("", PORT))
s.settimeout(0.2)

t0 = time.time()
last_send = 0
tags = Counter()
samples = {}
first_seen = {}
total = 0

print("diag: TSUB+TDIS unicast every 0.5s, sniffing 15s ...", flush=True)
while time.time() - t0 < 15:
    now = time.time()
    if now - last_send > 0.5:
        last_send = now
        s.sendto(b"TSUB", (BOARD, PORT))
        s.sendto(b"TDIS", (BOARD, PORT))
    try:
        data, addr = s.recvfrom(2048)
    except socket.timeout:
        continue
    total += len(data)
    tag = data[:4]
    tags[tag] += 1
    if tag not in samples:
        samples[tag] = (addr[0], addr[1], len(data), data[:20].hex())
        first_seen[tag] = now - t0
    if tag == b"TFRM" and len(data) >= FRAG.size:
        _, seq, frag, count = FRAG.unpack(data[:FRAG.size])
        if frag == 0:
            print(f"  TFRM seq={seq} count={count} firstfrag len={len(data)}", flush=True)

print(f"\ntotal rx {total} B")
for tag, n in tags.items():
    a, p, ln, hexd = samples[tag]
    print(f"  {tag!r:8} n={n:5d} from={a}:{p} len={ln} first@{first_seen[tag]:.1f}s head={hexd}")
if b"TCAM" not in tags:
    print("VERDICT: no unicast reply at all -> firewall/routing blocks board->PC unicast")
elif b"TFRM" not in tags:
    print("VERDICT: board receives our unicast (TCAM reply) but sends NO frames -> capture or streaming state issue")
else:
    print("VERDICT: frames are flowing")
s.close()

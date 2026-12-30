#!/usr/bin/env python
"""Live barcode/QR detection on the Titan Mini UDP stream.

Subscribes to the board, captures N complete frames, then runs a matrix of
pre-processing variants through pyzbar (1D) and OpenCV QR detector (2D).
Saves raw captures and annotated successful detections for inspection.

Usage:
    python detect_barcode_live.py --ip 192.168.31.98 --frames 60 --out frames_barcode
"""
import argparse
import os
import socket
import struct
import time

import cv2
import numpy as np
from pyzbar.pyzbar import decode as zbar_decode, ZBarSymbol

PORT = 50000
FRAG = struct.Struct("<4sIHH")
HDR = struct.Struct("<4sHHII")
MAGIC = b"\xaa\x55\xaa\x55"


def rgb565_to_bgr(raw, w, h):
    px = np.frombuffer(raw, dtype="<u2", count=w * h).reshape(h, w).astype(np.uint32)
    r = (((px >> 11) & 0x1F) * 255 // 31).astype(np.uint8)
    g = (((px >> 5) & 0x3F) * 255 // 63).astype(np.uint8)
    b = ((px & 0x1F) * 255 // 31).astype(np.uint8)
    return np.dstack((b, g, r))


def capture(ip, want, seconds_cap=20):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4 * 1024 * 1024)
    s.bind(("", PORT))
    s.settimeout(0.2)
    board = ip
    pending, out = {}, []
    t0 = time.time()
    last_sub = 0
    while len(out) < want and time.time() - t0 < seconds_cap:
        now = time.time()
        if now - last_sub > 0.5:
            s.sendto(b"TSUB", (board or "<broadcast>", PORT))
            s.sendto(b"TDIS", ("<broadcast>", PORT))
            last_sub = now
        try:
            data, addr = s.recvfrom(2048)
        except socket.timeout:
            continue
        if data[:4] == b"TCAM" and board is None:
            board = addr[0]
            continue
        if data[:4] != b"TFRM" or len(data) < FRAG.size:
            continue
        _, seq, frag, count = FRAG.unpack(data[:FRAG.size])
        if count == 0 or frag >= count:
            continue
        d = pending.setdefault(seq, {"count": count, "parts": {}, "t": now})
        d["parts"][frag] = data[FRAG.size:]
        if len(d["parts"]) != count:
            continue
        pending.pop(seq, None)
        raw = b"".join(d["parts"][i] for i in range(count))
        if len(raw) < HDR.size:
            continue
        m, w, h, length, fseq = HDR.unpack(raw[:HDR.size])
        if m != MAGIC or length != w * h * 2 or len(raw) < HDR.size + length:
            continue
        out.append(rgb565_to_bgr(raw[HDR.size:HDR.size + length], w, h))
        if len(out) % 20 == 0:
            print(f"  captured {len(out)}/{want} frames ...", flush=True)
    s.close()
    return out, board


def gray_of(im):
    return cv2.cvtColor(im, cv2.COLOR_BGR2GRAY)


def variants(im, coltpl):
    """Return name -> image (all uint8, BGR or GRAY)."""
    v = {}
    g = gray_of(im)
    v["raw"] = im
    v["vflip"] = cv2.flip(im, 0)
    v["gray"] = g
    # percentile stretch
    lo, hi = np.percentile(g, (1, 99))
    st = np.clip((g.astype(float) - lo) * 255.0 / max(1, hi - lo), 0, 255).astype(np.uint8)
    v["stretch"] = st
    v["vflip+stretch"] = cv2.flip(st, 0)
    # CLAHE
    v["clahe"] = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8)).apply(g)
    # column bias correction (estimated from this capture)
    if coltpl is not None:
        cc = np.clip(g.astype(float) - coltpl[None, :], 0, 255).astype(np.uint8)
        v["colcorrect"] = cc
        lo2, hi2 = np.percentile(cc, (1, 99))
        v["colcorrect+stretch"] = np.clip((cc.astype(float) - lo2) * 255.0 / max(1, hi2 - lo2), 0, 255).astype(np.uint8)
    # upscale (helps pyzbar when modules are small)
    v["up2"] = cv2.resize(g, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
    v["stretch+up2"] = cv2.resize(st, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
    if coltpl is not None:
        v["colcorrect+stretch+up2"] = cv2.resize(v["colcorrect+stretch"], None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
    # unsharp
    v["sharp"] = cv2.addWeighted(g, 1.8, cv2.GaussianBlur(g, (0, 0), 1.0), -0.8, 0)
    # otsu
    _, v["otsu"] = cv2.threshold(g, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    return v


def detect(im, qr):
    hits = []
    try:
        for d in zbar_decode(im):
            hits.append(("1D", d.type, d.data.decode("utf-8", "replace"), d.rect))
    except Exception as e:
        pass
    try:
        val, pts, _ = qr.detectAndDecode(im)
        if val:
            hits.append(("2D", "QR", val, None))
    except Exception:
        pass
    return hits


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ip", default=None)
    ap.add_argument("--frames", type=int, default=60)
    ap.add_argument("--out", default="frames_barcode")
    args = ap.parse_args()
    os.makedirs(args.out, exist_ok=True)

    print(f"capturing {args.frames} frames from {args.ip or 'auto-discovery'} ...", flush=True)
    frames, board = capture(args.ip, args.frames)
    print(f"captured {len(frames)} frames, board={board}", flush=True)
    if not frames:
        print("NO FRAMES - check subscription / board mode")
        return
    g0 = gray_of(frames[0])
    print(f"frame {frames[0].shape[1]}x{frames[0].shape[0]}, mean={g0.mean():.1f}, "
          f"min={g0.min()}, max={g0.max()}, p1/p99={np.percentile(g0,(1,99))}", flush=True)

    # estimate column-bias template from this very capture
    def smooth(x, s=10):
        t = np.arange(-4 * s, 4 * s + 1)
        k = np.exp(-(t ** 2) / (2 * s * s)); k /= k.sum(); n = len(x)
        return np.convolve(np.pad(x, (len(k), len(k)), mode="reflect"), k, "same")[len(k):len(k) + n]
    cols = np.array([gray_of(f).mean(axis=0) for f in frames[:min(20, len(frames))]])
    coltpl = np.array([c - smooth(c) for c in cols]).mean(axis=0)
    print(f"column-bias template std={coltpl.std():.2f}", flush=True)
    np.save(os.path.join(args.out, "colbias_live.npy"), coltpl)

    qr = cv2.QRCodeDetector()
    names = list(variants(frames[0], coltpl).keys())
    tally = {n: 0 for n in names}
    results = {}
    for i, f in enumerate(frames):
        cv2.imwrite(os.path.join(args.out, f"cap_{i:04d}.png"), f)
        for n, vi in variants(f, coltpl).items():
            h = detect(vi, qr)
            if h:
                tally[n] += 1
                results.setdefault(n, (i, h, vi))
    print("\n=== decode hits per variant (of %d frames) ===" % len(frames))
    for n in names:
        mark = f"  {n:<28} {tally[n]:>3}"
        if n in results:
            i, h, _ = results[n]
            mark += "  first@cap_%04d  %s" % (i, [(a, b, c) for a, b, c, _ in h])
        print(mark)
    total = sum(tally.values())
    print(f"\nTOTAL hits={total}, variants with any hit={sum(1 for v in tally.values() if v)}")
    for n, (i, h, vi) in results.items():
        cv2.imwrite(os.path.join(args.out, f"detected_{n.replace('+','_')}.png"), vi)
        ann = frames[i].copy()
        for _, typ, data, rect in h:
            if rect is not None:
                cv2.rectangle(ann, (rect.left, rect.top), (rect.left + rect.width, rect.top + rect.height), (0, 255, 0), 2)
                cv2.putText(ann, data[:20], (rect.left, max(12, rect.top - 4)), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 255, 0), 1)
        cv2.imwrite(os.path.join(args.out, f"annotated_{n.replace('+','_')}.png"), ann)
    print(f"raw captures + annotated detections saved in {args.out}/")


if __name__ == "__main__":
    main()

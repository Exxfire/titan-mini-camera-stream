#!/usr/bin/env python
"""Live tuning helper for reading a barcode with the Titan Mini UDP stream.

Shows the camera frame with a target box, a measured focus score, brightness /
contrast, and a live decode result, so you can adjust distance, focus and light
while watching immediate feedback instead of capturing batches blindly.

Calibration (see project log): a sharp EAN-13 at ~1.9 px/module stays decodable
while focus >= ~60; at 54 it fails. So FOCUS_OK = 60 is an evidence-based
threshold, not a guess.

Usage:
    python barcode_tune_helper.py --ip 192.168.31.98
Keys: q / ESC = quit, s = save current frame
"""
import argparse
import os
import socket
import struct
import time

import cv2
import numpy as np
from pyzbar.pyzbar import decode as zbar_decode

PORT = 50000
FRAG = struct.Struct("<4sIHH")
HDR = struct.Struct("<4sHHII")
MAGIC = b"\xaa\x55\xaa\x55"
FOCUS_OK = 60.0          # minimum horizontal-gradient score for reliable decode
TARGET_W, TARGET_H = 190, 60   # >=2 px/module for EAN-13 (115 modules incl. quiet zone)


def rgb565_to_bgr(raw, w, h):
    px = np.frombuffer(raw, dtype="<u2", count=w * h).reshape(h, w).astype(np.uint32)
    r = (((px >> 11) & 0x1F) * 255 // 31).astype(np.uint8)
    g = (((px >> 5) & 0x3F) * 255 // 63).astype(np.uint8)
    b = ((px & 0x1F) * 255 // 31).astype(np.uint8)
    return np.dstack((b, g, r))


def frame_stream(ip):
    """Yield reconstructed BGR frames forever (re-subscribing as needed)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4 * 1024 * 1024)
    s.bind(("", PORT))
    s.settimeout(0.2)
    board = ip
    pending = {}
    last_sub = 0
    try:
        while True:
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
            yield rgb565_to_bgr(raw[HDR.size:HDR.size + length], w, h)
            # drop stale partial frames
            for k in [k for k, v in pending.items() if now - v["t"] > 2.0]:
                pending.pop(k, None)
    finally:
        s.close()


def focus_score(g):
    return float(np.abs(cv2.Sobel(g, cv2.CV_32F, 1, 0, ksize=3)).mean())


def barcode_band(g):
    """Return (x0, y0, x1, y1, band_focus, contrast) of the most barcode-like band."""
    gx = np.abs(cv2.Sobel(g, cv2.CV_32F, 1, 0, ksize=3))
    energy = cv2.boxFilter(gx, -1, (7, 7))
    # find the row band with the strongest horizontal edges
    rowprof = energy.mean(axis=1)
    k = np.ones(12) / 12
    sm = np.convolve(np.pad(rowprof, (6, 6), mode="reflect"), k, "same")[6:6 + len(rowprof)]
    cy = int(np.argmax(sm))
    y0, y1 = max(0, cy - 10), min(g.shape[0], cy + 10)
    band = energy[y0:y1, :]
    cp = band.mean(axis=0)
    thr = max(10.0, cp.max() * 0.35)
    idx = np.where(cp > thr)[0]
    x0, x1 = (int(idx.min()), int(idx.max())) if len(idx) > 2 else (0, g.shape[1] - 1)
    sub = g[y0:y1, x0:x1]
    p10, p90 = np.percentile(sub, (10, 90))
    return x0, y0, x1, y1, focus_score(sub), p90 - p10


def try_decode(im, coltpl=None):
    """A small, fast set of variants; returns (type, data) or None."""
    g = cv2.cvtColor(im, cv2.COLOR_BGR2GRAY)
    cands = [g, cv2.flip(g, 0)]
    lo, hi = np.percentile(g, (1, 99))
    st = np.clip((g.astype(float) - lo) * 255.0 / max(1, hi - lo), 0, 255).astype(np.uint8)
    cands += [st, cv2.flip(st, 0)]
    if coltpl is not None:
        cc = np.clip(g.astype(float) - coltpl[None, :], 0, 255).astype(np.uint8)
        cands.append(cc)
    for c in cands:
        try:
            for d in zbar_decode(c):
                return d.type, d.data.decode("utf-8", "replace")
        except Exception:
            pass
    # QR fallback
    try:
        val, _, _ = cv2.QRCodeDetector().detectAndDecode(im)
        if val:
            return "QR", val
    except Exception:
        pass
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ip", default=None)
    ap.add_argument("--out", default="frames_tune", help="dir for saved frames / hits")
    ap.add_argument("--no-window", action="store_true", help="text-only mode (no GUI)")
    args = ap.parse_args()
    os.makedirs(args.out, exist_ok=True)

    coltmpl, samples = None, []
    best_focus, hit_count, n = 0.0, 0, 0
    last_report, t_start = 0, time.time()
    print("subscribing to UDP 50000 ... (q/ESC to quit, s to save)", flush=True)

    for im in frame_stream(args.ip):
        n += 1
        g = cv2.cvtColor(im, cv2.COLOR_BGR2GRAY)
        if coltmpl is None:
            samples.append(g.mean(axis=0).astype(float))
            if len(samples) >= 8:
                arr = np.array(samples)
                def smooth(x, s=10):
                    t = np.arange(-4*s, 4*s+1); k = np.exp(-(t*t)/(2*s*s)); k /= k.sum(); L=len(x)
                    return np.convolve(np.pad(x, (len(k), len(k)), mode="reflect"), k, "same")[len(k):len(k)+L]
                coltmpl = np.array([c - smooth(c) for c in arr]).mean(axis=0)

        x0, y0, x1, y1, bf, contrast = barcode_band(g)
        bw = x1 - x0 + 1
        best_focus = max(best_focus, bf)
        hit = try_decode(im, coltmpl)
        if hit:
            hit_count += 1
            cv2.imwrite(os.path.join(args.out, "HIT_%03d.png" % hit_count), im)
            print("  *** DECODED: %s %s (frame %d) ***" % (hit[0], hit[1], n), flush=True)

        # verdict
        if hit:
            verdict, color = "DECODED: %s" % hit[1], (0, 220, 0)
        elif bf < FOCUS_OK:
            pct = 100 * bf / FOCUS_OK
            verdict, color = "KEEP FOCUSING (sharpness %.0f%% of target)" % pct, (0, 140, 255)
        elif bw < TARGET_W:
            verdict, color = "MOVE CLOSER (barcode ~%d px, need %d)" % (bw, TARGET_W), (0, 200, 255)
        elif contrast < 90:
            verdict, color = "IMPROVE CONTRAST (bar/space only %.0f levels)" % contrast, (0, 140, 255)
        else:
            verdict, color = "SHARP + BIG ENOUGH, trying..." , (0, 255, 255)

        if not args.no_window:
            disp = cv2.resize(im, None, fx=2, fy=2, interpolation=cv2.INTER_NEAREST)
            S = 2
            # target box (centred, 190x60 in source coords)
            cx, cy = im.shape[1]//2, im.shape[0]//2
            cv2.rectangle(disp, ((cx-TARGET_W//2)*S, (cy-TARGET_H//2)*S),
                          ((cx+TARGET_W//2)*S, (cy+TARGET_H//2)*S), (0, 255, 0), 1)
            # measured barcode band
            cv2.rectangle(disp, (x0*S, y0*S), (x1*S, y1*S), (255, 0, 255), 1)
            cv2.putText(disp, verdict, (8, 24), cv2.FONT_HERSHEY_SIMPLEX, 0.55, color, 1, cv2.LINE_AA)
            cv2.putText(disp, "focus %.0f (need %.0f)  width %dpx  contrast %.0f  bright %.0f"
                        % (bf, FOCUS_OK, bw, contrast, g.mean()),
                        (8, 46), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (255, 255, 255), 1, cv2.LINE_AA)
            cv2.putText(disp, "q/ESC quit   s save   best focus %.0f" % best_focus,
                        (8, 66), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (180, 180, 180), 1, cv2.LINE_AA)
            cv2.imshow("titan mini barcode tuner", disp)
            key = cv2.waitKey(1) & 0xFF
            if key in (27, ord("q")):
                break
            if key == ord("s"):
                cv2.imwrite(os.path.join(args.out, "manual_%03d.png" % n), im)

        now = time.time()
        if now - last_report > 2.0:
            print("  f%4d  focus %5.1f  width %3d  contrast %3.0f  bright %5.1f  hits %d  | %s"
                  % (n, bf, bw, contrast, g.mean(), hit_count, verdict), flush=True)
            last_report = now

    cv2.destroyAllWindows()
    print("done: %d frames, %.1fs, best focus %.1f, %d hits, saved in %s/"
          % (n, time.time()-t_start, best_focus, hit_count, args.out), flush=True)


if __name__ == "__main__":
    main()

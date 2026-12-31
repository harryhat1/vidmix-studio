"""Tạo các lớp phủ dựng sẵn (assets/overlays/*.mp4): nền đen, lặp liền mạch 8 giây.

Chỉ cần chạy lại khi muốn thiết kế lại lớp phủ: pip install numpy opencv-python-headless
"""
from __future__ import annotations

import subprocess
from pathlib import Path

import cv2
import numpy as np

W, H, FPS, SEC = 1280, 720, 30, 8
N = FPS * SEC
SUFFIX = ""
OUT = Path(__file__).resolve().parent.parent / "assets" / "overlays"


def writer(name: str, crf: int):
    return subprocess.Popen(
        ["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{W}x{H}", "-r", str(FPS),
         "-i", "-", "-c:v", "libx264", "-preset", "slow", "-crf", str(crf), "-pix_fmt", "yuv420p",
         "-movflags", "+faststart", str(OUT / name.replace(".mp4", SUFFIX + ".mp4"))], stdin=subprocess.PIPE)


def sprite(radius: float, soft: float) -> np.ndarray:
    n = int(radius * 2 + 4) | 1
    y, x = np.mgrid[0:n, 0:n] - n // 2
    d = np.sqrt(x * x + y * y) / max(radius, 0.5)
    return np.clip((1 - d) / soft, 0, 1).astype(np.float32)


def stamp(img: np.ndarray, sp: np.ndarray, x: float, y: float, color, a: float) -> None:
    n = sp.shape[0]
    m = np.float32([[1, 0, x - int(np.floor(x))], [0, 1, y - int(np.floor(y))]])
    s = cv2.warpAffine(sp, m, (n + 1, n + 1))
    x0, y0 = int(np.floor(x)) - n // 2, int(np.floor(y)) - n // 2
    xa, ya, xb, yb = max(x0, 0), max(y0, 0), min(x0 + n + 1, W), min(y0 + n + 1, H)
    if xa >= xb or ya >= yb:
        return
    part = s[ya - y0:yb - y0, xa - x0:xb - x0, None] * np.float32(color) * a
    img[ya:yb, xa:xb] += part


def snow() -> None:
    r = np.random.default_rng(7)
    flakes = []
    for _ in range(230):
        z = r.random() ** 2.2                       # 0 = xa, 1 = gần
        rad = 1.4 + 7.0 * z
        flakes.append((r.random() * (W + 80) - 40, r.random(), int(1 + round(2 * z)), 6 + 34 * r.random(),
                       r.integers(1, 3), r.random() * 6.283, sprite(rad, 0.55 + 0.45 * z), 150 + 90 * r.random()))
    p = writer("snow.mp4", 27)
    for i in range(N):
        t = i / N
        img = np.zeros((H, W, 3), np.float32)
        for x, y, laps, amp, k, ph, sp, a in flakes:
            yy = ((y + laps * t) % 1.0) * (H + 60) - 30
            stamp(img, sp, x + amp * np.sin(6.283 * k * t + ph), yy, (1, 1, 0.97), a)
        p.stdin.write(np.clip(img, 0, 255).astype(np.uint8).tobytes())
    p.stdin.close(); p.wait()


def dust() -> None:
    r = np.random.default_rng(21)
    ps = []
    for _ in range(95):
        z = r.random() ** 2.5
        rad = 2 + 30 * z
        ps.append((r.random() * W, r.random(), 20 + 60 * r.random(), r.integers(1, 3), r.integers(1, 4),
                   r.random() * 6.283, r.random() * 6.283, sprite(rad, 0.35 if z > .25 else 1.0),
                   (215 if z < .25 else 62) * (0.6 + 0.4 * r.random()),
                   (0.35 + 0.2 * r.random(), 0.72 + 0.1 * r.random(), 1.0)))
    p = writer("dust.mp4", 25)
    for i in range(N):
        t = i / N
        img = np.zeros((H, W, 3), np.float32)
        for x, y, amp, k, k2, ph, ph2, sp, a, col in ps:
            yy = ((y - t) % 1.0) * (H + 120) - 60
            tw = 0.55 + 0.45 * np.sin(6.283 * k2 * t + ph2)
            stamp(img, sp, x + amp * np.sin(6.283 * k * t + ph), yy, col, a * tw)
        p.stdin.write(np.clip(img, 0, 255).astype(np.uint8).tobytes())
    p.stdin.close(); p.wait()


def light() -> None:
    w, h = W // 8, H // 8
    y, x = np.mgrid[0:h, 0:w].astype(np.float32)
    x /= w; y /= h
    blobs = [(-0.05, 0.25, .42, (0.10, 0.42, 1.0), 1, 0.0), (1.05, 0.7, .40, (0.12, 0.30, 1.0), 1, 2.4),
             (0.85, -0.1, .34, (0.30, 0.65, 1.0), 2, 1.2), (0.1, 1.1, .30, (0.35, 0.15, 0.9), 1, 4.2)]
    r = np.random.default_rng(3)
    grain = [r.normal(0, 1.1, (H, W, 3)).astype(np.float32) for _ in range(6)]   # chống vệt màu (banding)
    p = writer("light.mp4", 27)
    for i in range(N):
        t = 6.2832 * i / N
        img = np.zeros((h, w, 3), np.float32)
        for bx, by, s, col, k, ph in blobs:
            cx = bx + 0.10 * np.sin(k * t + ph)
            cy = by + 0.16 * np.cos(k * t + ph * 1.7)
            a = 175 * (0.55 + 0.45 * np.sin(k * t + ph * 0.6))
            g = np.exp(-(((x - cx) * 1.5) ** 2 + (y - cy) ** 2) / (s * s))
            img += g[..., None] * np.float32(col) * a
        big = cv2.resize(img, (W, H), interpolation=cv2.INTER_CUBIC)
        big += grain[i % 6] * (big > 4)
        p.stdin.write(np.clip(big, 0, 255).astype(np.uint8).tobytes())
    p.stdin.close(); p.wait()


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    snow(); dust(); light()
    W, H = H, W          # bản dọc cho video 9:16, 4:5…
    SUFFIX = "_doc"
    snow(); dust(); light()
    for f in sorted(OUT.glob("*.mp4")):
        print(f.name, f.stat().st_size // 1024, "KB")

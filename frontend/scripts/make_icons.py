"""Regenerate the PWA icons in ../public (needs Pillow): python scripts/make_icons.py"""
from pathlib import Path

from PIL import Image, ImageDraw

OUT = Path(__file__).resolve().parents[1] / "public"


def gradient(size: int) -> Image.Image:
    img = Image.new("RGB", (size, size))
    px = img.load()
    a, b = (47, 91, 255), (124, 155, 255)
    for y in range(size):
        for x in range(size):
            t = (x + y) / (2 * size)
            px[x, y] = tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))
    return img


def tile(size: int, pad_ratio: float, rounded: bool) -> Image.Image:
    bg = gradient(size).convert("RGBA")
    if rounded:
        mask = Image.new("L", (size, size), 0)
        ImageDraw.Draw(mask).rounded_rectangle([0, 0, size - 1, size - 1], radius=int(size * 0.25), fill=255)
        bg.putalpha(mask)
    d = ImageDraw.Draw(bg)
    pad = int(size * pad_ratio)
    inner = size - 2 * pad
    gap = int(inner * 0.12)
    cell = (inner - gap) // 2
    r = int(cell * 0.25)
    cells = [(0, 0, (255, 255, 255, 255)), (1, 0, (255, 255, 255, 140)), (0, 1, (255, 255, 255, 140)), (1, 1, (255, 209, 102, 255))]
    for cx, cy, col in cells:
        x0, y0 = pad + cx * (cell + gap), pad + cy * (cell + gap)
        d.rounded_rectangle([x0, y0, x0 + cell, y0 + cell], radius=r, fill=col)
    return bg


for name, size, pad, rounded in [
    ("pwa-192.png", 192, 0.28, True),
    ("pwa-512.png", 512, 0.28, True),
    ("pwa-maskable-512.png", 512, 0.34, False),  # full-bleed, content inside the safe zone
    ("apple-touch-icon.png", 180, 0.28, False),
]:
    tile(size, pad, rounded).save(OUT / name)
    print("wrote", name)

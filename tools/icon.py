#!/usr/bin/env python3
"""Draw the catalog icon: a polar disc, navy ocean with a white ice cap.

A plain mark of this mirror's own, not NSIDC's or NOAA's logo.
Run: python tools/icon.py  (writes catalog/_assets/icon.png, 256 x 256)
"""
import math
from pathlib import Path

from PIL import Image, ImageDraw

OUT = Path(__file__).resolve().parent.parent / "catalog" / "_assets" / "icon.png"
S = 1024
img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
d = ImageDraw.Draw(img)
d.ellipse([32, 32, S - 32, S - 32], fill="#0b2545")
# an irregular ice cap: a wobbly closed curve around the centre
pts = []
for i in range(360):
    a = math.radians(i)
    r = S * (0.27 + 0.035 * math.sin(3 * a) + 0.025 * math.sin(7 * a + 1) + 0.015 * math.cos(11 * a))
    pts.append((S / 2 + r * math.cos(a), S / 2 + r * math.sin(a)))
d.polygon(pts, fill="#ffffff")
d.ellipse([32, 32, S - 32, S - 32], outline="#8db4d6", width=28)
img.resize((256, 256), Image.LANCZOS).save(OUT, optimize=True)
print(OUT, OUT.stat().st_size)

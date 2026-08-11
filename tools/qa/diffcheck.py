"""Report per-keypress change magnitude so a tiny animating element
(clock, spinner) can't masquerade as 'the UI responded'."""
import glob
import os
import sys

from PIL import Image, ImageChops

pattern = sys.argv[1] if len(sys.argv) > 1 else "frames3/[0-9]*.png"
frames = sorted(glob.glob(pattern))
prev = None
small = []
for f in frames:
    im = Image.open(f).convert("RGB")
    if prev is not None:
        bb = ImageChops.difference(prev[1], im).getbbox()
        area = 0 if bb is None else (bb[2] - bb[0]) * (bb[3] - bb[1])
        if area < 20000:          # smaller than a card = suspicious
            small.append((os.path.basename(prev[0]),
                          os.path.basename(f), area))
    prev = (f, im)
print(f"{len(frames)} frames; {len(small)} transitions with tiny/no change")
for a, b, area in small:
    print(f"   {a} -> {b}  area={area}")

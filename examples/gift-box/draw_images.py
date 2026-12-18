"""Draws the images of this example into ./img (they are committed; run this only to change them).

Needs Pillow. Everything is drawn here: no third-party artwork.
"""
import json, math, os
from PIL import Image, ImageDraw, ImageFilter
here = os.path.dirname(os.path.abspath(__file__))
img = os.path.join(here, "img")
os.makedirs(img, exist_ok=True)
W, H = 750, 1000

# background: vertical gradient (opaque)
bg = Image.new("RGB", (W, H))
px = bg.load()
for y in range(H):
    t = y / (H - 1)
    c = (int(255 - 25 * t), int(236 - 70 * t), int(214 - 110 * t))
    for x in range(W):
        px[x, y] = c
bg.save(os.path.join(img, "bg.png"))

def canvas(w, h):
    im = Image.new("RGBA", (w * 4, h * 4), (0, 0, 0, 0))
    return im, ImageDraw.Draw(im)
def done(im, name, w, h):
    im.resize((w, h), Image.LANCZOS).save(os.path.join(img, name))

# gift box 320x300
im, d = canvas(320, 300)
d.rounded_rectangle([40*4, 110*4, 280*4, 290*4], radius=18*4, fill=(226, 60, 60, 255))
d.rounded_rectangle([24*4, 70*4, 296*4, 130*4], radius=14*4, fill=(240, 84, 76, 255))
d.rectangle([146*4, 70*4, 174*4, 290*4], fill=(255, 205, 80, 255))
d.ellipse([96*4, 14*4, 160*4, 78*4], outline=(255, 205, 80, 255), width=14*4)
d.ellipse([160*4, 14*4, 224*4, 78*4], outline=(255, 205, 80, 255), width=14*4)
done(im, "gift.png", 320, 300)

# coin 96x96
im, d = canvas(96, 96)
d.ellipse([4*4, 4*4, 92*4, 92*4], fill=(255, 196, 46, 255), outline=(214, 140, 20, 255), width=5*4)
d.ellipse([26*4, 26*4, 70*4, 70*4], outline=(214, 140, 20, 255), width=4*4)
done(im, "coin.png", 96, 96)

# star 80x80
im, d = canvas(80, 80)
pts = []
for i in range(10):
    r = 38 if i % 2 == 0 else 16
    a = -math.pi / 2 + i * math.pi / 5
    pts.append(((40 + r * math.cos(a)) * 4, (40 + r * math.sin(a)) * 4))
d.polygon(pts, fill=(255, 255, 255, 255))
done(im, "star.png", 80, 80)

# button 360x96
im, d = canvas(360, 96)
d.rounded_rectangle([0, 0, 360*4 - 1, 96*4 - 1], radius=48*4, fill=(255, 112, 40, 255))
done(im, "button.png", 360, 96)
print("wrote", sorted(os.listdir(img)))

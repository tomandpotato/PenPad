"""从 PenPad 的图标生成 Android 各密度 launcher 图标。"""
import io
import os
import sys

ANDROID = os.path.dirname(os.path.abspath(__file__))
PAD = os.path.dirname(ANDROID)
sys.path.insert(0, PAD)

from server import build_icons, _icons  # noqa: E402
from PIL import Image  # noqa: E402

DENSITIES = {
    "mdpi": 48,
    "hdpi": 72,
    "xhdpi": 96,
    "xxhdpi": 144,
    "xxxhdpi": 192,
}

build_icons()
src = Image.open(io.BytesIO(_icons["/icon-512.png"])).convert("RGBA")

for name, size in DENSITIES.items():
    d = os.path.join(ANDROID, "res", "mipmap-%s" % name)
    os.makedirs(d, exist_ok=True)
    img = src.resize((size, size), Image.LANCZOS)
    out = os.path.join(d, "ic_launcher.png")
    img.save(out, "PNG")
    print("%-8s %2dx%-2d  %s" % (name, size, size, out))

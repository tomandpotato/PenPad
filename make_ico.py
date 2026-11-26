import io
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from server import build_icons, _icons  # noqa: E402
from PIL import Image  # noqa: E402

build_icons()
img = Image.open(io.BytesIO(_icons["/icon-512.png"]))
img.save(
    os.path.join(HERE, "icon.ico"),
    sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
)
print("icon.ico ok:", os.path.getsize(os.path.join(HERE, "icon.ico")), "bytes")

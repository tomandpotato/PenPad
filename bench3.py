"""在真实屏幕帧上对比三种 JPEG 编码器。"""
import io
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "vendor"))

import mss
import numpy as np
from PIL import Image

N = 20


def bench(label, fn):
    try:
        fn()
    except Exception as e:
        print("%-26s FAILED: %s" % (label, e))
        return
    t0 = time.perf_counter()
    for _ in range(N):
        fn()
    dt = (time.perf_counter() - t0) / N
    print("%-26s %6.2f ms" % (label, dt * 1000))


with mss.mss() as sct:
    raw = sct.grab(sct.monitors[1])
arr = np.frombuffer(raw.bgra, np.uint8).reshape(raw.height, raw.width, 4)
print("frame: %dx%d" % (raw.width, raw.height))
print()

bench("ascontiguousarray BGRA->RGB",
      lambda: np.ascontiguousarray(arr[:, :, 2::-1]))
rgb = np.ascontiguousarray(arr[:, :, 2::-1])
img = Image.fromarray(rgb)

bench("PIL Image.fromarray", lambda: Image.fromarray(rgb))

def pil_save():
    b = io.BytesIO()
    img.save(b, "JPEG", quality=78)
    return b.getvalue()

bench("PIL save q78", pil_save)

try:
    import simplejpeg
    bench("simplejpeg RGB q78",
          lambda: simplejpeg.encode_jpeg(rgb, quality=78, colorspace="RGB"))
    bench("simplejpeg RGB q78 fastdct",
          lambda: simplejpeg.encode_jpeg(rgb, quality=78, colorspace="RGB",
                                         fastdct=True, fastupsample=True))
except Exception as e:
    print("simplejpeg:", e)

try:
    import turbojpeg
    print("turbojpeg attrs:", [a for a in dir(turbojpeg) if a in
                               ("compress", "BGRX", "BGRA", "BGR", "RGB")])
    bench("turbojpeg BGRX",
          lambda: turbojpeg.compress(arr, quality=78,
                                     pixel_format=turbojpeg.BGRX))
except Exception as e:
    print("turbojpeg BGRX:", e)

try:
    import turbojpeg
    bench("turbojpeg BGRA",
          lambda: turbojpeg.compress(arr, quality=78,
                                     pixel_format=turbojpeg.BGRA))
except Exception as e:
    print("turbojpeg BGRA:", e)

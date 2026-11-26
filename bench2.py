"""对比 mss vs dxcam，以及 PIL reduce vs resize。"""
import io
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "vendor"))

import numpy as np
from PIL import Image

N = 30


def bench(label, fn):
    try:
        fn()
    except Exception as e:
        print("%-28s FAILED: %s" % (label, e))
        return None
    t0 = time.perf_counter()
    for _ in range(N):
        fn()
    dt = (time.perf_counter() - t0) / N
    print("%-28s %6.2f ms   (%5.1f fps)" % (label, dt * 1000, 1.0 / dt))
    return dt


print("=== dxcam ===")
try:
    import dxcam
    cam = dxcam.create(output_idx=0)
    t_dx = bench("dxcam grab", lambda: cam.grab())
    f = cam.grab()
    print("   frame dtype/shape:", None if f is None else (f.dtype, f.shape))
    del cam
except Exception as e:
    print("dxcam unusable:", e)
    t_dx = None

print()
print("=== mss ===")
import mss
with mss.mss() as sct:
    mon = sct.monitors[1]
    t_mss = bench("mss grab", lambda: sct.grab(mon))
    raw = sct.grab(mon)

    img = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")
    t_from = bench("Image.frombytes", lambda: Image.frombytes(
        "RGB", raw.size, raw.bgra, "raw", "BGRX"))

    t_resize = bench("resize 1920->1600 BILINEAR",
                     lambda: img.resize((1600, 900), Image.BILINEAR))
    t_reduce = bench("reduce(2) 1920->960", lambda: img.reduce(2))
    red = img.reduce(2)

    def enc(im, q):
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=q, optimize=False)
        return buf.getvalue()

    t_j960 = bench("jpeg 960x540 q72", lambda: enc(red, 72))
    print("   960 payload: %d KB" % (len(enc(red, 72)) // 1024))
    t_j1600 = bench("jpeg 1600x900 q70", lambda: enc(img.resize((1600, 900), Image.BILINEAR), 70))

print()
print("=== 结论 ===")
if t_dx:
    print("dxcam 单帧: %.2f ms" % (t_dx * 1000))
print("mss 单帧:   %.2f ms" % (t_mss * 1000))
if t_dx:
    total = t_dx + 2.0 + t_reduce + t_j960
    print("dxcam + reduce(2) + jpeg960 预估: %.1f ms -> %.0f fps"
          % (total * 1000, 1 / total))

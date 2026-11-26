"""测 PenPad 抓屏管线每一段的耗时，找出 25fps 的瓶颈。"""
import io
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "vendor"))

import mss
from PIL import Image

N = 40


def bench(label, fn):
    fn()  # warmup
    t0 = time.perf_counter()
    for _ in range(N):
        fn()
    dt = (time.perf_counter() - t0) / N
    print("%-22s %6.2f ms   (%5.1f fps)" % (label, dt * 1000, 1.0 / dt))
    return dt


with mss.mss() as sct:
    mon = sct.monitors[1]
    print("monitor: %dx%d" % (mon["width"], mon["height"]))
    print()

    t_grab = bench("mss grab %dx%d" % (mon["width"], mon["height"]),
                   lambda: sct.grab(mon))

    raw = sct.grab(mon)
    t_from = bench("Image.frombytes", lambda: Image.frombytes(
        "RGB", raw.size, raw.bgra, "raw", "BGRX"))
    img = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")

    t_r1600 = bench("resize -> 1600x900", lambda: img.resize((1600, 900), Image.BILINEAR))
    t_r1280 = bench("resize -> 1280x720", lambda: img.resize((1280, 720), Image.BILINEAR))
    t_r960 = bench("resize -> 960x540", lambda: img.resize((960, 540), Image.BILINEAR))

    small1600 = img.resize((1600, 900), Image.BILINEAR)
    small1280 = img.resize((1280, 720), Image.BILINEAR)

    def enc(im, q):
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=q, optimize=False)
        return buf.getvalue()

    t_j70 = bench("jpeg 1600 q70", lambda: enc(small1600, 70))
    size70 = len(enc(small1600, 70))
    t_j60 = bench("jpeg 1600 q60", lambda: enc(small1600, 60))
    size60 = len(enc(small1600, 60))
    t_j1280_70 = bench("jpeg 1280 q70", lambda: enc(small1280, 70))
    size1280 = len(enc(small1280, 70))

    print()
    print("payload: 1600q70=%d KB   1600q60=%d KB   1280q70=%d KB"
          % (size70 // 1024, size60 // 1024, size1280 // 1024))
    print()
    print("串行总耗时（当前配置）: %.2f ms -> %.1f fps"
          % ((t_grab + t_from + t_r1600 + t_j70) * 1000,
             1.0 / (t_grab + t_from + t_r1600 + t_j70)))
    print("串行总耗时（1280 方案）: %.2f ms -> %.1f fps"
          % ((t_grab + t_from + t_r1280 + t_j1280_70) * 1000,
             1.0 / (t_grab + t_from + t_r1280 + t_j1280_70)))

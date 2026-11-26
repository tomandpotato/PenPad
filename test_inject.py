"""自检：向屏幕注入一条带压力的笔迹，然后截图看画图里有没有线。"""
import math
import os
import sys
import time

sys.path.insert(0, r"H:\编程区\tablet-pad")
from server import PenInjector  # noqa: E402

import mss  # noqa: E402


def main():
    inj = PenInjector()
    print("pen device ok, screen %dx%d" % (inj.sw, inj.sh))

    n = 90
    x0, x1 = 0.22, 0.78
    mid_y = 0.50
    amp = 0.13

    ok = inj.send("down", x0, mid_y, pressure=0.35, tilt_x=-10, tilt_y=0)
    print("down ->", ok)
    fails = 0
    for i in range(1, n + 1):
        t = i / n
        x = x0 + (x1 - x0) * t
        y = mid_y + amp * math.sin(t * math.pi * 4) * (1 - 0.35 * t)
        p = 0.15 + 0.85 * abs(math.sin(t * math.pi * 2))
        if not inj.send("move", x, y, pressure=p, tilt_x=-12, tilt_y=int(-8 * math.sin(t * 6))):
            fails += 1
        time.sleep(0.008)
    inj.send("up", x1, mid_y, pressure=0.0)
    print("moves done, fails:", fails)
    inj.close()
    time.sleep(0.6)

    with mss.mss() as sct:
        img = sct.grab(sct.monitors[1])
    out = os.path.join(os.path.dirname(os.path.abspath(__file__)), "test-shot.png")
    mss.tools.to_png(img.rgb, img.size, output=out)
    print("screenshot ->", out)


if __name__ == "__main__":
    main()

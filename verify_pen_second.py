#!/usr/bin/env python3
"""副屏模式的笔验收：把画布放到虚拟屏上，从 TCP 发 9 笔，画出来截图。

和老的 verify_pen.py 的区别：
    老脚本按「主屏」全屏开窗，归一化坐标却按「整块虚拟屏」映射，
    一旦切到副屏模式，笔就全落到虚拟屏上——那块屏上没有窗口，白画。
    这个版本先问 displays 要虚拟屏的矩形，把窗口摆在那儿，
    再按同样的归一化坐标发笔，画出来的东西就在同一块屏上。

用法：
    python verify_pen_second.py --wait 6
"""
import argparse
import os
import socket
import struct
import sys
import threading
import time
import tkinter as tk

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "vendor"))

import displays                                    # noqa: E402

PORT = 8767


def recv_exact(s, n):
    buf = b""
    while len(buf) < n:
        d = s.recv(n - len(buf))
        if not d:
            raise ConnectionError("closed")
        buf += d
    return buf


class App:
    def __init__(self, args, mon):
        self.args = args
        self.mon = mon
        self.root = tk.Tk()
        # 关键：窗口摆到虚拟屏上，且尺寸和虚拟屏一致。
        # Tk 的 +X+Y 是屏幕坐标，虚拟屏在主屏右边时 X 是 1920。
        self.root.geometry("%dx%d+%d+%d" % (mon["w"], mon["h"], mon["x"], mon["y"]))
        self.root.overrideredirect(False)
        self.root.attributes("-topmost", True)
        self.root.configure(bg="#101010")
        self.cv = tk.Canvas(self.root, bg="#101010", highlightthickness=0)
        self.cv.pack(fill="both", expand=True)

        self.last = None
        self.strokes = 0
        self.moves = 0
        self.pts = {}

        self.cv.bind("<Button-1>", self.on_down)
        self.cv.bind("<B1-Motion>", self.on_move)
        self.cv.bind("<ButtonRelease-1>", self.on_up)

        self.root.after(600, self.force_focus)
        self.root.after(1200, lambda: threading.Thread(target=self.send,
                                                       daemon=True).start())
        self.root.after(1200 + int(args.wait * 1000), self.shoot)

    def force_focus(self):
        try:
            self.root.lift()
            self.root.focus_force()
            self.root.update()
            print("window geometry: %s x %s +%s +%s"
                  % (self.root.winfo_width(), self.root.winfo_height(),
                     self.root.winfo_x(), self.root.winfo_y()), flush=True)
        except Exception as e:
            print("[focus]", e, flush=True)

    def on_down(self, e):
        self.last = (e.x, e.y)
        self.strokes += 1
        print("down #%d at canvas (%d,%d)" % (self.strokes, e.x, e.y), flush=True)

    def on_move(self, e):
        if self.last is not None:
            self.cv.create_line(self.last[0], self.last[1], e.x, e.y,
                                fill="#5cc8ff", width=4)
            self.last = (e.x, e.y)
            self.moves += 1

    def on_up(self, e):
        self.last = None

    def send(self):
        try:
            s = socket.create_connection(("127.0.0.1", PORT), timeout=10)
            s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            recv_exact(s, 16)
            l = struct.unpack(">I", recv_exact(s, 4))[0]
            recv_exact(s, l)
            l = struct.unpack(">I", recv_exact(s, 4))[0]
            recv_exact(s, l)

            def drain():
                try:
                    while s.recv(65536):
                        pass
                except Exception:
                    pass

            threading.Thread(target=drain, daemon=True).start()
            time.sleep(0.5)

            # 3 列 x 3 行，短竖笔。归一化坐标是「这个平板视野」的比例，
            # 服务端会乘到虚拟屏的矩形上。
            # 坐标全部留在屏内，别让笔撞到边缘（撞边缘那圈不算有效测试）
            xs = (0.15, 0.5, 0.85)
            ys = (0.20, 0.45, 0.70)
            span = 0.18
            step = span / 6.0
            gap = self.args.gap / 1000.0
            for y in ys:
                for x in xs:
                    s.sendall(struct.pack(">BfffffI", 1, x, y, 0.7, 0, 0, 0))
                    for k in range(6):
                        time.sleep(gap)
                        s.sendall(struct.pack(">BfffffI", 2, x, y + step * (k + 1),
                                              0.7, 0, 0, 0))
                    s.sendall(struct.pack(">BfffffI", 3, x, y + span, 0.0, 0, 0, 0))
                    time.sleep(0.05)
            print("sent 9 strokes", flush=True)
            try:
                s.close()
            except Exception:
                pass
        except Exception as e:
            print("[send err]", e, flush=True)

    def shoot(self):
        try:
            import mss
            with mss.mss() as sct:
                raw = sct.grab({"left": self.mon["x"], "top": self.mon["y"],
                                "width": self.mon["w"], "height": self.mon["h"]})
            from PIL import Image
            img = Image.frombytes("RGB", (raw.width, raw.height), raw.bgra,
                                  "raw", "BGRX")
            out = os.path.join(HERE, "pen_second_check.png")
            img.save(out)
            # 数一下蓝色笔迹像素，判断到底有没有画上去
            blue = sum(1 for p in img.resize((480, 300)).getdata()
                       if p[2] > 150 and p[0] < 120 and p[1] > 130)
            print("saved %s  blue_px=%d" % (out, blue), flush=True)
        except Exception as e:
            print("[shot err]", e, flush=True)
        print("strokes_seen=%d moves=%d" % (self.strokes, self.moves), flush=True)
        self.root.after(300, self.root.destroy)

    def run(self):
        self.root.mainloop()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--wait", type=float, default=6)
    ap.add_argument("--gap", type=float, default=16, help="每个 move 的间隔 ms")
    args = ap.parse_args()
    displays.enable_dpi_awareness()
    mon = displays.resolve("virtual", log=print)
    print("target: %s %dx%d at (%d,%d)" % (mon["device"], mon["w"], mon["h"],
                                           mon["x"], mon["y"]), flush=True)
    App(args, mon).run()
    return 0


if __name__ == "__main__":
    sys.exit(main())

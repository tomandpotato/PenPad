#!/usr/bin/env python3
"""验证笔迹：开一个全屏置顶画布，让 PenPad 服务把笔注入进来，然后截图。

目的：把「快速甩笔出 n 字」直接画出来看一眼，而不是靠猜日志。

原理：服务端注入的是真笔事件，Windows 默认把笔事件转成鼠标消息，
Tk 画布收到 Button-1 / Motion 就能画线。截图用的是全屏抓图，
所以 DSH 抢前台也不影响「画布上到底有没有线」。

用法：
    python verify_pen.py                # 5 笔竖线，甩着画
    python verify_pen.py --sleep 2      # 每笔内部的节奏
"""
import argparse
import ctypes
import os
import socket
import struct
import sys
import threading
import time
import tkinter as tk

HERE = os.path.dirname(os.path.abspath(__file__))
PORT = 8767
user32 = ctypes.WinDLL("user32", use_last_error=True)


def recv_exact(s, n):
    buf = b""
    while len(buf) < n:
        d = s.recv(n - len(buf))
        if not d:
            raise ConnectionError("closed")
        buf += d
    return buf


class App:
    def __init__(self, args):
        self.args = args
        self.root = tk.Tk()
        self.root.attributes("-topmost", True)
        self.root.attributes("-fullscreen", False)
        # 窗口必须铺满整个屏幕：注入坐标是归一化到虚拟桌面的，
        # 窗口小一块的话笔迹就画到窗口外面去了。
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        self.root.geometry("%dx%d+0+0" % (sw, sh))
        self.root.configure(bg="black")
        self.cv = tk.Canvas(self.root, bg="#101010", highlightthickness=0)
        self.cv.pack(fill="both", expand=True)
        self.last = None
        self.strokes = 0
        self.event_count = 0
        self.hwnd = None

        self.cv.bind("<Button-1>", self.on_down)
        self.cv.bind("<B1-Motion>", self.on_move)
        self.cv.bind("<ButtonRelease-1>", self.on_up)
        self.cv.bind("<Motion>", self.on_hover)

        self.root.after(400, self.force_focus)
        self.root.after(1200, lambda: threading.Thread(
            target=self.send, daemon=True).start())
        self.root.after(1200 + int(args.wait * 1000), self.shoot)

    def force_focus(self):
        self.root.lift()
        self.root.focus_force()
        self.hwnd = int(self.root.winfo_id())
        # 顶层窗口句柄（GetForegroundWindow 拿到的是顶层）
        try:
            top = user32.GetAncestor(self.hwnd, 2)  # GA_ROOT
            if top:
                self.hwnd = top
            user32.SetForegroundWindow(top)
        except Exception:
            pass
        print("hwnd=%s" % self.hwnd, flush=True)

    def on_down(self, e):
        self.last = (e.x, e.y)
        self.strokes += 1
        self.event_count += 1

    def on_move(self, e):
        if self.last is not None:
            self.cv.create_line(self.last[0], self.last[1], e.x, e.y,
                                fill="#5cc8ff", width=3)
            self.last = (e.x, e.y)
            self.event_count += 1

    def on_up(self, e):
        self.last = None

    def on_hover(self, e):
        self.event_count += 1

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

            w = self.root.winfo_width()
            h = self.root.winfo_height()
            print("canvas %dx%d" % (w, h), flush=True)
            n = self.args.strokes
            for i in range(n):
                x = 0.15 + (i % 5) * 0.15
                y0, y1 = 0.18, 0.82
                s.sendall(struct.pack(">BfffffI", 1, x, y0, 0.6, 0, 0, 0))
                for k in range(self.args.moves):
                    time.sleep(self.args.gap_ms / 1000.0)
                    frac = (k + 1) / (self.args.moves + 1)
                    s.sendall(struct.pack(">BfffffI", 2, x,
                                          y0 + (y1 - y0) * frac, 0.6, 0, 0, 0))
                s.sendall(struct.pack(">BfffffI", 3, x, y1, 0.0, 0, 0, 0))
                time.sleep(self.args.between_ms / 1000.0)
            print("sent %d strokes" % n, flush=True)
            try:
                s.close()
            except Exception:
                pass
        except Exception as e:
            print("[send err]", e, flush=True)

    def shoot(self):
        try:
            fg = user32.GetForegroundWindow()
            print("foreground=%s mine=%s match=%s"
                  % (fg, self.hwnd, fg == self.hwnd), flush=True)
            from PIL import ImageGrab
            img = ImageGrab.grab()
            out = os.path.join(HERE, "pen_draw_check.png")
            img.save(out)
            print("saved %s" % out, flush=True)
        except Exception as e:
            print("[shot err]", e, flush=True)
        print("strokes_seen=%d events=%d" % (self.strokes, self.event_count),
              flush=True)
        self.root.after(200, self.root.destroy)

    def run(self):
        self.root.mainloop()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--strokes", type=int, default=5)
    ap.add_argument("--moves", type=int, default=6)
    ap.add_argument("--gap-ms", type=float, default=16)
    ap.add_argument("--between-ms", type=float, default=0)
    ap.add_argument("--wait", type=float, default=7)
    args = ap.parse_args()
    App(args).run()
    return 0


if __name__ == "__main__":
    sys.exit(main())

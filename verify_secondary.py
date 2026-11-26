#!/usr/bin/env python3
"""副屏（V2.2）验收：笔到底落在哪一台显示器上，误差多少像素。

为什么单独写一个脚本：
    副屏最容易翻车的不是画面，是笔。笔的归一化坐标必须先乘上「被抓的那块
    屏在虚拟桌面里的矩形」，再交给 InjectSyntheticPointerInput；少乘这一步，
    平板上点哪里都会画到主屏去。而「点四个角看看」这种手工验收既记不下数字，
    也测不出「抬笔丢了」这类只在快速连笔时出现的毛病。

它怎么验：
    在目标显示器上铺一张无边框黑窗口（它自己就是画布），然后假装成平板连上
    PenPad（和 App 一模一样的协议），按 3x3 网格发 9 笔。每笔都按「甩笔」的
    节奏发：up 紧跟在最后一个 move 后面 0ms —— 这正是 n 字的老病根，所以
    这个脚本同时是笔迹回归。最后把「画布收到的坐标」和「应该落到的坐标」逐点
    对比，打印误差表。

    每一笔都必须严格收到 1 次按下 + 1 次抬起。少了按下 = 笔没抬起来（n 字），
    少了抬起 = Windows 以为笔还按着，下一笔会从上一笔的终点拉一条斜线。

用法：
    # 平板先断开（App 里退出/关掉），PenPad 用副屏模式开着，然后：
    python verify_secondary.py
    python verify_secondary.py --display 1          # 指定第几块屏
    python verify_secondary.py --display 0 --dry-run   # 只做几何自检，不连服务

产物：
    终端里一张表 + verify_secondary_report.txt + verify_secondary.png（画布截图）

注意：
    1) 它会顶掉平板的连接（服务端同一时刻只喂得动一个客户端），测完平板重连。
    2) 窗口铺满目标屏，测试期间那块屏整块是黑的，别在副屏上留着不想被盖的东西。
    3) 这个脚本必须由「你自己双击/普通命令行」跑：DSH 那种受限令牌下
       CreateSyntheticPointerDevice 会返回 5，笔根本注入不进来（那是服务端的事，
       和这个脚本无关，但服务端如果也是受限令牌，这里会看到 0 笔落下）。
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
sys.path.insert(0, HERE)

import displays  # noqa: E402

PORT = 8767
user32 = ctypes.WinDLL("user32", use_last_error=True)
user32.SetWindowPos.restype = ctypes.c_bool
user32.SetWindowPos.argtypes = [ctypes.c_void_p, ctypes.c_void_p,
                                ctypes.c_int, ctypes.c_int,
                                ctypes.c_int, ctypes.c_int, ctypes.c_uint]
user32.GetWindowRect.argtypes = [ctypes.c_void_p,
                                 ctypes.POINTER(ctypes.c_long * 4)]
user32.GetAncestor.restype = ctypes.c_void_p
user32.GetAncestor.argtypes = [ctypes.c_void_p, ctypes.c_uint]
user32.GetForegroundWindow.restype = ctypes.c_void_p

HWND_TOPMOST = -1
SWP_SHOWWINDOW = 0x0040
SWP_NOACTIVATE = 0x0010

# 3x3 网格：四角 + 四边中点 + 正中心。
GRID = [(0.0, 0.0), (0.5, 0.0), (1.0, 0.0),
        (0.0, 0.5), (0.5, 0.5), (1.0, 0.5),
        (0.0, 1.0), (0.5, 1.0), (1.0, 1.0)]


def recv_exact(s, n):
    buf = b""
    while len(buf) < n:
        d = s.recv(n - len(buf))
        if not d:
            raise ConnectionError("连接被服务端关闭")
        buf += d
    return buf


class Canvas:
    """铺在目标显示器上的无边框黑窗口，记录每一次按下/移动/抬起。"""

    def __init__(self, mon, timeout=45.0):
        self.mon = mon
        self.events = []          # [(kind, x, y, t)]
        self.lock = threading.Lock()
        self.root = tk.Tk()
        self.root.overrideredirect(True)
        self.root.attributes("-topmost", True)
        self.root.configure(bg="#000000")
        self.cv = tk.Canvas(self.root, bg="#000000", highlightthickness=0,
                            cursor="crosshair")
        self.cv.pack(fill="both", expand=True)
        self.cv.bind("<Button-1>", lambda e: self._add("down", e))
        self.cv.bind("<B1-Motion>", lambda e: self._add("move", e))
        self.cv.bind("<ButtonRelease-1>", lambda e: self._add("up", e))
        self.hwnd = None
        self.deadline = time.time() + timeout

    def _add(self, kind, e):
        with self.lock:
            self.events.append((kind, e.x, e.y, time.time()))

    def place(self, show=True):
        """用 SetWindowPos 精确摆到显示器矩形上（Tk 的 geometry 处理负坐标会翻车）。

        show=False 时不显示，只把窗口挪到位——dry-run 用它做「零打扰」的几何自检。
        """
        # 顺序很讲究：先把 Tk 自己的窗口处理完（update 会按 wm geometry 铺一次
        # 默认的 378x265），再用 SetWindowPos 盖上去。反过来做的话，Tk 的后处理
        # 会把我们的矩形又改回去。
        self.root.update_idletasks()
        self.root.update()
        self.hwnd = int(self.root.winfo_id())
        top = user32.GetAncestor(self.hwnd, 2)   # GA_ROOT
        if top:
            self.hwnd = top
        flags = SWP_SHOWWINDOW if show else SWP_NOACTIVATE
        want = (int(self.mon["x"]), int(self.mon["y"]))
        size = (int(self.mon["w"]), int(self.mon["h"]))
        for _ in range(3):                       # 摆完读回来核对，偏了就再摆一次
            user32.SetWindowPos(self.hwnd, HWND_TOPMOST,
                                want[0], want[1], size[0], size[1], flags)
            got = (ctypes.c_long * 4)()
            if user32.GetWindowRect(self.hwnd, got) and                     tuple(got) == (want[0], want[1],
                                   want[0] + size[0], want[1] + size[1]):
                break
        if show:
            try:
                self.root.lift()
                self.root.focus_force()
            except Exception:
                pass
            user32.SetForegroundWindow(self.hwnd)
            if user32.GetForegroundWindow() != self.hwnd:
                print("[warn] 窗口没抢到前台，前几笔可能被系统当成「点一下激活」吃掉")
        self.rect = (want[0], want[1], want[0] + size[0], want[1] + size[1])

    def ensure_rect(self):
        """Tk 的 update 有可能把 wm geometry 重新套回去，测前再核一次矩形。"""
        got = (ctypes.c_long * 4)()
        if not user32.GetWindowRect(self.hwnd, got) or tuple(got) != self.rect:
            if hasattr(self, "rect"):
                user32.SetWindowPos(self.hwnd, HWND_TOPMOST,
                                    self.rect[0], self.rect[1],
                                    self.rect[2] - self.rect[0],
                                    self.rect[3] - self.rect[1],
                                    SWP_SHOWWINDOW)
                print("[warn] 窗口被 Tk 改回去了，已重新铺满：%s -> %s"
                      % (tuple(got), self.rect))

    def snapshot(self):
        with self.lock:
            return list(self.events)

    def close(self):
        try:
            self.root.destroy()
        except Exception:
            pass


class FakeTablet:
    """和 App 走同一套协议：读流头/SPS/PPS，然后往服务端灌笔事件。"""

    def __init__(self, host="127.0.0.1", port=PORT):
        self.sock = socket.create_connection((host, port), timeout=10)
        self.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        head = recv_exact(self.sock, 16)
        if head[:4] != b"PENP":
            raise RuntimeError("不是 PenPad 流头：%r" % head[:4])
        _magic, ver, w, h, fps, codec = struct.unpack(">4sHHHHB", head[:13])
        self.stream = {"ver": ver, "w": w, "h": h, "fps": fps, "codec": codec}
        n = struct.unpack(">I", recv_exact(self.sock, 4))[0]
        self.sps = recv_exact(self.sock, n)
        n = struct.unpack(">I", recv_exact(self.sock, 4))[0]
        self.pps = recv_exact(self.sock, n)
        threading.Thread(target=self._drain, daemon=True).start()

    def _drain(self):
        try:
            while True:
                if not self.sock.recv(65536):
                    break
        except Exception:
            pass

    def stroke(self, nx, ny, moves=3, gap=0.010):
        """一笔：down → 几个 move → up（up 紧贴最后一个 move，模拟甩笔）。"""
        def send(kind, x, y, p):
            self.sock.sendall(
                struct.pack(">BfffffI", {"down": 1, "move": 2, "up": 3}[kind],
                            x, y, p, 0.0, 0.0, 0))
        send("down", nx, ny, 0.6)
        for _ in range(moves):
            time.sleep(gap)
            send("move", nx, ny, 0.6)
        send("up", nx, ny, 0.0)      # 0ms —— 老代码就是在这儿把 up 吞掉的

    def close(self):
        try:
            self.sock.close()
        except Exception:
            pass


def analyze(events, mon, names=None):
    """把画布事件切成笔，逐笔对比期望坐标。"""
    strokes = []
    cur = None
    for kind, x, y, t in events:
        if kind == "down":
            if cur is not None:          # 上一笔没有 up 就来了新的 down
                cur["up"] = False
                cur["orphan"] = True
            cur = {"down_pos": (x, y), "moves": 0, "up": False, "up_pos": None}
            strokes.append(cur)
        elif kind == "move":
            if cur is not None:
                cur["moves"] += 1
        elif kind == "up":
            if cur is not None:
                cur["up"] = True
                cur["up_pos"] = (x, y)
                cur = None
    return strokes


# ============================================================
#  画面验收：平板上到底是「主屏的复制」还是「那块副桌面」
# ============================================================
def _adb_shot(path):
    """用 adb 抓一张平板截图。返回 (宽, 高)。"""
    import subprocess
    try:
        p = subprocess.run(["adb", "exec-out", "screencap", "-p"],
                           capture_output=True, timeout=30)
    except FileNotFoundError:
        import penpad_h264            # 退到项目里那套找 adb 的逻辑
        exe = penpad_h264.adb_path()
        if not exe:
            raise RuntimeError("找不到 adb（平板没插？）")
        p = subprocess.run([exe, "exec-out", "screencap", "-p"],
                           capture_output=True, timeout=30)
    if p.returncode != 0 or len(p.stdout) < 5000:
        raise RuntimeError("screencap 失败：%r" % (p.stderr or b"")[:200])
    with open(path, "wb") as f:
        f.write(p.stdout)
    from PIL import Image
    return Image.open(path).size


def _corr(a, b):
    """两张缩略图的皮尔逊相关系数（-1~1）。"""
    n = len(a)
    ma = sum(a) / n
    mb = sum(b) / n
    va = sum((x - ma) ** 2 for x in a)
    vb = sum((y - mb) ** 2 for y in b)
    if va <= 0 or vb <= 0:
        return 0.0
    return sum((x - ma) * (y - mb) for x, y in zip(a, b)) / (va * vb) ** 0.5


def check_picture(out_dir=HERE):
    """对比「平板正在显示的画面」和「主屏」，判断是不是还在镜像主屏。

    为什么要自动判：
        「平板上是不是多了块空桌面」人一眼就知道，但验收清单要能写成脚本。
        镜像和副屏最大的区别就是**内容像不像主屏**——所以把两张图缩到
        96x60 灰阶算相关系数：还在镜像 ≥0.6，抓到别的屏幕就差得远。
        缩这么小是为了抗住「缩放不同、视频在动」这些无关差异。
    """
    from PIL import Image, ImageGrab
    tpath = os.path.join(out_dir, "verify_picture_tablet.png")
    tw, th = _adb_shot(tpath)
    print("[picture] 平板截图 %dx%d → %s" % (tw, th, tpath))

    mons = displays.list_monitors()
    prim = next((m for m in mons if m["primary"]), mons[0])
    pimg = ImageGrab.grab(bbox=(prim["x"], prim["y"],
                                prim["x"] + prim["w"], prim["y"] + prim["h"]),
                          all_screens=True)

    size = (96, 60)
    a = list(Image.open(tpath).convert("L").resize(size).tobytes())
    b = list(pimg.convert("L").resize(size).tobytes())
    c = _corr(a, b)
    print("[picture] 和主屏 %s 的相关系数：%.3f" % (prim["device"], c))
    if c >= 0.60:
        print("[picture] FAIL —— 平板上还是主屏的复制，不是副桌面。"
              "检查 PenPad 是不是副屏模式、抓的是不是虚拟屏。")
        return 1
    print("[picture] PASS —— 画面和主屏不像，抓的确实是另一块屏。")
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--display", default="virtual",
                    help="virtual（默认，必须是虚拟屏）/ auto（有就用）/ 序号 / 设备名")
    ap.add_argument("--dry-run", action="store_true",
                    help="只验证窗口能不能摆到那块屏上，不连服务、不注入")
    ap.add_argument("--picture", action="store_true",
                    help="只验画面：比对平板截图和主屏，判断是不是还在镜像")
    ap.add_argument("--port", type=int, default=PORT)
    ap.add_argument("--timeout", type=float, default=45.0)
    args = ap.parse_args()

    displays.enable_dpi_awareness()

    try:
        mon = displays.resolve(args.display, log=print)
    except Exception as e:
        print("[target] %s" % e)
        print("         装法见 SECOND-SCREEN.md 第二节（一条 winget 命令 + 重启）。")
        return 3
    print("[target] %s「%s」%dx%d 位置(%d,%d)"
          % (mon["device"], mon["model"] or mon["adapter"],
             mon["w"], mon["h"], mon["x"], mon["y"]))

    if args.picture:
        return check_picture()

    if args.dry_run:
        cv = Canvas(mon, timeout=3)
        cv.place(show=False)      # 不显示：这一步只关心窗口落在哪
        got = (ctypes.c_long * 4)()
        ok = user32.GetWindowRect(cv.hwnd, got)
        want = (mon["x"], mon["y"], mon["x"] + mon["w"], mon["y"] + mon["h"])
        have = tuple(got) if ok else None
        cv.close()
        print("[dry-run] 期望窗口矩形 %s，实测 %s" % (want, have))
        if have == want:
            print("[dry-run] 摆位 PASS（窗口正好铺满 %s）。真验收去掉 --dry-run。"
                  % mon["device"])
            return 0
        print("[dry-run] 摆位 FAIL：窗口矩形和显示器不一致。")
        return 1

    # 连上服务端前先把窗口摆好：笔落下来的时候窗口必须在最前面，
    # 否则前三笔会被「点击激活窗口」吃掉。
    cv = Canvas(mon, timeout=args.timeout)
    cv.place()
    cv.root.update()
    time.sleep(0.6)

    try:
        tab = FakeTablet(port=args.port)
    except Exception as e:
        cv.close()
        print("[tcp] 连不上 127.0.0.1:%d：%s" % (args.port, e))
        print("      先把 PenPad 启动起来（副屏模式），再跑这个脚本。")
        return 2

    print("[stream] 服务端流头 %dx%d@%dfps codec=%d"
          % (tab.stream["w"], tab.stream["h"], tab.stream["fps"],
             tab.stream["codec"]))
    if (tab.stream["w"], tab.stream["h"]) != (mon["w"], mon["h"]):
        print("[warn] 流的尺寸和这块屏不一致：如果平板看到的是主屏，"
              "说明 PenPad 没开副屏模式")

    cv.ensure_rect()

    plan = []
    for i, (nx, ny) in enumerate(GRID):
        ex = int(nx * (mon["w"] - 1))
        ey = int(ny * (mon["h"] - 1))
        plan.append((nx, ny, ex, ey))
        print("[pen] 第 %d 笔 → 归一化(%.2f, %.2f) 期望画布(%d, %d)"
              % (i + 1, nx, ny, ex, ey))
        tab.stroke(nx, ny)
        cv.root.update()
        time.sleep(0.35)

    time.sleep(0.4)
    cv.root.update()
    events = cv.snapshot()
    strokes = analyze(events, mon)

    print()
    print("笔   归一化      期望(画布)     实测(画布)     误差     抬笔")
    print("-" * 66)
    ok_all = True
    max_err = 0
    for i, (nx, ny, ex, ey) in enumerate(plan):
        if i >= len(strokes):
            print("%-4d %-11s %-14s %-14s %-8s %s"
                  % (i + 1, "(%.2f,%.2f)" % (nx, ny), "(%d,%d)" % (ex, ey),
                     "—", "—", "未收到"))
            ok_all = False
            continue
        st = strokes[i]
        ax, ay = st["down_pos"]
        dx, dy = ax - ex, ay - ey
        err = max(abs(dx), abs(dy))
        max_err = max(max_err, err)
        good = err <= 3 and st["up"] and not st.get("orphan")
        ok_all = ok_all and good
        print("%-4d %-11s %-14s %-14s %-8s %s"
              % (i + 1, "(%.2f,%.2f)" % (nx, ny), "(%d,%d)" % (ex, ey),
                 "(%d,%d)" % (ax, ay), "(%+d,%+d)" % (dx, dy),
                 "✓" if st["up"] else "✗ 丢了"))
    print("-" * 66)
    downs = sum(1 for e in events if e[0] == "down")
    ups = sum(1 for e in events if e[0] == "up")
    print("事件：按下 %d / 抬起 %d / 移动 %d（发出 9 笔）"
          % (downs, ups, sum(1 for e in events if e[0] == "move")))
    print("最大误差：%d px" % max_err)

    if downs < len(plan):
        print("\n结论：FAIL —— 只收到 %d 笔按下。"
              "典型的 n 字病：笔抬不起来，下一笔被 Windows 拒了。" % downs)
    elif ups < downs:
        print("\n结论：FAIL —— 抬起比按下少 %d 次，Windows 里笔还按着。" % (downs - ups))
    elif max_err > 3:
        print("\n结论：FAIL —— 落点偏了 %d px，检查 set_target_rect 和 DPI。" % max_err)
    elif ok_all:
        print("\n结论：PASS —— 9 个点都落在 %s 上，误差 ≤ 3px。"
              % mon["device"])
    else:
        print("\n结论：FAIL —— 明细见上表。")

    shot = os.path.join(HERE, "verify_secondary.png")
    try:
        from PIL import ImageGrab
        img = ImageGrab.grab(bbox=(mon["x"], mon["y"],
                                   mon["x"] + mon["w"], mon["y"] + mon["h"]),
                             all_screens=True)
        img.save(shot)
        print("画布截图：%s" % shot)
    except Exception as e:
        print("截图失败：%s" % e)

    rep = os.path.join(HERE, "verify_secondary_report.txt")
    try:
        with open(rep, "w", encoding="utf-8") as f:
            f.write("target %s %dx%d at (%d,%d)\n"
                    % (mon["device"], mon["w"], mon["h"], mon["x"], mon["y"]))
            f.write("stream %dx%d@%d\n" % (tab.stream["w"], tab.stream["h"],
                                           tab.stream["fps"]))
            f.write("downs=%d ups=%d max_err=%d pass=%s\n"
                    % (downs, ups, max_err, ok_all))
            for i, (nx, ny, ex, ey) in enumerate(plan):
                if i < len(strokes):
                    ax, ay = strokes[i]["down_pos"]
                    f.write("pen%d (%.2f,%.2f) expect(%d,%d) got(%d,%d) up=%s\n"
                            % (i + 1, nx, ny, ex, ey, ax, ay,
                               strokes[i]["up"]))
        print("报告：%s" % rep)
    except Exception as e:
        print("报告写失败：%s" % e)

    tab.close()
    cv.root.after(300, cv.close)
    try:
        cv.root.mainloop()
    except Exception:
        pass
    return 0 if ok_all else 1


if __name__ == "__main__":
    sys.exit(main())

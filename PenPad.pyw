#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
PenPad 启动器（界面 v2）

重做的原因只有三条：丑/挤、操作绕、看不出状态。所以这版只做三件事——

  1. 第一屏就是结论：大状态灯 + 一行字告诉你连上没有，右边直接摆帧率和延迟，
     不用再翻日志去找 [enc] 和 [lat]。
  2. 只有一个主按钮：没跑时是「开始串流」，跑起来自己变成「停止服务」，
     颜色跟着变。不用想现在该点哪个。
  3. 日志退到下面，可按级别筛。平时不占眼睛，出事了再拉开看。

没有引第三方界面库（CustomTkinter / ttkbootstrap 都要多带依赖、打包还得多收
data 文件）。整块界面用 Canvas 自绘，尺寸走一个全局 scale，125%/150% 也清楚。

后端逻辑（起服务 / adb / 显示器枚举 / 修路由）原样保留，只换了壳。
"""
import json
import os
import queue
import re
import socket
import subprocess
import sys
import threading
import time
import tkinter as tk
from tkinter import messagebox

HERE = os.path.dirname(os.path.abspath(__file__))
SERVER = os.path.join(HERE, "penpad_h264.py")
SERVER_MODULE = "penpad_h264"
CREATE_NO_WINDOW = 0x08000000
FROZEN = getattr(sys, "frozen", False)

if HERE not in sys.path:
    sys.path.insert(0, HERE)

try:
    import version as app_version
except Exception:                    # 极端情况下也别让界面起不来
    class _V:                        # 只给界面读版本号用
        VERSION = "dev"
        ANDROID_VERSION_NAME = "?"
        ANDROID_VERSION_CODE = 0
    app_version = _V()
import update_check
try:
    import displays
except Exception as _e:
    displays = None
    _DISPLAYS_ERR = str(_e)
else:
    _DISPLAYS_ERR = ""


# ============================================================
# 主题
# ============================================================
BG = "#0e1016"
CARD = "#181b24"
CARD_HI = "#1e2230"
LINE = "#262b38"
FG = "#e8eaf2"
DIM = "#8a90a6"
FAINT = "#5d6378"
ACCENT = "#5cc8ff"
OK = "#43d98a"
WARN = "#f5b544"
ERR = "#f56b6b"

DESIGN_W, DESIGN_H = 920, 704

RE_ENC = re.compile(r"\[enc\]\s*([\d.]+)\s*fps,\s*([\d.]+)\s*KB/s")
RE_PEN = re.compile(r"收到\s*(\d+)\s*成功\s*(\d+)\s*失败\s*(\d+)")
RE_LAT = re.compile(r"端到端\s*([\d.]+)ms\s*中位")
RE_MON = re.compile(r"\\.\\DISPLAY\d+「([^」]*)」(\d+)x(\d+)@(\d+)")


# ============================================================
# 服务模式（打包后 exe --server 走这里，和原来一样）
# ============================================================
def _run_server_mode():
    import traceback

    class _Tee:
        def __init__(self, *streams):
            self.streams = [s for s in streams if s is not None]

        def write(self, s):
            for st in self.streams:
                try:
                    st.write(s)
                    st.flush()
                except Exception:
                    pass

        def flush(self):
            for st in self.streams:
                try:
                    st.flush()
                except Exception:
                    pass

        def isatty(self):
            return False

    logf = None
    for candidate in (
        os.path.join(os.path.dirname(os.path.abspath(sys.argv[0])),
                     "penpad-server.log"),
        os.path.join(os.environ.get("TEMP", "."), "penpad-server.log"),
    ):
        try:
            logf = open(candidate, "a", encoding="utf-8", buffering=1)
            break
        except Exception:
            logf = None

    if logf is not None:
        sys.stdout = _Tee(logf, sys.stdout)
        sys.stderr = _Tee(logf, sys.stderr)
    elif sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")

    try:
        import importlib
        srv = importlib.import_module(SERVER_MODULE)
        return srv.main()
    except SystemExit as e:
        return e.code or 0
    except BaseException:
        traceback.print_exc()
    return 0


# ============================================================
# 环境探测
# ============================================================
def find_adb():
    for c in (r"G:\adb\adb.exe", os.path.join(HERE, "adb.exe")):
        if os.path.isfile(c):
            return c
    from shutil import which
    return which("adb")


def find_python():
    from shutil import which
    for name in ("python.exe", "python"):
        p = which(name)
        if p:
            return p
    return sys.executable


def detect_route_conflict():
    """手机开 USB 共享网络会自己发一条同跃点默认路由，抢走电脑出口。"""
    ps = (
        "$ErrorActionPreference='SilentlyContinue';"
        "Get-NetAdapter | Where-Object {"
        "  $_.InterfaceDescription -match 'Remote NDIS' -and $_.Status -eq 'Up'"
        "} | ForEach-Object {"
        "  $n = $_.Name;"
        "  $r = Get-NetRoute -InterfaceAlias $n -DestinationPrefix '0.0.0.0/0';"
        "  if ($r) { \"$n|$($r.InterfaceMetric)\" }"
        "}"
    )
    try:
        r = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
            capture_output=True, text=True, timeout=12,
            creationflags=CREATE_NO_WINDOW,
        )
    except Exception:
        return None
    for line in (r.stdout or "").splitlines():
        line = line.strip()
        if "|" not in line:
            continue
        name, _, metric_s = line.rpartition("|")
        try:
            metric = int(metric_s.strip())
        except ValueError:
            continue
        if metric < 100:
            return name.strip(), metric
    return None


def ui_config_path():
    base = os.environ.get("APPDATA") or HERE
    d = os.path.join(base, "PenPad")
    try:
        os.makedirs(d, exist_ok=True)
    except Exception:
        d = HERE
    return os.path.join(d, "ui.json")


def load_config():
    try:
        with open(ui_config_path(), "r", encoding="utf-8") as f:
            return json.load(f) or {}
    except Exception:
        return {}


def save_config(cfg):
    try:
        with open(ui_config_path(), "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


# ============================================================
# 自绘：圆角 / 文字 / 按钮
# ============================================================
class Draw:
    """所有尺寸都用设计坐标，画的时候乘 scale。"""

    def __init__(self, cv, scale):
        self.cv = cv
        self.s = scale

    def _round_pts(self, x0, y0, x1, y1, r, steps=7):
        import math
        pts = []
        for cx, cy, a0 in ((x1 - r, y0 + r, -90.0), (x1 - r, y1 - r, 0.0),
                           (x0 + r, y1 - r, 90.0), (x0 + r, y0 + r, 180.0)):
            for i in range(steps + 1):
                a = math.radians(a0 + 90.0 * i / steps)
                pts.extend((cx + r * math.cos(a), cy + r * math.sin(a)))
        return pts

    def rr(self, x, y, w, h, rad, fill, outline="", width=1, tags=()):
        s = self.s
        x0, y0, x1, y1 = x * s, y * s, (x + w) * s, (y + h) * s
        r = min(rad * s, (x1 - x0) / 2.0, (y1 - y0) / 2.0)
        ow = max(1, int(round(width * s))) if outline else 0
        return self.cv.create_polygon(
            self._round_pts(x0, y0, x1, y1, r), fill=fill or "",
            outline=outline or "", width=ow, tags=tags)

    def bar(self, x, y, w, h, fill, tags=()):
        s = self.s
        return self.cv.create_rectangle(
            x * s, y * s, (x + w) * s, (y + h) * s,
            fill=fill, outline="", tags=tags)

    def dot(self, cx, cy, r, fill, tags=()):
        s = self.s
        return self.cv.create_oval(
            (cx - r) * s, (cy - r) * s, (cx + r) * s, (cy + r) * s,
            fill=fill, outline="", tags=tags)

    def text(self, x, y, t, size=13, color=FG, anchor="w", bold=False,
             mono=False, tags=()):
        s = self.s
        fam = "Consolas" if mono else "Microsoft YaHei UI"
        style = "bold" if bold else "normal"
        return self.cv.create_text(
            x * s, y * s, text=t, anchor=anchor, fill=color,
            font=(fam, -int(round(size * s)), style), tags=tags)


class Button:
    """Canvas 上的按钮。颜色 / 文字 / 可用状态都能随后改。"""

    KINDS = {
        "primary": ("#2f7ce0", "", "#ffffff", "#3d8cf0"),
        "danger": ("#2a1d22", "#5c3038", "#ff8a8a", "#35232a"),
        "ghost": (CARD_HI, LINE, FG, "#262b3a"),
        "warn": ("#2e2515", "#6b5220", "#ffcb66", "#3a2f1b"),
        "flat": ("", "", DIM, CARD_HI),
    }

    def __init__(self, d, tag, x, y, w, h, label, cmd, kind="ghost",
                 size=13, bold=False, enabled=True, radius=None):
        self.d = d
        self.cv = d.cv
        self.tag = "btn_" + tag
        self.x, self.y, self.w, self.h = x, y, w, h
        self.label = label
        self.cmd = cmd
        self.kind = kind
        self.size = size
        self.bold = bold
        self.enabled = enabled
        self.radius = (h / 2.0 if radius is None else radius)
        self.hover = False
        self.items = []
        self.cv.tag_bind(self.tag, "<Button-1>", self._click)
        self.cv.tag_bind(self.tag, "<Enter>", self._enter)
        self.cv.tag_bind(self.tag, "<Leave>", self._leave)
        self._paint()

    def _colors(self):
        base, outline, fg, hover = self.KINDS.get(self.kind, self.KINDS["ghost"])
        if not self.enabled:
            if self.kind == "flat":
                return "", "", FAINT, ""
            return CARD, LINE, FAINT, ""
        if self.hover and hover:
            base = hover
        return base, outline, fg, hover

    def _paint(self):
        for it in self.items:
            self.cv.delete(it)
        self.items = []
        base, outline, fg, _ = self._colors()
        d = self.d
        if base:
            self.items.append(d.rr(self.x, self.y, self.w, self.h,
                                   self.radius, base, outline or "", 1,
                                   tags=(self.tag,)))
        elif outline:
            self.items.append(d.rr(self.x, self.y, self.w, self.h,
                                   self.radius, "", outline, 1,
                                   tags=(self.tag,)))
        self.items.append(d.text(self.x + self.w / 2.0, self.y + self.h / 2.0,
                                 self.label, self.size, fg, anchor="center",
                                 bold=self.bold, tags=(self.tag,)))

    def set(self, label=None, kind=None, enabled=None, cmd=None):
        dirty = False
        if label is not None and label != self.label:
            self.label = label
            dirty = True
        if kind is not None and kind != self.kind:
            self.kind = kind
            dirty = True
        if enabled is not None and bool(enabled) != self.enabled:
            self.enabled = bool(enabled)
            dirty = True
        if cmd is not None and cmd != self.cmd:
            self.cmd = cmd
        if dirty:
            self._paint()

    def _click(self, _e):
        if self.enabled and self.cmd:
            self.cmd()

    def _enter(self, _e):
        if self.enabled and not self.hover:
            self.hover = True
            self._recolor()

    def _leave(self, _e):
        if self.hover:
            self.hover = False
            self._recolor()

    def _recolor(self):
        """悬停只改颜色，绝不 delete + create。

        原来的写法是 _paint()：删掉图元再重建。但鼠标就压在按钮上，
        新建的图元又落在光标下，Tk 立刻再发 <Enter> → 再删再建……
        主线程在这个循环里出不来，任务管理器就显示「未响应」。
        栈长这样：_enter → _paint → Canvas.delete / create_text。

        _paint() 仍然保留（结构真的变了时才用：label / kind 改）。
        """
        base, outline, fg, _ = self._colors()
        try:
            if base and len(self.items) >= 2:
                self.cv.itemconfigure(self.items[0], fill=base,
                                      outline=(outline or ""))
                self.cv.itemconfigure(self.items[1], fill=fg)
            elif self.items:
                self.cv.itemconfigure(self.items[-1], fill=fg)
        except Exception:
            pass

# ============================================================
# 主程序
# ============================================================
class PenPadApp:
    def __init__(self, root, scale):
        self.root = root
        self.s = scale
        self.cfg = load_config()

        self.proc = None
        self.logq = queue.Queue()
        self.uiq = queue.Queue()   # 后台线程 -> 主线程的界面操作队列
        self.clients = 0
        self.adb = find_adb()
        self.python = find_python()
        self.route_conflict = None
        self.second_screen = bool(self.cfg.get("second_screen", False))
        self.virtual_mon = None
        self.pen_broken = False
        self.mon_desc = ""

        self.m_fps = 0.0
        self.m_bw = 0.0
        self.m_lat = 0.0
        self.m_recv = 0
        self.m_fail = 0

        self.lines = []
        self.filter = self.cfg.get("log_filter", "all")
        self.log_max = 1500

        # 心跳要在 _build_ui 之前就位 —— 真卡在界面构造上也能被抓到。
        self._hb = time.time()
        self.root.after(200, self._heartbeat)
        threading.Thread(target=self._watchdog, daemon=True).start()

        self._build_ui()
        self._refresh_display()
        self.log_line("界面就绪。点「开始串流」", "dim")
        self._poll()
        self._tick()
        # 先把窗口画出来，再去碰 adb / 端口。
        # 这两件事都可能是几秒级的同步调用，放在 __init__ 里会让窗口
        # 一出现就被 Windows 判成「未响应」。
        self.root.after(250, self._check_device_bg)
        self.root.after(500, self._port_check_bg)
        # 4 秒后再查更新：先把窗口和主要状态画出来，不让网络拖慢启动
        self.root.after(4000, self._auto_update_check)


    # ---------------- 后台任务 ----------------
    def _post(self, fn, *args):
        """从任意线程把界面操作排回主线程执行。

        Tk 不是线程安全的：后台线程直接碰控件会偶发崩溃/卡死，
        所以后台只负责跑阻塞调用，改界面统一走这个队列。
        """
        self.uiq.put((fn, args))

    def _heartbeat(self):
        self._hb = time.time()
        self.root.after(500, self._heartbeat)

    def _watchdog(self):
        """界面线程卡住时，把整个进程的线程栈写进 _ui_hang.log。

        光看「未响应」三个字什么也查不出来；有了栈才知道是卡在 adb、
        卡在显示器枚举，还是跨线程写 Tcl。每 30 秒最多记一次，不刷屏。
        """
        import faulthandler
        path = os.path.join(HERE, "_ui_hang.log")
        while True:
            time.sleep(2.0)
            gap = time.time() - self._hb
            if gap < 8.0:
                continue
            try:
                with open(path, "a", encoding="utf-8") as f:
                    f.write("\n===== %s  界面线程已 %0.1f 秒没响应 =====\n"
                            % (time.strftime("%Y-%m-%d %H:%M:%S"), gap))
                    f.flush()
                    faulthandler.dump_traceback(file=f, all_threads=True)
            except Exception:
                pass
            time.sleep(30)

    def _check_device_bg(self):
        threading.Thread(target=self.check_device, args=(True,),
                         daemon=True).start()

    def _port_check_bg(self):
        try:
            busy = self._port_open()
        except Exception:
            busy = False
        if busy:
            self.log_line("8767 上已经有服务在跑了（可能是别处起的）。"
                          "要用这个窗口管它，先把外面那个停掉。", "warn")

    # ---------------- 窗口骨架 ----------------
    def _build_ui(self):
        r = self.root
        r.title("PenPad — 平板数位屏")
        r.configure(bg=BG)
        r.geometry("%dx%d" % (int(DESIGN_W * self.s), int(DESIGN_H * self.s)))
        r.minsize(int(800 * self.s), int(620 * self.s))
        try:
            ico = os.path.join(getattr(sys, "_MEIPASS", HERE), "icon.ico")
            if os.path.isfile(ico):
                r.iconbitmap(ico)
        except Exception:
            pass

        self.cv = tk.Canvas(r, bg=BG, highlightthickness=0, bd=0)
        self.cv.pack(fill="both", expand=True)
        self.d = Draw(self.cv, self.s)
        self.buttons = {}
        self.stat_cards = {}
        self.it = {}

        self._draw_header()
        self._draw_state_card()
        self._draw_stats()
        self._draw_actions()
        self._draw_log_panel()
        self._draw_footer()

        self.root.bind("<F5>", lambda e: self.toggle_service())
        self.root.bind("<Control-l>", lambda e: self.clear_log())
        self.root.bind("<F1>", lambda e: self.open_manual())

    def _draw_header(self):
        d, P = self.d, 22
        d.text(P, 34, "PenPad", 21, ACCENT, bold=True)
        d.text(P + 92, 36, "平板当数位屏", 12, DIM)
        self.it["adb"] = d.text(DESIGN_W - P, 36, "ADB —", 11, FAINT, anchor="e")
        d.bar(P, 58, DESIGN_W - 2 * P, 1, LINE)

    def _draw_state_card(self):
        d, P = self.d, 22
        X, Y, W, H = P, 68, DESIGN_W - 2 * P, 150
        d.rr(X, Y, W, H, 16, CARD, LINE, 1)
        cx, cy = X + 58, Y + 74
        self.it["halo"] = d.dot(cx, cy, 30, "#12151d")
        self.it["dot"] = d.dot(cx, cy, 12, FAINT)
        self.it["state"] = d.text(X + 104, Y + 60, "未启动", 24, FG, bold=True)
        self.it["sub"] = d.text(X + 104, Y + 92,
                                "点下面的按钮开始，平板上打开 PenPad 就能画",
                                12.5, DIM)
        fx = X + W - 240
        lx = X + W - 124
        d.text(fx, Y + 44, "帧率", 11, FAINT)
        self.it["fps"] = d.text(fx, Y + 78, "—", 32, FG, bold=True, mono=True)
        d.text(fx + 76, Y + 90, "fps", 11, FAINT)
        d.text(lx, Y + 44, "延迟", 11, FAINT)
        self.it["lat"] = d.text(lx, Y + 78, "—", 32, FG, bold=True, mono=True)
        d.text(lx + 76, Y + 90, "ms", 11, FAINT)

    def _draw_stats(self):
        d, P = self.d, 22
        gap = 14.0
        w = (DESIGN_W - 2 * P - 2 * gap) / 3.0
        y = 232
        for i, (key, title) in enumerate(
                (("bw", "带宽"), ("pen", "笔事件"), ("cli", "平板连接"))):
            x = P + i * (w + gap)
            d.rr(x, y, w, 88, 14, CARD, LINE, 1)
            d.text(x + 18, y + 24, title, 11, FAINT)
            val = d.text(x + 18, y + 54, "—", 19, FG, bold=True, mono=True)
            lab = d.text(x + 18, y + 72, "", 10, FAINT)
            self.stat_cards[key] = (val, lab)

    def _draw_actions(self):
        y = 340
        self.buttons["main"] = Button(
            self.d, "main", 22, y, 210, 52, "开始串流", self.toggle_service,
            kind="primary", size=14, bold=True, radius=14)
        self.buttons["second"] = Button(
            self.d, "second", 246, y, 132, 52,
            "副屏 开" if self.second_screen else "副屏 关",
            self.toggle_second_screen, kind="ghost", size=12.5, radius=14)
        self.buttons["open"] = Button(
            self.d, "open", 392, y, 148, 52, "在平板上打开",
            self.open_tablet, kind="ghost", size=12.5, radius=14)
        self.buttons["test"] = Button(
            self.d, "test", 554, y, 118, 52, "测试笔",
            self.test_pen, kind="ghost", size=12.5, radius=14)
        # 槽位按钮：按情况变成「修复上网」或「以管理员重启」
        self.buttons["extra"] = Button(
            self.d, "extra", 686, y, 118, 52, "修复上网",
            self.fix_route, kind="ghost", size=12.5, radius=14, enabled=False)

    def _draw_log_panel(self):
        d, P = self.d, 22
        X, Y, W, H = P, 412, DESIGN_W - 2 * P, 258
        d.rr(X, Y, W, H, 16, CARD, LINE, 1)
        d.text(X + 22, Y + 26, "运行日志", 13, FG, bold=True)

        self.buttons["clear"] = Button(
            d, "clear", X + W - 366, Y + 13, 58, 28, "清空",
            self.clear_log, kind="flat", size=11.5, radius=14)
        for i, (key, label, val) in enumerate((
                ("f_all", "全部", "all"), ("f_warn", "警告", "warn"),
                ("f_err", "错误", "err"))):
            self.buttons[key] = Button(
                d, key, X + W - 298 + i * 68, Y + 13, 62, 28, label,
                (lambda v=val: self.set_filter(v)), kind="flat",
                size=11.5, radius=14)
        d.bar(X + 16, Y + 48, W - 32, 1, LINE)

        self.log = tk.Text(
            self.cv, bg=CARD, fg=DIM, insertbackground=FG, relief="flat",
            bd=0, highlightthickness=0, wrap="none", padx=10, pady=6,
            font=("Consolas", -int(round(11.5 * self.s))), spacing1=1,
            spacing3=2)
        for tag, color in (("ok", OK), ("warn", WARN), ("err", ERR),
                           ("dim", FAINT), ("info", DIM), ("hi", FG)):
            self.log.tag_configure(tag, foreground=color)
        self.log.configure(state="disabled")
        self.log.bind("<MouseWheel>", self._on_wheel)
        self.cv.create_window((X + 14) * self.s, (Y + 54) * self.s,
                              window=self.log, anchor="nw",
                              width=(W - 28) * self.s,
                              height=(H - 66) * self.s)
        self._sync_filter_buttons()

    def _draw_footer(self):
        self.buttons["checkup"] = Button(
            self.d, "checkup", 22, 676, 60, 24, "体检",
            self.run_checkup, kind="ghost", size=10.5, radius=12)
        self.it["footer"] = self.d.text(
            92, 690, "v%s · 8767 · 等平板来连" % app_version.VERSION,
            10.5, FAINT)
        x = DESIGN_W - 22
        self.buttons["manual"] = Button(
            self.d, "manual", x - 92, 676, 92, 24, "说明书 F1",
            self.open_manual, kind="ghost", size=10.5, radius=12)
        x -= 92 + 8
        self.buttons["pair"] = Button(
            self.d, "pair", x - 92, 676, 92, 24, "扫码绑定",
            self.show_pairing, kind="ghost", size=10.5, radius=12)
        x -= 92 + 8
        # 有更新时这个按钮会变成醒目的黄，不弹窗打断
        self.buttons["update"] = Button(
            self.d, "update", x - 100, 676, 100, 24, "检查更新",
            self.check_updates, kind="ghost", size=10.5, radius=12)

    # ---------------- 状态刷新 ----------------
    def _state(self):
        if self.proc is None or self.proc.poll() is not None:
            return "idle"
        return "live" if self.clients > 0 else "waiting"

    def update_view(self):
        st = self._state()
        if st == "idle":
            title = "未启动"
            sub = "点下面的按钮开始，平板上打开 PenPad 就能画"
            dot = FAINT
        elif st == "waiting":
            title = "等待平板连接"
            sub = "服务在跑 —— 平板连 USB 共享网络、点桌面图标"
            dot = WARN
        else:
            title = "已连接"
            sub = "平板正在把这块屏当数位屏用"
            dot = OK
        pen_warn = self.pen_broken and st != "idle"
        if pen_warn:
            sub = "笔注入不可用（画面照常）—— 点「以管理员重启」才有压感"
            dot = WARN

        self.cv.itemconfigure(self.it["state"], text=title)
        self.cv.itemconfigure(self.it["sub"], text=sub,
                              fill=(WARN if pen_warn else DIM))
        self.cv.itemconfigure(self.it["dot"], fill=dot)
        self.cv.itemconfigure(
            self.it["halo"],
            fill={"idle": "#12151d", "waiting": "#241f12",
                  "live": "#12241b"}[st])

        self.cv.itemconfigure(
            self.it["fps"], text=("%.0f" % self.m_fps) if self.m_fps else "—")
        self.cv.itemconfigure(
            self.it["lat"], text=("%.1f" % self.m_lat) if self.m_lat else "—")

        val, lab = self.stat_cards["bw"]
        if self.m_bw >= 1024:
            self.cv.itemconfigure(val, text="%.1f" % (self.m_bw / 1024.0))
            self.cv.itemconfigure(lab, text="MB/s")
        else:
            self.cv.itemconfigure(
                val, text=("%.0f" % self.m_bw) if self.m_bw else "—")
            self.cv.itemconfigure(lab, text="KB/s")

        val, lab = self.stat_cards["pen"]
        if self.m_recv or self.m_fail:
            self.cv.itemconfigure(val, text=str(self.m_recv),
                                  fill=(ERR if self.m_fail else FG))
            self.cv.itemconfigure(lab, text="失败 %d" % self.m_fail,
                                  fill=(ERR if self.m_fail else FAINT))
        else:
            self.cv.itemconfigure(val, text="—", fill=FAINT)
            self.cv.itemconfigure(lab, text="还没收到笔", fill=FAINT)

        val, lab = self.stat_cards["cli"]
        self.cv.itemconfigure(val, text=str(self.clients))
        self.cv.itemconfigure(lab, text="台在连" if self.clients else "等着平板")

        b = self.buttons["main"]
        if st == "idle":
            b.set(label="开始串流", kind="primary", enabled=True)
        else:
            b.set(label="停止服务", kind="danger", enabled=True)

        self.buttons["second"].set(
            label="副屏 开" if self.second_screen else "副屏 关")

        self._sync_extra()

        parts = ["v%s" % app_version.VERSION, "8767"]
        if self.mon_desc:
            parts.append(self.mon_desc)
        if self.adb:
            parts.append("adb")
        self.cv.itemconfigure(self.it["footer"], text=" · ".join(parts))

    def _sync_extra(self):
        b = self.buttons["extra"]
        if self.pen_broken and self._state() != "idle":
            b.set(label="以管理员重启", kind="warn", enabled=True,
                  cmd=self.restart_as_admin)
        elif self.route_conflict:
            b.set(label="修复上网", kind="warn", enabled=True,
                  cmd=self.fix_route)
        else:
            b.set(label="修复上网", kind="ghost", enabled=False,
                  cmd=self.fix_route)

    # ---------------- 日志 ----------------
    def log_line(self, text, level="info"):
        ts = time.strftime("%H:%M:%S")
        self.lines.append((ts, text, level))
        if len(self.lines) > self.log_max:
            del self.lines[:200]
        if self._level_pass(level):
            self._insert(text, level, ts)

    def _level_pass(self, level):
        if self.filter == "all":
            return True
        if self.filter == "warn":
            return level in ("warn", "err")
        return level == "err"

    def _insert(self, text, level, ts=None):
        self.log.configure(state="normal")
        prefix = ("[%s] " % ts) if ts else ""
        self.log.insert("end", prefix + text + "\n", level)
        self.log.see("end")
        self.log.configure(state="disabled")

    def _render_log(self):
        self.log.configure(state="normal")
        self.log.delete("1.0", "end")
        self.log.configure(state="disabled")
        for ts, text, level in self.lines[-400:]:
            if self._level_pass(level):
                self._insert(text, level, ts)

    def set_filter(self, f):
        self.filter = f
        self.cfg["log_filter"] = f
        save_config(self.cfg)
        self._sync_filter_buttons()
        self._render_log()

    def _sync_filter_buttons(self):
        for key, val in (("f_all", "all"), ("f_warn", "warn"), ("f_err", "err")):
            b = self.buttons.get(key)
            if not b:
                continue
            on = (self.filter == val)
            for it in b.items:
                try:
                    if self.cv.type(it) == "text":
                        self.cv.itemconfigure(it, fill=(FG if on else FAINT))
                except Exception:
                    pass

    def clear_log(self):
        self.lines = []
        self.log.configure(state="normal")
        self.log.delete("1.0", "end")
        self.log.configure(state="disabled")

    def _on_wheel(self, e):
        self.log.yview_scroll(int(-e.delta / 120), "units")
        return "break"

    # ---------------- 服务 ----------------
    def toggle_service(self):
        if self.proc and self.proc.poll() is None:
            self.stop()
        else:
            self.start()

    def start(self):
        if self.proc and self.proc.poll() is None:
            return
        if self._port_open():
            self.log_line("8767 被别的程序占着了，先把它关掉", "err")
            return

        self.pen_broken = False
        self.m_fps = self.m_bw = self.m_lat = 0.0
        self.m_recv = self.m_fail = 0
        self.clients = 0

        if self.adb:
            threading.Thread(target=self.setup_tunnel, daemon=True).start()
        self._refresh_display()
        extra = ["--display", "auto"] if self.second_screen else []
        self.log_line("启动服务%s" % ("（副屏模式）" if self.second_screen else ""),
                      "hi")
        cmd = (([sys.executable, "--server"] if FROZEN
                else [self.python, SERVER]) + extra)
        try:
            env = os.environ.copy()
            env["PYTHONIOENCODING"] = "utf-8"
            env["PYTHONUTF8"] = "1"
            self.proc = subprocess.Popen(
                cmd, cwd=HERE, stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT, creationflags=CREATE_NO_WINDOW,
                env=env)
        except Exception as e:
            self.log_line("启动失败：%s" % e, "err")
            return
        threading.Thread(target=self._pump, args=(self.proc,),
                         daemon=True).start()
        self.root.after(1200, self._after_start)

    def _after_start(self):
        if self.proc and self.proc.poll() is None:
            self.log_line("服务起来了。平板上打开 PenPad 就行。", "ok")
            self.root.after(3000, self._check_route)
            self.root.after(12000, self._remind_if_no_client)
        else:
            self.log_line("服务没起来，看上面的错误", "err")

    def stop(self):
        proc, self.proc = self.proc, None
        self.clients = 0
        self.m_fps = self.m_bw = self.m_lat = 0.0
        if proc is not None and proc.poll() is None:
            self.log_line("停止服务…", "warn")
        threading.Thread(target=self._stop_worker, args=(proc,),
                         daemon=True).start()

    def _stop_worker(self, proc):
        """后台收尾：等服务真的退，再拆 adb 隧道。

        这一段原来跑在界面线程上（wait 4s + adb reverse 12s），
        点「停止服务」或者关窗口时就会卡成「未响应」。
        """
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
                try:
                    proc.wait(timeout=4)
                except subprocess.TimeoutExpired:
                    proc.kill()
            except Exception:
                pass
        if self.adb:
            self._adb("reverse", "--remove-all")

    def _pump(self, proc):
        try:
            for raw in iter(proc.stdout.readline, b""):
                line = raw.decode("utf-8", "replace").rstrip()
                if line:
                    self.logq.put(line)
        except Exception:
            pass

    def _port_open(self, port=8767):
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.4):
                return True
        except Exception:
            return False

    # ---------------- adb ----------------
    def _adb(self, *args, timeout=12):
        if not self.adb:
            return None
        try:
            return subprocess.run([self.adb, *args], capture_output=True,
                                  text=True, timeout=timeout,
                                  creationflags=CREATE_NO_WINDOW)
        except Exception as e:
            self._post(self.log_line, "adb 调用失败：%s" % e, "err")
            return None

    def check_device(self, quiet=False):
        r = self._adb("devices", "-l")
        if r is None:
            self._post(self._set_adb_label, "ADB 不可用", FAINT)
            return None
        devs = [ln.strip() for ln in r.stdout.splitlines()
                if "\tdevice" in ln or " device " in ln]
        if not devs:
            self._post(self._set_adb_label, "ADB · 无设备", FAINT)
            if not quiet:
                self._post(self.log_line,
                           "没看到已授权设备。检查 USB 调试 / 平板上点允许。",
                           "warn")
            return None
        line = devs[0]
        serial = line.split()[0]
        model = ""
        for tok in line.split():
            if tok.startswith("model:"):
                model = tok.split(":", 1)[1]
        self._post(self._set_adb_label, "ADB · %s" % (model or serial), OK)
        return serial

    def _set_adb_label(self, text, color):
        self.cv.itemconfigure(self.it["adb"], text=text, fill=color)

    def setup_tunnel(self):
        # 注意：这个函数跑在后台线程里（start() 起的），绝不能直接碰控件。
        # 原来这里直接 self.log_line(...)，而 log_line 会写 Text 控件——
        # 在 Windows 上 Tcl 不是线程安全的，跨线程写会让主线程永久挂起，
        # 表现就是窗口「未响应」。统一走 _post 排回主线程。
        if not self.check_device(quiet=True):
            self._post(self.log_line,
                       "adb 没看到设备，跳过隧道（走 USB 共享网络也一样）", "dim")
            return
        self._adb("start-server")
        r = self._adb("reverse", "tcp:8767", "tcp:8767")
        if r and r.returncode == 0:
            self._post(self.log_line, "adb 隧道就绪（老方式，可选）", "ok")
        else:
            self._post(self.log_line, "adb 隧道没建起来，不影响新方式", "warn")

    # ---------------- 显示器 / 副屏 ----------------
    def _refresh_display(self):
        if displays is None:
            self.virtual_mon = None
            self.mon_desc = "显示器模块没加载"
            return
        try:
            mons = displays.list_monitors()
        except Exception as e:
            self.log_line("枚举显示器失败：%s" % e, "err")
            return
        self.virtual_mon = next((m for m in mons if m["virtual"]), None)
        prim = next((m for m in mons if m["primary"]), None)
        if self.second_screen and self.virtual_mon:
            m = self.virtual_mon
            self.mon_desc = "%dx%d 副屏" % (m["w"], m["h"])
        elif prim:
            self.mon_desc = "%dx%d 主屏" % (prim["w"], prim["h"])
        else:
            self.mon_desc = ""

    def toggle_second_screen(self):
        want = not self.second_screen
        if want and not self.virtual_mon:
            self.log_line("没找到虚拟屏 —— 副屏要先装一块虚拟显示器。", "warn")
            self.log_line("  管理员 PowerShell：", "dim")
            self.log_line("  winget install --id=VirtualDrivers.Virtual-Display-Driver -e",
                          "dim")
            return
        self.second_screen = want
        self.cfg["second_screen"] = want
        save_config(self.cfg)
        if want:
            self.log_line("副屏模式：抓虚拟屏，笔坐标映射到那块屏。", "ok")
            self.log_line("  平板要画的窗口拖到「屏幕 2」", "dim")
            if self.proc and self.proc.poll() is None:
                self.log_line("  服务正在跑 —— 要先停再启动才生效", "warn")
        else:
            self.log_line("回到主屏模式", "dim")
        self._refresh_display()
        self.update_view()

    # ---------------- 其它操作 ----------------
    def open_manual(self):
        """打开内置电子说明书（docs/manual.html）。

        打包后文件在 _MEIPASS/docs 下，源码运行时在项目 docs 下。
        用系统默认浏览器打开——不额外引 WebView 依赖。
        """
        import webbrowser
        base = getattr(sys, "_MEIPASS", HERE)
        path = os.path.join(base, "docs", "manual.html")
        if not os.path.isfile(path):
            path = os.path.join(HERE, "docs", "manual.html")
        if not os.path.isfile(path):
            self.log_line("没找到说明书：docs/manual.html（打包时漏了？）", "warn")
            return
        try:
            webbrowser.open("file:///" + path.replace("\\", "/"))
            self.log_line("说明书已用默认浏览器打开", "dim")
        except Exception as e:
            self.log_line("打开说明书失败：%s" % e, "err")

    # ---------------- 一键体检 ----------------
    def run_checkup(self):
        """把「为什么跑不起来」一次性判清楚。

        只读：不装驱动、不改注册表、不写文件。跑在后台线程——
        编码器探测第一次要真跑几秒 ffmpeg，在主线程会卡成未响应。
        """
        b = self.buttons.get("checkup")
        if b is not None:
            b.set(label="体检中…", enabled=False)
        self.log_line("开始体检…", "hi")
        threading.Thread(target=self._checkup_worker, daemon=True).start()

    def _checkup_worker(self):
        rows = []          # (级别, 项目, 说明)；级别 ok / warn / err / info

        # 1. ffmpeg + 硬件编码器
        ffmpeg = ""
        try:
            import penpad_h264
            ffmpeg = penpad_h264.FFMPEG
        except Exception as e:
            rows.append(("err", "主程序", "模块导入失败：%s" % e))
        if ffmpeg:
            if os.path.isfile(ffmpeg):
                rows.append(("ok", "ffmpeg", "%s（%d KB）"
                             % (os.path.basename(ffmpeg),
                                os.path.getsize(ffmpeg) // 1024)))
                try:
                    import encoder
                    enc = encoder.detect(ffmpeg, log=lambda *a: None)
                    rows.append(("ok", "硬件编码", str(enc)))
                except Exception as e:
                    rows.append(("err", "硬件编码", "探测失败：%s" % str(e)[:150]))
            else:
                rows.append(("err", "ffmpeg", "找不到：%s" % ffmpeg))

        # 2. 显示器：主屏必须有，虚拟屏只有副屏模式才需要
        if displays is None:
            rows.append(("warn", "显示器", "displays 模块没加载：%s" % _DISPLAYS_ERR))
        else:
            try:
                mons = displays.list_monitors()
            except Exception as e:
                mons = []
                rows.append(("warn", "显示器", "枚举失败：%s" % e))
            prim = next((m for m in mons if m.get("primary")), None)
            virt = next((m for m in mons if m.get("virtual")), None)
            if prim:
                rows.append(("ok", "主屏", "%dx%d「%s」"
                             % (prim["w"], prim["h"], prim.get("name", ""))))
            else:
                rows.append(("err", "主屏", "一块显示器都没枚举到"))
            if virt:
                rows.append(("ok", "虚拟屏（副屏用）", "%dx%d「%s」"
                             % (virt["w"], virt["h"], virt.get("name", ""))))
            else:
                rows.append(("warn", "虚拟屏（副屏用）",
                             "没装 VDD —— 主屏串流不受影响"))

        # 3. 平板 / adb（没有 adb 不致命，USB 共享网络不走它）
        serial = None
        try:
            serial = self.check_device(quiet=True)
        except Exception:
            pass
        if serial:
            rows.append(("ok", "平板（adb）", serial))
        else:
            rows.append(("warn", "平板（adb）", "没看到设备；走 USB 共享网络可以不装 adb"))

        # 4. 端口
        if self._port_open():
            rows.append(("ok", "8767", "已经在监听（服务在跑）"))
        else:
            rows.append(("info", "8767", "空闲，点「开始串流」后才会监听"))
        if self._port_open(8769):
            rows.append(("warn", "8769", "被别的程序占着，扫码绑定会起不来"))

        # 5. 防火墙（查询不需要管理员）
        try:
            r = subprocess.run(
                ["netsh", "advfirewall", "firewall", "show", "rule",
                 "name=PenPad Stream TCP 8767"],
                capture_output=True, text=True, timeout=10,
                creationflags=CREATE_NO_WINDOW)
            if "8767" in (r.stdout or ""):
                rows.append(("ok", "防火墙", "8767 / 8768 / 8769 已放行"))
            else:
                rows.append(("warn", "防火墙",
                             "没找到规则 —— WiFi 连接受影响，USB 不受影响"))
        except Exception as e:
            rows.append(("warn", "防火墙", "查不了：%s" % e))

        # 6. 平板 App 的安装包
        apk = None
        for p in (os.path.join(HERE, "android", "PenPad.apk"),
                  os.path.join(getattr(sys, "_MEIPASS", HERE),
                               "android", "PenPad.apk")):
            if os.path.isfile(p):
                apk = p
                break
        if apk:
            rows.append(("ok", "平板 APK", "%s（%d KB）"
                         % (os.path.basename(apk),
                            os.path.getsize(apk) // 1024)))
        else:
            rows.append(("warn", "平板 APK", "没找到 android\\PenPad.apk"))

        # 7. 本机地址（平板手填 IP 时要用）
        try:
            import discovery
            ips = [ip for ip, _plen in discovery.list_ipv4_networks()
                   if discovery._is_usable(ip)]
            if ips:
                rows.append(("ok", "本机地址", " / ".join(ips)))
            else:
                rows.append(("warn", "本机地址", "没找到可用的 IPv4"))
        except Exception as e:
            rows.append(("info", "本机地址", "查不了：%s" % e))

        self._post(self._checkup_done, rows)

    def _checkup_done(self, rows):
        b = self.buttons.get("checkup")
        if b is not None:
            b.set(label="体检", enabled=True)
        mark = {"ok": "OK", "warn": "注意", "err": "缺失", "info": "信息"}
        tag = {"ok": "ok", "warn": "warn", "err": "err", "info": "dim"}
        for level, title, detail in rows:
            self.log_line("[%s] %s：%s" % (mark.get(level, "--"), title, detail),
                          tag.get(level, "dim"))
        bad = [r for r in rows if r[0] == "err"]
        warn = [r for r in rows if r[0] == "warn"]
        self.log_line("体检结束：%d 项，%d 缺失，%d 要注意"
                      % (len(rows), len(bad), len(warn)),
                      "err" if bad else ("warn" if warn else "ok"))
        if bad or warn:
            lines = ["%s：%s" % (t, d) for lv, t, d in rows
                     if lv in ("err", "warn")]
            messagebox.showwarning(
                "体检结果",
                "缺失 %d 项 / 注意 %d 项\n\n%s"
                % (len(bad), len(warn), "\n".join(lines[:8])),
                parent=self.root)
        else:
            messagebox.showinfo("体检结果", "全部就绪，可以开始串流了。",
                                parent=self.root)

    # ---------------- 版本 / 更新 ----------------
    def _update_idle(self):
        b = self.buttons.get("update")
        if b is not None:
            b.set(label="检查更新", kind="ghost", enabled=True,
                  cmd=self.check_updates)

    def _auto_update_check(self):
        """启动后后台查一次。没配更新源就完全不联网。"""
        if not update_check.feed_url():
            return
        self.check_updates(manual=False)

    def check_updates(self, manual=True):
        """查有没有新版本。

        manual=False 是启动时的自动检查：失败不打扰用户，只在日志里留一行。
        手动点的时候才弹提示——「我点了没反应」比「弹太多了」更难解释。
        """
        feed = update_check.feed_url()
        if not feed:
            if manual:
                messagebox.showinfo(
                    "还没有更新源",
                    "这个版本没有配置更新检查地址。\n\n"
                    "维护者在 version.py 里填好 UPDATE_FEED_URL 之后，\n"
                    "这里就能查有没有新版本。\n\n"
                    "当前版本：v%s" % app_version.VERSION,
                    parent=self.root)
            return
        b = self.buttons.get("update")
        if b is not None:
            b.set(label="检查中…", enabled=False)
        if manual:
            self.log_line("检查更新中…", "dim")

        def done(result):
            # 工作线程里不能碰 Tk，转回主线程
            self._post(self._on_update_checked, result, manual)

        update_check.check_async(feed, done)

    def _on_update_checked(self, result, manual):
        b = self.buttons.get("update")
        if result is None:
            if b is not None:
                b.set(label="检查更新", enabled=True, cmd=self.check_updates)
            if manual:
                self.log_line("检查更新失败：没网或更新源不可用（不影响使用）",
                              "warn")
            return

        if not result.get("has_update"):
            if b is not None:
                b.set(label="已是最新", enabled=True, cmd=self.check_updates)
            if manual:
                self.log_line("当前 v%s 已是最新" % result["current"], "ok")
            else:
                self.log_line("版本检查：v%s 已是最新" % result["current"],
                              "dim")
            self.root.after(6000, self._update_idle)
            return

        latest = result["latest"]
        self.log_line("发现新版本 v%s（当前 v%s）"
                      % (latest, result["current"]), "ok")
        if result.get("notes"):
            self.log_line("  " + str(result["notes"]).replace("\n", " "), "dim")
        if b is not None:
            b.set(label="有新版 v%s" % latest, kind="warn", enabled=True,
                  cmd=lambda: self._open_update(result))
        if manual:
            self._open_update(result)

    def _open_update(self, result):
        url = (result or {}).get("url") or ""
        if not url:
            messagebox.showinfo(
                "有新版本",
                "线上版本 v%s，当前 v%s。\n\n"
                "更新源没给下载地址，去发布页看看。"
                % (result.get("latest"), result.get("current")),
                parent=self.root)
            return
        import webbrowser
        try:
            webbrowser.open(url)
            self.log_line("已打开下载页：%s" % url, "dim")
        except Exception as e:
            self.log_line("打开下载页失败：%s（地址：%s）" % (e, url), "warn")

    def show_pairing(self):
        """出一个二维码：平板扫一下就直接连上，不依赖 UDP 发现。"""
        try:
            import pairing
        except Exception as e:
            self.log_line("扫码组件不可用：%s" % e, "err")
            return
        token = pairing.read_token(HERE)
        if not token:
            self.log_line("先点「开始串流」，配对码生成后再扫码", "warn")
            return
        old = getattr(self, "_pair_srv", None)
        if old is not None:
            try:
                old.stop()
            except Exception:
                pass
            self._pair_srv = None
        try:
            srv = pairing.PairServer(token).start()
            url = srv.url()
            png = pairing.save_png(url, os.path.join(HERE, "pair.png"))
            mat = pairing.qr_matrix(url)
        except Exception as e:
            self.log_line("二维码起不来：%s" % e, "err")
            return
        self._pair_srv = srv
        win = tk.Toplevel(self.root)
        win.title("扫码绑定")
        win.configure(bg="#101014")
        win.resizable(False, False)
        tk.Label(win, text="用平板/手机的相机扫这个码", bg="#101014",
                 fg="#e8e8ee", font=("Microsoft YaHei UI", 12)).pack(pady=(18, 8))
        n = len(mat)
        px = max(3, 300 // n)
        cv = tk.Canvas(win, width=n * px, height=n * px, bg="white",
                       highlightthickness=0)
        for y, row in enumerate(mat):
            for x, cell in enumerate(row):
                if cell:
                    cv.create_rectangle(x * px, y * px, (x + 1) * px,
                                        (y + 1) * px, fill="black", width=0)
        cv.pack(pady=8)
        tk.Label(win, text="配对码  %s" % token, bg="#101014", fg="#5ad18a",
                 font=("Consolas", 14, "bold")).pack(pady=(6, 2))
        tk.Label(win, text="%s:%d" % (srv.host, srv.stream_port),
                 bg="#101014", fg="#8a8a9a", font=("Consolas", 10)).pack()
        tk.Label(win, text="PNG：%s" % png, bg="#101014", fg="#5a5a6a",
                 font=("Microsoft YaHei UI", 9)).pack(pady=(8, 0))

        def _close():
            try:
                srv.stop()
            except Exception:
                pass
            self._pair_srv = None
            win.destroy()

        win.protocol("WM_DELETE_WINDOW", _close)

    def test_pen(self):
        import ctypes
        try:
            u = ctypes.WinDLL("user32", use_last_error=True)
            u.CreateSyntheticPointerDevice.restype = ctypes.c_void_p
            u.CreateSyntheticPointerDevice.argtypes = [
                ctypes.c_int, ctypes.c_uint32, ctypes.c_int]
            handle = u.CreateSyntheticPointerDevice(2, 1, 1)
            err = ctypes.get_last_error()
            if handle:
                u.DestroySyntheticPointerDevice.argtypes = [ctypes.c_void_p]
                u.DestroySyntheticPointerDevice(handle)
                self.log_line("自检：笔注入可用", "ok")
                self.pen_broken = False
            else:
                self.pen_broken = True
                self.log_line("自检：笔注入不可用（错误码 %d）" % err, "err")
                if err == 5:
                    self.log_line("  5 = 权限不够，点「以管理员重启」", "warn")
        except Exception as e:
            self.log_line("自检异常：%s" % e, "err")
        self.update_view()

    def open_tablet(self):
        threading.Thread(target=self._open_tablet_worker, daemon=True).start()

    def _open_tablet_worker(self):
        if not self.check_device(quiet=True):
            self._post(self.log_line, "在平板上点桌面图标就行（不用 adb）",
                       "dim")
            return
        r = self._adb("shell", "am", "start", "-n",
                      "com.penpad.app/.DisplayActivity")
        if r and r.returncode == 0:
            self._post(self.log_line, "已在平板上打开 PenPad", "ok")
        else:
            self._post(self.log_line, "打开失败，手动点桌面图标", "warn")

    def _check_route(self):
        threading.Thread(target=self._route_worker, daemon=True).start()

    def _route_worker(self):
        """后台跑 PowerShell 查网卡。

        它要起一个 powershell.exe，1~8 秒才回话；原来跑在界面线程上，
        点「开始串流」3 秒后界面就僵住——这就是「未响应」的头号来源。
        """
        try:
            conflict = detect_route_conflict()
        except Exception:
            conflict = None
        self._post(self._apply_route, conflict)

    def _apply_route(self, conflict):
        self.route_conflict = conflict
        if not conflict:
            self._sync_extra()
            return
        name, metric = conflict
        self.log_line("手机共享网络抢走了电脑的默认路由", "warn")
        self.log_line("  网卡「%s」跃点 %d，点右下角「修复上网」" % (name, metric),
                      "warn")
        self._sync_extra()

    def fix_route(self):
        if not self.route_conflict:
            return
        name, _ = self.route_conflict
        params = 'interface ipv4 set interface "%s" metric=9000' % name
        import ctypes
        try:
            rc = ctypes.windll.shell32.ShellExecuteW(
                None, "runas", "netsh", params, None, 1)
        except Exception as e:
            self.log_line("提权失败：%s" % e, "err")
            return
        if rc <= 32:
            self.log_line("没拿到管理员权限（%d），手动管理员运行：" % rc, "err")
            self.log_line("  netsh %s" % params, "dim")
        else:
            self.log_line("已请求管理员权限，改完上网就不走手机了", "ok")
            self.route_conflict = None
            self._sync_extra()

    def restart_as_admin(self):
        import ctypes
        try:
            if FROZEN:
                exe, args = sys.executable, ""
            else:
                exe, args = sys.executable, '"%s"' % os.path.abspath(__file__)
            rc = ctypes.windll.shell32.ShellExecuteW(
                None, "runas", exe, args, HERE, 1)
            if rc > 32:
                self.log_line("已请求管理员权限，确认 UAC 后新窗口会起来", "ok")
                self.root.after(400, self.close_quiet)
            else:
                self.log_line("没拿到管理员权限（%d）" % rc, "err")
        except Exception as e:
            self.log_line("提权重启失败：%s" % e, "err")

    def close_quiet(self):
        if self.proc and self.proc.poll() is None:
            try:
                self.proc.terminate()
            except Exception:
                pass
        self.root.destroy()

    def _remind_if_no_client(self):
        if not (self.proc and self.proc.poll() is None) or self.clients > 0:
            return
        self.log_line("12 秒了还没有平板连上来，按顺序查：", "warn")
        self.log_line("  1. 数据线是不是能传数据的那种", "warn")
        self.log_line("  2. 手机上 USB 共享网络开了吗", "warn")
        self.log_line("  3. 平板上点了 PenPad 图标吗", "warn")
        self.log_line("  4. 第一次连 Windows 会弹防火墙，点允许", "warn")

    # ---------------- 轮询 ----------------
    def _poll(self):
        while True:
            try:
                fn, args = self.uiq.get_nowait()
            except queue.Empty:
                break
            try:
                fn(*args)
            except Exception:
                pass
        while True:
            try:
                line = self.logq.get_nowait()
            except queue.Empty:
                break
            self._eat(line)
            self.log_line(line, self._level_of(line))
        self.root.after(80, self._poll)

    def _eat(self, line):
        """从服务输出里抠指标，界面上的数字就靠这里。"""
        m = RE_ENC.search(line)
        if m:
            try:
                self.m_fps = float(m.group(1))
                self.m_bw = float(m.group(2))
            except ValueError:
                pass
        m = RE_PEN.search(line)
        if m:
            self.m_recv = int(m.group(1))
            self.m_fail = int(m.group(3))
            if self.m_recv:
                self.pen_broken = False
        m = RE_LAT.search(line)
        if m:
            try:
                self.m_lat = float(m.group(1))
            except ValueError:
                pass
        if "[tcp] client" in line:
            if "gone" in line:
                self.clients = max(0, self.clients - 1)
            else:
                self.clients += 1
        if "笔注入不可用" in line:
            self.pen_broken = True
        m = RE_MON.search(line)
        if m:
            self.mon_desc = "%sx%s@%s" % (m.group(2), m.group(3), m.group(4))

    @staticmethod
    def _level_of(line):
        low = line.lower()
        if "错误" in line or "失败" in line or "不可用" in line \
                or "error" in low or "traceback" in low:
            return "err"
        if "抢走" in line or "没" in line or "warn" in low:
            return "warn"
        if "就绪" in line or "ok" in low or "完成" in line:
            return "ok"
        if line.startswith("[enc]") or line.startswith("[lat]"):
            return "dim"
        return "info"

    def _tick(self):
        if self.proc is not None and self.proc.poll() is not None:
            self.log_line("服务进程退出了", "err")
            self.proc = None
            self.clients = 0
        self.update_view()
        self.root.after(500, self._tick)

    def on_close(self):
        if self.proc and self.proc.poll() is None:
            if not messagebox.askyesno("PenPad", "服务还在跑，退出要一起停掉吗？"):
                return
        self.stop()
        self.root.destroy()


# ============================================================
def main():
    if "--server" in sys.argv:
        return _run_server_mode()

    import ctypes
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass

    root = tk.Tk()
    try:
        s = max(1.0, root.winfo_fpixels("1i") / 96.0)
    except Exception:
        s = 1.0
    # 别让窗口比屏幕还高（150% 缩放下 704 设计高度会顶到任务栏）
    try:
        sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
        s = min(s, (sh - 90) / float(DESIGN_H), (sw - 60) / float(DESIGN_W))
    except Exception:
        pass
    s = max(1.0, s)

    app = PenPadApp(root, s)
    root.protocol("WM_DELETE_WINDOW", app.on_close)
    try:
        root.update_idletasks()
        w, h = root.winfo_width(), root.winfo_height()
        root.geometry("+%d+%d" % (max(0, (root.winfo_screenwidth() - w) // 2),
                                  max(0, (root.winfo_screenheight() - h) // 2 - 40)))
    except Exception:
        pass
    root.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main() or 0)

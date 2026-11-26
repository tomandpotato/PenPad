"""Wintab 小画板 —— 验证「专用通道」用的是真 Wintab

它做的事和一个画图软件一样：
    WTInfo / WTOpen / WTPacketsGet
加载的是 `wintab/` 里那块虚拟数位板（pain-studio-mask 的 wintab32.dll）。

用法：
    1. 先跑 server.py（或者直接跑本文件，它会自己起一条模拟笔迹）
    2. python wintab_probe.py
    3. 在平板上画，看窗口里线有没有粗细变化

窗口里显示的是 Wintab 原始包：serial / pressure / buttons。
pressure 是 0..32767 的整数——CSP 拿到的就是它。
"""

import ctypes
import ctypes.wintypes as wt
import json
import os
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
WINTAB_DIR = os.path.join(HERE, "wintab")
DLL_PATH = os.path.join(WINTAB_DIR, "wintab32.dll")

# ---------------------------------------------------------------- Wintab 常量
WTI_INTERFACE = 1
IFC_WINTABID = 1
IFC_SPECVERSION = 2

WTI_DEFCONTEXT = 3
WTI_DEVICES = 100
DVC_NAME = 1
DVC_NPRESSURE = 14  # 0..32767

PK_CONTEXT = 0x0001
PK_STATUS = 0x0002
PK_TIME = 0x0004
PK_CHANGED = 0x0008
PK_SERIAL_NUMBER = 0x0010
PK_CURSOR = 0x0020
PK_BUTTONS = 0x0040
PK_X = 0x0080
PK_Y = 0x0100
PK_NORMAL_PRESSURE = 0x0400

PKT_MASK = (PK_CONTEXT | PK_STATUS | PK_TIME | PK_CHANGED | PK_SERIAL_NUMBER
            | PK_CURSOR | PK_BUTTONS | PK_X | PK_Y | PK_NORMAL_PRESSURE)

CXO_MESSAGES = 0x0004


class LOGCONTEXT(ctypes.Structure):
    _fields_ = [
        ("lcName", ctypes.c_char * 40),
        ("lcOptions", wt.UINT),
        ("lcStatus", wt.UINT),
        ("lcLocks", wt.UINT),
        ("lcMsgBase", wt.UINT),
        ("lcDevice", wt.UINT),
        ("lcPktRate", wt.UINT),
        ("lcPktData", wt.DWORD),
        ("lcPktMode", wt.DWORD),
        ("lcMoveMask", wt.DWORD),
        ("lcBtnDnMask", wt.DWORD),
        ("lcBtnUpMask", wt.DWORD),
        ("lcInOrgX", wt.LONG), ("lcInOrgY", wt.LONG), ("lcInOrgZ", wt.LONG),
        ("lcInExtX", wt.LONG), ("lcInExtY", wt.LONG), ("lcInExtZ", wt.LONG),
        ("lcOutOrgX", wt.LONG), ("lcOutOrgY", wt.LONG), ("lcOutOrgZ", wt.LONG),
        ("lcOutExtX", wt.LONG), ("lcOutExtY", wt.LONG), ("lcOutExtZ", wt.LONG),
        ("lcSensX", wt.DWORD), ("lcSensY", wt.DWORD), ("lcSensZ", wt.DWORD),
        ("lcSysMode", wt.BOOL),
        ("lcSysOrgX", ctypes.c_int), ("lcSysOrgY", ctypes.c_int),
        ("lcSysExtX", ctypes.c_int), ("lcSysExtY", ctypes.c_int),
        ("lcSysSensX", wt.DWORD), ("lcSysSensY", wt.DWORD),
    ]


# 只要这四项（注意：不要带 PK_CONTEXT —— PSM 把 context 写成 8 字节，
# 那是它自己的事，带上会让后面的字段错位）
PACKET_MASK = PK_BUTTONS | PK_X | PK_Y | PK_NORMAL_PRESSURE


class PACKET(ctypes.Structure):
    _fields_ = [
        ("pkButtons", wt.UINT),
        ("pkX", wt.LONG),
        ("pkY", wt.LONG),
        ("pkNormalPressure", ctypes.c_int),
    ]


def load_wintab():
    if not os.path.exists(DLL_PATH):
        raise SystemExit("找不到 %s —— 先跑 prepare_wintab.py" % DLL_PATH)
    os.chdir(WINTAB_DIR)  # psm.json 按「当前目录」找，先切过去
    dll = ctypes.WinDLL(DLL_PATH)
    dll.WTInfoA.restype = wt.UINT
    dll.WTInfoA.argtypes = [wt.UINT, wt.UINT, ctypes.c_void_p]
    dll.WTOpenA.restype = ctypes.c_void_p
    dll.WTOpenA.argtypes = [wt.HWND, ctypes.POINTER(LOGCONTEXT), wt.BOOL]
    dll.WTClose.restype = wt.BOOL
    dll.WTClose.argtypes = [ctypes.c_void_p]
    dll.WTPacketsGet.restype = ctypes.c_int
    dll.WTPacketsGet.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p]
    return dll


def info_string(dll, cat, idx, size=256):
    buf = ctypes.create_string_buffer(size)
    n = dll.WTInfoA(cat, idx, ctypes.cast(buf, ctypes.c_void_p))
    raw = buf.raw[:max(0, n - 1)]
    # PSM 的 A 接口里塞的是 UTF-16，认一下
    if len(raw) > 2 and raw[1::2].count(0) > len(raw) // 4:
        return n, raw.decode("utf-16-le", "replace").rstrip("\x00")
    return n, raw.decode("ascii", "replace").rstrip("\x00")


class AXIS(ctypes.Structure):
    _fields_ = [
        ("axMin", wt.LONG),
        ("axMax", wt.LONG),
        ("axUnits", wt.UINT),
        ("axResolution", wt.DWORD),
    ]


def info_uint(dll, cat, idx):
    v = wt.UINT(0)
    n = dll.WTInfoA(cat, idx, ctypes.byref(v))
    return n, v.value


def main():
    dll = load_wintab()

    n, wintab_id = info_string(dll, WTI_INTERFACE, IFC_WINTABID, 40)
    _, spec = info_uint(dll, WTI_INTERFACE, IFC_SPECVERSION)
    npr_axis = AXIS()
    dll.WTInfoA(WTI_DEVICES, DVC_NPRESSURE, ctypes.byref(npr_axis))
    print("Wintab ID     : %r (spec 0x%04X)" % (wintab_id, spec))
    print("压力轴        : %d .. %d" % (npr_axis.axMin, npr_axis.axMax))
    print("DLL           :", DLL_PATH)

    import tkinter as tk

    root = tk.Tk()
    root.title("Wintab 测试画板 —— 有粗细就是通了")
    root.geometry("1000x640")
    root.configure(bg="#101014")

    cv = tk.Canvas(root, bg="#101014", highlightthickness=0)
    cv.pack(fill="both", expand=True)

    hud = tk.Label(root, text="等笔…", fg="#8cf", bg="#101014",
                   font=("Consolas", 11), anchor="w")
    hud.pack(fill="x")

    # 默认上下文：直接从 DLL 拿，和画图软件拿到的一样
    ctx = LOGCONTEXT()
    ctypes.memset(ctypes.byref(ctx), 0, ctypes.sizeof(ctx))
    size = dll.WTInfoA(WTI_DEFCONTEXT, 0, ctypes.byref(ctx))
    if not size:
        raise SystemExit("WTInfo(WTI_DEFCONTEXT) 失败")
    print("默认上下文 %d 字节，设备名 %r" % (size, ctx.lcName))
    print("  in  %d,%d  %dx%d" % (ctx.lcInOrgX, ctx.lcInOrgY,
                                  ctx.lcInExtX, ctx.lcInExtY))
    print("  out %d,%d  %dx%d" % (ctx.lcOutOrgX, ctx.lcOutOrgY,
                                  ctx.lcOutExtX, ctx.lcOutExtY))
    print("  sys %d,%d  %dx%d" % (ctx.lcSysOrgX, ctx.lcSysOrgY,
                                  ctx.lcSysExtX, ctx.lcSysExtY))

    ctx.lcPktData = PACKET_MASK
    ctx.lcPktMode = 0            # 绝对坐标
    ctx.lcMoveMask = PACKET_MASK
    ctx.lcBtnDnMask = 0xFFFFFFFF
    ctx.lcBtnUpMask = 0xFFFFFFFF
    ctx.lcOptions &= ~CXO_MESSAGES   # 我们自己轮询，不要消息

    hwnd = int(root.wm_frame(), 16)
    hctx = dll.WTOpenA(wt.HWND(hwnd), ctypes.byref(ctx), True)
    if not hctx:
        raise SystemExit("WTOpen 失败：这块 Wintab 不给开上下文")
    print("上下文已打开 hctx=%#x (hwnd=%#x)" % (hctx, hwnd))

    # 设备 → 屏幕像素：输出坐标系 0..lcOutExt，屏幕是 lcSysExt
    out_w = ctx.lcOutExtX or 1
    out_h = ctx.lcOutExtY or 1
    sys_w = ctx.lcSysExtX or 1920
    sys_h = ctx.lcSysExtY or 1080
    sx = sys_w / out_w
    sy = sys_h / out_h
    print("坐标换算：输出 %dx%d → 屏幕 %dx%d" % (out_w, out_h, sys_w, sys_h))

    state = {
        "last": None,
        "count": 0,
        "last_show": 0.0,
        "maxp": 0,
        "notified": False,
    }
    buf = (PACKET * 128)()
    root.bind("<Escape>", lambda e: root.destroy())

    def sample():
        got = dll.WTPacketsGet(hctx, 128, ctypes.byref(buf))
        for i in range(max(0, got)):
            p = buf[i]
            state["count"] += 1
            state["maxp"] = max(state["maxp"], p.pkNormalPressure)

            # 坐标也在窗口里，窗口之外的不画
            x = p.pkX * sx - cv.winfo_rootx() + root.winfo_rootx()
            y = p.pkY * sy - cv.winfo_rooty() + root.winfo_rooty()
            # 简化：直接当屏幕坐标用，再减画布位置
            x = p.pkX * sx - cv.winfo_rootx()
            y = p.pkY * sy - cv.winfo_rooty()

            down = p.pkButtons & 0x1
            last = state["last"]
            if down and last is not None and last[2]:
                w = 1 + (p.pkNormalPressure / 32767.0) * 24.0
                cv.create_line(last[0], last[1], x, y,
                               fill="#e8e8f0", width=w, capstyle="round")
            state["last"] = (x, y, down) if down else None

            if time.time() - state["last_show"] > 0.1:
                state["last_show"] = time.time()
                hud.config(
                    text="包 %d   x=%d y=%d   pressure=%d (%.2f)  按钮=0x%X"
                    % (state["count"], p.pkX, p.pkY, p.pkNormalPressure,
                       p.pkNormalPressure / 32767.0, p.pkButtons))
            if not state["notified"]:
                state["notified"] = True
                print("收到第一条 Wintab 包：", {
                    "x": p.pkX, "y": p.pkY,
                    "pressure": p.pkNormalPressure, "buttons": p.pkButtons,
                }, flush=True)

        root.after(4, sample)

    # 后台打印一下每秒包数，方便看链路
    def stat():
        print("[wintab] 累计 %d 包，最高压力 %d"
              % (state["count"], state["maxp"]), flush=True)
        root.after(3000, stat)

    root.after(4, sample)
    root.after(3000, stat)
    try:
        root.mainloop()
    finally:
        try:
            dll.WTClose(hctx)
        except Exception:
            pass
        print("关闭。累计 %d 包，最高压力 %d" % (state["count"], state["maxp"]))


if __name__ == "__main__":
    main()

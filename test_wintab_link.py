"""端到端自检：笔事件 → PSM 协议 → 虚拟 wintab32.dll → Wintab 包

不开画图软件，自己开一个隐藏窗口、开 Wintab 上下文，
再用 psm_bridge 假装平板发几条不同压力的笔迹，
最后断言收到的 Wintab 包里压力是变的。

    python test_wintab_link.py
"""

import ctypes
import ctypes.wintypes as wt
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import wintab_probe as W   # 复用结构体和加载逻辑
import psm_bridge

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

user32.DefWindowProcW.restype = ctypes.c_ssize_t
user32.DefWindowProcW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
user32.RegisterClassW.restype = wt.ATOM
user32.RegisterClassW.argtypes = [ctypes.c_void_p]
user32.CreateWindowExW.restype = wt.HWND
user32.CreateWindowExW.argtypes = [
    wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD,
    ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    wt.HWND, wt.HMENU, wt.HINSTANCE, ctypes.c_void_p,
]

WNDPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, wt.HWND, wt.UINT,
                             wt.WPARAM, wt.LPARAM)


class WNDCLASSW(ctypes.Structure):
    _fields_ = [
        ("style", wt.UINT),
        ("lpfnWndProc", WNDPROC),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", wt.HINSTANCE),
        ("hIcon", wt.HICON),
        ("hCursor", wt.HANDLE),
        ("hbrBackground", wt.HBRUSH),
        ("lpszMenuName", wt.LPCWSTR),
        ("lpszClassName", wt.LPCWSTR),
    ]


def make_window():
    hinst = kernel32.GetModuleHandleW(None)
    wc = WNDCLASSW()
    wc.style = 0

    def _proc(hwnd, msg, wp, lp):
        return user32.DefWindowProcW(hwnd, msg, wp, lp)

    wc.lpfnWndProc = WNDPROC(_proc)
    wc.hInstance = hinst
    wc.hbrBackground = None
    wc.lpszClassName = "PenPadWintabProbe"
    atom = user32.RegisterClassW(ctypes.byref(wc))
    if not atom and ctypes.get_last_error() != 1410:  # 1410=类已存在
        raise OSError("RegisterClass 失败 (%d)" % ctypes.get_last_error())
    hwnd = user32.CreateWindowExW(0, "PenPadWintabProbe", "probe", 0,
                                  0, 0, 8, 8, None, None, hinst, None)
    if not hwnd:
        raise OSError("CreateWindowEx 失败")
    return hwnd


def main():
    dll = W.load_wintab()
    n, wid = W.info_string(dll, W.WTI_INTERFACE, W.IFC_WINTABID, 40)
    print("[1] DLL 已加载，Wintab ID = %r" % wid)

    hwnd = make_window()
    ctx = W.LOGCONTEXT()
    ctypes.memset(ctypes.byref(ctx), 0, ctypes.sizeof(ctx))
    dll.WTInfoA(W.WTI_DEFCONTEXT, 0, ctypes.byref(ctx))
    ctx.lcPktData = W.PACKET_MASK
    ctx.lcPktMode = 0
    ctx.lcMoveMask = W.PACKET_MASK
    ctx.lcBtnDnMask = 0xFFFFFFFF
    ctx.lcBtnUpMask = 0xFFFFFFFF
    ctx.lcOptions &= ~W.CXO_MESSAGES

    hctx = dll.WTOpenA(wt.HWND(hwnd), ctypes.byref(ctx), True)
    if not hctx:
        raise SystemExit("[2] WTOpen 失败")
    print("[2] Wintab 上下文已开 hctx=%#x" % hctx)
    print("    in=%dx%d out=%dx%d sys=%dx%d"
          % (ctx.lcInExtX, ctx.lcInExtY, ctx.lcOutExtX, ctx.lcOutExtY,
             ctx.lcSysExtX, ctx.lcSysExtY))

    bridge = psm_bridge.PsmBridge(name="PenPad self-test")
    bridge.start()
    for _ in range(40):
        if bridge.connected:
            break
        time.sleep(0.05)
    if not bridge.connected:
        raise SystemExit("[3] 连不上 127.0.0.1:40302")

    print("[3] 桥已连上，开始发 60 条压力递增的笔迹")

    buf = (W.PACKET * 256)()
    pressures = []
    points = []
    t0 = time.time()
    bridge.send("down", 0.05, 0.05, pressure=0.02, buttons=1)
    for i in range(60):
        nx = 0.05 + 0.9 * i / 59.0
        ny = 0.5 + 0.25 * ((i % 10) / 9.0 - 0.5)
        bridge.send("move", nx, ny, pressure=i / 59.0, buttons=1)
        time.sleep(0.008)
        got = dll.WTPacketsGet(hctx, 256, ctypes.byref(buf))
        for k in range(max(0, got)):
            pressures.append(buf[k].pkNormalPressure)
            points.append((buf[k].pkX, buf[k].pkY))
    bridge.send("up", 0.95, 0.5, pressure=0.0, buttons=0)
    bridge.stop()

    # 收尾：再抽两秒
    deadline = time.time() + 1.5
    while time.time() < deadline:
        got = dll.WTPacketsGet(hctx, 256, ctypes.byref(buf))
        for k in range(max(0, got)):
            pressures.append(buf[k].pkNormalPressure)
            points.append((buf[k].pkX, buf[k].pkY))
        time.sleep(0.01)

    print("[4] 收到 %d 个 Wintab 包，用时 %.2fs" % (len(pressures), time.time() - t0))
    if not pressures:
        raise SystemExit("FAIL：一个包都没收到")

    lo, hi = min(pressures), max(pressures)
    print("[5] 压力范围 %d .. %d（满量程 32767）" % (lo, hi))
    print("    x 范围 %d .. %d" % (min(p[0] for p in points),
                                   max(p[0] for p in points)))

    ok = True
    if len(pressures) < 20:
        print("!! 包太少，链路可能被丢包")
        ok = False
    if hi - lo < 20000:
        print("!! 压力没有变化，链路没把压力带过来")
        ok = False

    dll.WTClose(hctx)
    print("RESULT:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

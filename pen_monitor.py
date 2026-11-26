"""直接读 WM_POINTER 的笔压力，绕过 Chrome 的 pointerType 判断。

Chrome 把注入的合成笔识别成 touch（pointerType: touch），touch 的
pressure 是恒定的。这个脚本用原生窗口过程直接拿 POINTER_PEN_INFO，
看 pressure 到底是不是在变。
"""
import ctypes
from ctypes import wintypes

user32 = ctypes.windll.user32
gdi32 = ctypes.windll.gdi32

WM_POINTERUPDATE = 0x0245
WM_POINTERDOWN = 0x0246
WM_POINTERUP = 0x0247
WM_POINTERENTER = 0x0249
WM_POINTERLEAVE = 0x024A
WM_DESTROY = 0x0002

PT_PEN = 3


class POINT(ctypes.Structure):
    _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]


class POINTER_INFO(ctypes.Structure):
    _fields_ = [
        ("pointerType", wintypes.UINT),
        ("pointerId", wintypes.UINT),
        ("frameId", wintypes.UINT),
        ("pointerFlags", wintypes.UINT),
        ("sourceDevice", wintypes.HANDLE),
        ("hwndTarget", wintypes.HWND),
        ("ptPixelLocation", POINT),
        ("ptHimetricLocation", POINT),
        ("ptPixelLocationRaw", POINT),
        ("ptHimetricLocationRaw", POINT),
        ("dwTime", wintypes.DWORD),
        ("historyCount", wintypes.UINT),
        ("InputState", wintypes.INT),
        ("KeyStates", wintypes.DWORD),
        ("PerformanceCount", ctypes.c_uint64),
        ("ButtonChangeType", wintypes.INT),
    ]


class POINTER_PEN_INFO(ctypes.Structure):
    _fields_ = [
        ("pointerInfo", POINTER_INFO),
        ("penFlags", wintypes.UINT),
        ("penMask", wintypes.UINT),
        ("pressure", wintypes.UINT),
        ("rotation", wintypes.UINT),
        ("tiltX", wintypes.INT),
        ("tiltY", wintypes.INT),
    ]


WNDPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT,
                             wintypes.WPARAM, wintypes.LPARAM)

user32.GetPointerPenInfo.argtypes = [wintypes.UINT, ctypes.POINTER(POINTER_PEN_INFO)]
user32.GetPointerPenInfo.restype = wintypes.BOOL
user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT,
                                  wintypes.WPARAM, wintypes.LPARAM]
user32.DefWindowProcW.restype = ctypes.c_ssize_t


def wndproc(hwnd, msg, wparam, lparam):
    if msg in (WM_POINTERUPDATE, WM_POINTERDOWN, WM_POINTERUP,
               WM_POINTERENTER, WM_POINTERLEAVE):
        pid = wintypes.UINT(wparam & 0xFFFF)
        info = POINTER_PEN_INFO()
        if user32.GetPointerPenInfo(pid, ctypes.byref(info)):
            name = {
                WM_POINTERUPDATE: "update",
                WM_POINTERDOWN: "down",
                WM_POINTERUP: "up",
                WM_POINTERENTER: "enter",
                WM_POINTERLEAVE: "leave",
            }.get(msg, str(msg))
            print("[ptr] %-7s type=%d pressure=%4d tilt=(%d,%d) at (%d,%d)"
                  % (name, info.pointerInfo.pointerType, info.pressure,
                     info.tiltX, info.tiltY,
                     info.pointerInfo.ptPixelLocation.x,
                     info.pointerInfo.ptPixelLocation.y), flush=True)
    if msg == WM_DESTROY:
        user32.PostQuitMessage(0)
        return 0
    return user32.DefWindowProcW(hwnd, msg, wparam, lparam)


def main():
    hinst = ctypes.windll.kernel32.GetModuleHandleW(None)

    class WNDCLASSW(ctypes.Structure):
        _fields_ = [
            ("style", wintypes.UINT),
            ("lpfnWndProc", WNDPROC),
            ("cbClsExtra", ctypes.c_int),
            ("cbWndExtra", ctypes.c_int),
            ("hInstance", wintypes.HINSTANCE),
            ("hIcon", wintypes.HICON),
            ("hCursor", wintypes.HANDLE),
            ("hbrBackground", wintypes.HBRUSH),
            ("lpszMenuName", wintypes.LPCWSTR),
            ("lpszClassName", wintypes.LPCWSTR),
        ]

    proc = WNDPROC(wndproc)
    wc = WNDCLASSW()
    wc.style = 0
    wc.lpfnWndProc = proc
    wc.hInstance = hinst
    wc.lpszClassName = "PenPressureMonitor"
    wc.hbrBackground = None
    wc.hCursor = user32.LoadCursorW(None, 32512)
    user32.RegisterClassW(ctypes.byref(wc))

    hwnd = user32.CreateWindowExW(
        0, wc.lpszClassName, "Pen Pressure Monitor (WM_POINTER)",
        0x00CF0000,   # WS_OVERLAPPEDWINDOW
        100, 100, 700, 400, None, None, hinst, None)
    user32.ShowWindow(hwnd, 3)   # SW_MAXIMIZE：铺满屏幕，笔点落在哪都能收到
    user32.UpdateWindow(hwnd)
    user32.SetForegroundWindow(hwnd)
    print("[monitor] window open, draw on it with the tablet pen", flush=True)

    msg = wintypes.MSG()
    while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
        user32.TranslateMessage(ctypes.byref(msg))
        user32.DispatchMessageW(ctypes.byref(msg))


if __name__ == "__main__":
    main()

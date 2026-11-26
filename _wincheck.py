# -*- coding: utf-8 -*-
import ctypes, ctypes.wintypes as w, sys
u = ctypes.windll.user32
k = ctypes.windll.kernel32

EnumProc = ctypes.WINFUNCTYPE(ctypes.c_bool, w.HWND, w.LPARAM)
rows = []

def cb(hwnd, lp):
    if not u.IsWindowVisible(hwnd):
        return True
    n = u.GetWindowTextLengthW(hwnd)
    if n == 0:
        return True
    buf = ctypes.create_unicode_buffer(n + 1)
    u.GetWindowTextW(hwnd, buf, n + 1)
    pid = w.DWORD(0)
    u.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    hung = bool(u.IsHungAppWindow(hwnd))
    rows.append((hwnd, buf.value[:80], pid.value, hung))
    return True

u.EnumWindows(EnumProc(cb), 0)

# 读进程名
def pname(pid):
    h = k.OpenProcess(0x1000, False, pid)
    if not h:
        return "?"
    try:
        buf = ctypes.create_unicode_buffer(1024)
        size = w.DWORD(1024)
        if k.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
            return buf.value
        return "?"
    finally:
        k.CloseHandle(h)

print("PID    HUNG  PROCESS / TITLE")
for hwnd, title, pid, hung in rows:
    p = pname(pid)
    print("%-6d %-5s %s | %s" % (pid, "YES" if hung else "-", p, title))

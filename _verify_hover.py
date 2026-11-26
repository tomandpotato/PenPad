# -*- coding: utf-8 -*-
"""验证：启动 exe，把鼠标在窗口内扫一遍（必经所有按钮），全程盯 IsHungAppWindow。

这就是老大遇到的那个场景——鼠标移到按钮上触发了悬停重绘。
"""
import subprocess, time, ctypes, ctypes.wintypes as w, sys, os
u = ctypes.windll.user32
k = ctypes.windll.kernel32
exe = sys.argv[1]
if exe.lower().endswith(".pyw"):
    p = subprocess.Popen([sys.executable, exe])
else:
    p = subprocess.Popen([exe])

EnumProc = ctypes.WINFUNCTYPE(ctypes.c_bool, w.HWND, w.LPARAM)
def find_hwnd(pid):
    out = []
    def cb(h, lp):
        d = w.DWORD(0); u.GetWindowThreadProcessId(h, ctypes.byref(d))
        if d.value == pid and u.IsWindowVisible(h) and u.GetWindowTextLengthW(h) > 0:
            out.append(h)
        return True
    u.EnumWindows(EnumProc(cb), 0)
    return out[0] if out else None

hwnd = None
t0 = time.time()
while time.time() - t0 < 10 and not hwnd:
    if p.poll() is not None:
        print("进程退出 rc=%s" % p.returncode); sys.exit(1)
    hwnd = find_hwnd(p.pid)
    time.sleep(0.2)
if not hwnd:
    print("没等到窗口"); p.terminate(); sys.exit(1)
print("%.1fs 窗口出现" % (time.time()-t0))

# 原鼠标位置，测完还原
pt = w.POINT(); u.GetCursorPos(ctypes.byref(pt))
orig = (pt.x, pt.y)

r = w.RECT()
u.GetWindowRect(hwnd, ctypes.byref(r))
print("窗口 %d,%d %dx%d" % (r.left, r.top, r.right-r.left, r.bottom-r.top))

samples = 0
hungs = 0
x0, y0 = r.left + 10, r.top + 10
x1, y1 = r.right - 10, r.bottom - 10
step = 45
y = y0
try:
    while y < y1:
        x = x0
        while x < x1:
            u.SetCursorPos(x, y)
            time.sleep(0.06)
            if u.IsHungAppWindow(hwnd):
                hungs += 1
                print("  !! hung at (%d,%d)" % (x, y))
                if hungs >= 3:
                    raise SystemExit
            samples += 1
            x += step
        y += step
finally:
    u.SetCursorPos(orig[0], orig[1])

print("鼠标扫描 %d 个点，hung 次数 = %d" % (samples, hungs))
print("VERDICT:", "PASS" if hungs == 0 else "FAIL")
p.terminate(); time.sleep(0.8)
print("残留 rc", p.poll())

#!/usr/bin/env python3
"""同一个探针，换解释器 / 换启动方式，看谁能拿到桌面权限。

同时测：
  1. ChangeDisplaySettingsEx(CDS_TEST) 能不能碰显示设置（5 = 没桌面写权限）
  2. CreateSyntheticPointerDevice 能不能建合成笔（5 = 同上）
  3. 进程在哪个窗口站 / 桌面上（不是 WinSta0\\Default 就会全部被拒）

pythonw 没有 stdout，所以结果同时写进 probe_ctx_result.txt。
"""
import ctypes
import os
import sys
import time
from ctypes import wintypes

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "probe_ctx_result.txt")

user32 = ctypes.WinDLL("user32", use_last_error=True)
advapi = ctypes.WinDLL("advapi32", use_last_error=True)

user32.CreateSyntheticPointerDevice.argtypes = [ctypes.c_int, ctypes.c_uint32,
                                                ctypes.c_int]
user32.CreateSyntheticPointerDevice.restype = ctypes.c_void_p
user32.DestroySyntheticPointerDevice.argtypes = [ctypes.c_void_p]

user32.GetProcessWindowStation.restype = wintypes.HANDLE
user32.GetThreadDesktop.argtypes = [wintypes.DWORD]
user32.GetThreadDesktop.restype = wintypes.HANDLE
user32.GetUserObjectInformationW.argtypes = [wintypes.HANDLE, ctypes.c_int,
                                             ctypes.c_void_p,
                                             wintypes.DWORD,
                                             ctypes.POINTER(wintypes.DWORD)]

UOI_NAME = 2


def obj_name(h):
    buf = ctypes.create_unicode_buffer(256)
    need = wintypes.DWORD()
    ok = user32.GetUserObjectInformationW(h, UOI_NAME, buf, 512,
                                          ctypes.byref(need))
    return buf.value if ok else ("?%d" % ctypes.get_last_error())


def integrity():
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    h = wintypes.HANDLE()
    advapi.OpenProcessToken(kernel.GetCurrentProcess(), 0x0008,
                            ctypes.byref(h))
    advapi.ConvertSidToStringSidW.argtypes = [ctypes.c_void_p,
                                              ctypes.POINTER(wintypes.LPWSTR)]
    buf = ctypes.create_string_buffer(128)
    n = wintypes.DWORD()
    if not advapi.GetTokenInformation(h, 25, buf, 128, ctypes.byref(n)):
        return "?"
    sid = ctypes.c_void_p.from_buffer(buf).value
    s = wintypes.LPWSTR()
    if not advapi.ConvertSidToStringSidW(sid, ctypes.byref(s)):
        return "?"
    return s.value


def main():
    winsta = obj_name(user32.GetProcessWindowStation())
    desk = obj_name(user32.GetThreadDesktop(
        ctypes.WinDLL("kernel32").GetCurrentThreadId()))

    h = user32.CreateSyntheticPointerDevice(2, 1, 1)      # PT_PEN,1,DEFAULT
    pen_err = ctypes.get_last_error()
    if h:
        user32.DestroySyntheticPointerDevice(h)

    CDS_TEST = 0x00000002
    r = user32.ChangeDisplaySettingsExW(None, None, None, CDS_TEST, None)
    cds_err = ctypes.get_last_error()

    line = ("%s | exe=%s | pen=%s(%d) cds=%d(%d) | winsta=%s desktop=%s | il=%s"
            % (time.strftime("%H:%M:%S"), os.path.basename(sys.executable),
               "OK" if h else "FAIL", pen_err, r, cds_err, winsta, desk,
               integrity()))
    print(line, flush=True)
    try:
        with open(OUT, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass


main()

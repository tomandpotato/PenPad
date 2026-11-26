# -*- coding: utf-8 -*-
import ctypes, time
k = ctypes.windll.kernel32
k.TerminateProcess.argtypes = [ctypes.c_void_p, ctypes.c_uint]
for pid in (13468, 2808):
    h = k.OpenProcess(0x0001, False, pid)
    if not h:
        print(pid, "打不开"); continue
    print(pid, "kill ->", bool(k.TerminateProcess(h, 1)))
    k.CloseHandle(h)
time.sleep(1.5)

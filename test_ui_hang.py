# -*- coding: utf-8 -*-
"""主线程阻塞探针：量界面线程最长多久没处理消息。

Windows 判定「未响应」的阈值是 5 秒。这个脚本用 20ms 心跳量最大间隔，
超过 400ms 就说明主线程被外部调用堵住了。
"""
import os, sys, time, importlib.util

HERE = os.path.dirname(os.path.abspath(__file__))
os.chdir(HERE)
sys.path.insert(0, HERE)

spec = importlib.util.spec_from_file_location(
    "penpad_gui", os.path.join(HERE, "PenPad.pyw"))
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

import tkinter as tk

root = tk.Tk()
gaps = []
last = [time.time()]


def beat():
    now = time.time()
    gaps.append(now - last[0])
    last[0] = now
    root.after(20, beat)


t0 = time.time()
app = mod.PenPadApp(root, 1.0)
build_ms = (time.time() - t0) * 1000
root.after(20, beat)

# 「开始串流」3 秒后会干这件：原来在界面线程跑 PowerShell
root.after(3000, app._check_route)
# 「停止服务」：原来在界面线程 wait(4) + adb(12)
root.after(6000, app.stop)

root.after(9000, root.destroy)
root.mainloop()

gaps = sorted(gaps[1:])
mx = gaps[-1] if gaps else 0.0
p95 = gaps[int(len(gaps) * 0.95)] if gaps else 0.0
print("构造 PenPadApp      : %6.0f ms" % build_ms)
print("心跳样本             : %d 次" % len(gaps))
print("最大无响应间隔       : %6.0f ms" % (mx * 1000))
print("p95 间隔             : %6.0f ms" % (p95 * 1000))
verdict = "PASS" if mx < 0.4 else "FAIL"
print("结论                 : %s" % verdict)
if mx >= 0.4:
    print("  -> 主线程被阻塞 %.2f 秒，Windows 5 秒就判「未响应」" % mx)

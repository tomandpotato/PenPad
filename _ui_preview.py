# -*- coding: utf-8 -*-
"""用假数据把界面拉到「运行中」，给截图用，不碰 8767 上的真服务。"""
import importlib.util
import os
import subprocess
import sys
import tkinter as tk

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

spec = importlib.util.spec_from_file_location(
    "penpad_ui", os.path.join(HERE, "PenPad.pyw"))
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

try:
    import ctypes
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    pass

root = tk.Tk()
app = mod.PenPadApp(root, 1.0)

# 假进程：只要活着就够了，_tick 用它判断服务在不在
app.proc = subprocess.Popen(
    [sys.executable, "-c", "import time; time.sleep(120)"])

SAMPLES = [
    "[display] 抓 \\\\.\\DISPLAY5「Generic PnP Monitor」1920x1200@100  虚拟屏",
    "[inject] 笔注入可用（PT_PEN）",
    "[enc] 用缓存的探测结果：NVIDIA 显卡硬编（NVENC）",
    "[tcp] client ('127.0.0.1', 11424)",
    "[tcp] sent SPS/PPS (44 + 8 bytes)",
    "[enc] 99.5 fps, 4856 KB/s | 笔: 收到 57 成功 53 失败 0",
    "[lat] 端到端 19.9ms 中位 / 24.9ms p95 / 48.9ms 最大（共 4314 帧回执）",
    "[enc] 101.0 fps, 4930 KB/s | 笔: 收到 61 成功 57 失败 0",
    "[lat] 端到端 18.9ms 中位 / 23.4ms p95 / 41.2ms 最大（共 4402 帧回执）",
]
for line in SAMPLES:
    app._eat(line)
    app.log_line(line, app._level_of(line))

app.clients = 1
app.update_view()
app._sync_filter_buttons()

root.after(6000, root.destroy)
root.mainloop()

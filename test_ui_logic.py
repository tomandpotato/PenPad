# -*- coding: utf-8 -*-
"""界面 v2 的纯逻辑自检：指标解析 + 日志分级。不开窗口。"""
import importlib.util
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location(
    "penpad_ui", os.path.join(HERE, "PenPad.pyw"))
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


class Fake(object):
    m_fps = 0.0
    m_bw = 0.0
    m_lat = 0.0
    m_recv = 0
    m_fail = 0
    clients = 0
    pen_broken = False
    mon_desc = ""


def feed(line):
    f = Fake()
    mod.PenPadApp._eat(f, line)
    return f


ok = True


def check(name, cond, got=""):
    global ok
    if cond:
        print("  PASS  " + name)
    else:
        ok = False
        print("  FAIL  " + name + "  " + str(got))


f = feed("[enc] 99.5 fps, 4856 KB/s | 笔: 收到 57 成功 53 失败 0")
check("fps", abs(f.m_fps - 99.5) < 1e-6, f.m_fps)
check("bandwidth", abs(f.m_bw - 4856) < 1e-6, f.m_bw)
check("pen recv", f.m_recv == 57, f.m_recv)
check("pen fail", f.m_fail == 0, f.m_fail)

f = feed("[lat] 端到端 19.9ms 中位 / 24.9ms p95 / 48.9ms 最大（共 4314 帧回执）")
check("latency", abs(f.m_lat - 19.9) < 1e-6, f.m_lat)

f = feed("[tcp] client ('127.0.0.1', 11424)")
check("client counted", f.clients == 1, f.clients)

f = feed("[inject] 笔注入不可用（画面照常）：CreateSyntheticPointerDevice 失败：5")
check("pen broken flag", f.pen_broken is True, f.pen_broken)

f = feed("[display] 抓 \\\\.\\DISPLAY5「Generic PnP Monitor」1920x1200@100  虚拟屏")
check("monitor desc", f.mon_desc == "1920x1200@100", f.mon_desc)

L = mod.PenPadApp._level_of
check("level err", L("[display] 改分辨率失败：err=5") == "err")
check("level ok", L("[adb] 端口转发就绪 tcp:8767") == "ok")
check("level dim", L("[enc] 100.0 fps, 4900 KB/s") == "dim")
check("level info", L("[auth] WiFi 连接用的配对码：MTCA-LP8J") == "info")

print()
print("RESULT:", "ALL PASS" if ok else "FAILED")
sys.exit(0 if ok else 1)

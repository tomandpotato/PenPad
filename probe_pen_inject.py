#!/usr/bin/env python3
"""用项目自己的 PenInjector 试一下：这个进程能不能注入笔。

能 → 不用管理员，服务可以用普通权限常驻（不弹 UAC、不装计划任务）。
不能（err=5）→ 必须管理员令牌。
"""
import server

try:
    inj = server.PenInjector()
    print("RESULT=OK 屏幕 %dx%d" % (inj.sw, inj.sh))
    inj.close()
except Exception as e:
    print("RESULT=FAIL %s" % e)

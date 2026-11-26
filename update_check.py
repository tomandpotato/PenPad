# -*- coding: utf-8 -*-
"""版本检查：问线上「有没有新版本」。

设计原则（比功能本身更重要）：

  1. **失败必须静默。**没网、DNS 挂了、服务器 500、JSON 写错了——
     一律当成「没有更新」，绝不弹窗、绝不卡启动。用户开个画板程序，
     不该先被一个联网检查拖 5 秒。
  2. **默认不发请求。**version.UPDATE_FEED_URL 为空就什么都不做。
     开源程序默认往外打电话是坏习惯。
  3. **只提示，不自我替换。**PyInstaller 的目录被替换到一半会留下
     半个程序，反而比旧版更糟。这里只告诉用户「有 1.4.0，去下载」。
"""
import json
import re
import threading
import urllib.request

import version

_UA = "PenPad/%s (+https://github.com/)" % version.VERSION


def parse_version(text):
    """把 "1.4.0" / "v1.4.0" / "1.4" 解析成可比较的元组。

    解析失败返回 None —— 调用方必须把 None 当「不是更新」，不要当异常。
    """
    if not text:
        return None
    m = re.match(r"^v?(\d+(?:\.\d+)*)", str(text).strip())
    if not m:
        return None
    return tuple(int(p) for p in m.group(1).split("."))


def is_newer(latest, current=None):
    """latest 比 current 新吗？current 默认取本地版本。"""
    a = parse_version(latest)
    b = parse_version(current if current is not None else version.VERSION)
    if a is None or b is None:
        return False
    n = max(len(a), len(b))
    a += (0,) * (n - len(a))
    b += (0,) * (n - len(b))
    return a > b


def feed_url():
    """配置的更新源：环境变量优先，其次 version.py。"""
    import os
    return (os.environ.get("PENPAD_UPDATE_FEED") or
            getattr(version, "UPDATE_FEED_URL", "") or "").strip()


def fetch(feed, timeout=None):
    """拉一次 feed，返回 dict 或 None（任何失败都返回 None）。"""
    if not feed:
        return None
    timeout = timeout or getattr(version, "UPDATE_TIMEOUT", 5.0)
    req = urllib.request.Request(feed, headers={"User-Agent": _UA})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            if getattr(r, "status", 200) != 200:
                return None
            raw = r.read(64 * 1024)
        data = json.loads(raw.decode("utf-8", "replace"))
    except Exception:
        return None
    if not isinstance(data, dict) or not data.get("version"):
        return None
    return data


def check(feed=None, timeout=None):
    """检查更新。

    返回 dict：
        {"current": "1.4.0", "latest": "1.5.0", "has_update": True,
         "url": "...", "notes": "...", "android": {...}}
    没有更新源 / 请求失败 → None（不是异常，调用方不用 try）
    """
    feed = feed if feed is not None else feed_url()
    data = fetch(feed, timeout)
    if data is None:
        return None
    latest = str(data.get("version") or "")
    return {
        "current": version.VERSION,
        "latest": latest,
        "has_update": is_newer(latest),
        "url": data.get("url") or "",
        "notes": data.get("notes") or "",
        "android": data.get("android") or {},
    }


def check_async(feed=None, callback=None):
    """后台线程跑 check，结果回传 callback(result)。result 可能是 None。

    callback 会在工作线程里被调用——Tk 界面要用 app._post 转回主线程。
    """
    def worker():
        result = None
        try:
            result = check(feed)
        except Exception:
            result = None
        if callback is not None:
            try:
                callback(result)
            except Exception:
                pass

    t = threading.Thread(target=worker, name="penpad-update", daemon=True)
    t.start()
    return t

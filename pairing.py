#!/usr/bin/env python3
"""一键绑定：PC 上出一个二维码，平板扫一下就连上。

为什么用 http 而不是直接 penpad:// 二维码：
    安卓相机只肯直接打开 http(s) 链接；自定义 scheme 需要先过一层页面。
    所以二维码里放 http，页面里再跳 intent:// 拉起 App。

链路：
    相机扫码 → http://<PC ip>:8769/p?t=<token> → 页面按钮
    → intent://connect?host=..&port=..&token=..#Intent;scheme=penpad
    → App 收到，存下地址直接连，跳过 UDP 发现
"""
import http.server
import os
import sys
import threading
import urllib.parse

# segno 装在 vendor/ 下（纯 Python，不用 Pillow）
_HERE = os.path.dirname(os.path.abspath(__file__))
for _p in (_HERE, os.path.join(_HERE, "third_party"),
            os.path.join(_HERE, "vendor")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

PAIR_PORT = 8769
STREAM_PORT = 8767
PKG = "com.penpad.app"


def read_token(here):
    """读 penpad_h264 生成的那份配对码；没有就返回 None。"""
    p = os.path.join(here, "token.txt")
    try:
        with open(p, "r", encoding="utf-8") as f:
            t = f.read().strip()
        return t or None
    except Exception:
        return None


def lan_ip():
    """挑一张能给平板访问的本机 IP，优先 USB 共享网络（10.x / 192.168.x）。"""
    try:
        import discovery
        ips = [ip for ip, _plen in discovery.list_ipv4_networks()
               if discovery._is_usable(ip)]
    except Exception:
        ips = []
    for pref in ("10.", "192.168."):
        for ip in ips:
            if ip.startswith(pref):
                return ip
    return ips[0] if ips else "127.0.0.1"


def app_uri(host, port, token):
    return "penpad://connect?host=%s&port=%d&token=%s" % (host, port, token)


def intent_uri(host, port, token):
    return ("intent://connect?host=%s&port=%d&token=%s"
            "#Intent;scheme=penpad;package=%s;end"
            % (host, port, token, PKG))


def page_url(host, port, token, pair_port=PAIR_PORT):
    return "http://%s:%d/p?t=%s" % (host, pair_port, token)


def qr_matrix(text, error="m"):
    """返回 [[0/1, ...], ...]，不依赖 Pillow。"""
    import segno
    qr = segno.make(text, error=error)
    return [[1 if c else 0 for c in row] for row in qr.matrix]


def save_png(text, path, scale=8):
    import segno
    segno.make(text, error="m").save(path, scale=scale, border=3)
    return path


_PAGE = """<!doctype html><meta charset=utf-8>
<meta name=viewport content="width=device-width,initial-scale=1">
<title>PenPad 配对</title>
<body style="margin:0;background:#101014;color:#e8e8ee;
 font:16px -apple-system,'Segoe UI',sans-serif;text-align:center;padding:56px 24px">
<h2 style="margin:0 0 8px">PenPad 一键绑定</h2>
<p style="color:#9a9aa8;margin:0 0 32px">电脑 {host}</p>
<a href="{intent}" style="display:inline-block;padding:18px 32px;background:#5ad18a;
 color:#07110b;border-radius:14px;text-decoration:none;font-weight:700;font-size:17px">
 打开 PenPad 并连接</a>
<p style="color:#6c6c7c;font-size:13px;margin-top:36px">
 没反应就用 Chrome 打开本页再点一次。</p>
<script>setTimeout(function(){{location.href="{intent}"}},400)</script>
"""


class PairServer:
    """只在二维码窗口开着的时候监听；关窗即停。"""

    def __init__(self, token, host=None, stream_port=STREAM_PORT,
                 pair_port=PAIR_PORT):
        self.token = token
        self.host = host or lan_ip()
        self.stream_port = stream_port
        self.pair_port = pair_port
        self.httpd = None
        self.thread = None

    def _make_handler(self):
        server = self

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                u = urllib.parse.urlparse(self.path)
                qs = urllib.parse.parse_qs(u.query)
                if u.path != "/p" or qs.get("t", [""])[0] != server.token:
                    self.send_response(403)
                    self.end_headers()
                    self.wfile.write(b"bad token")
                    return
                html = _PAGE.format(
                    host=server.host,
                    intent=intent_uri(server.host, server.stream_port,
                                      server.token))
                data = html.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        return H

    def start(self):
        self.httpd = http.server.ThreadingHTTPServer(
            ("0.0.0.0", self.pair_port), self._make_handler())
        self.httpd.daemon_threads = True
        self.thread = threading.Thread(target=self.httpd.serve_forever,
                                       daemon=True)
        self.thread.start()
        return self

    def url(self):
        return page_url(self.host, self.stream_port, self.token, self.pair_port)

    def stop(self):
        if self.httpd is not None:
            try:
                self.httpd.shutdown()
                self.httpd.server_close()
            except Exception:
                pass
            self.httpd = None
            self.thread = None

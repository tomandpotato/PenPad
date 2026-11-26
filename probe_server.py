#!/usr/bin/env python3
"""探测页静态服务 + 结果回收：GET 给页面，POST /report 落盘。"""
import http.server, os

ROOT = os.path.dirname(os.path.abspath(__file__))
REPORT = os.path.join(ROOT, "webcodecs_probe.jsonl")


class Handler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *a, **kw):
        super().__init__(*a, directory=ROOT, **kw)

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(n)
        with open(REPORT, "ab") as f:
            f.write(body + b"\n")
        self.send_response(204)
        self.end_headers()
        self.log_message("REPORT %d bytes", n)


if __name__ == "__main__":
    http.server.ThreadingHTTPServer(("127.0.0.1", 8099), Handler).serve_forever()

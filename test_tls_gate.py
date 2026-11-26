#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Server._gate_connection 的桌面测试：四条分支各走一遍。

为什么单独测这个：这段是 P3 的入口——判断错一个字节，要么 WiFi 明文
照旧能连（等于没加密），要么 USB 直连被挡在门外（用户直接没法用）。
它不碰推流、不碰注入，所以能端着假 Server 在桌面上全测完。

跑法：python test_tls_gate.py
"""
import os
import socket
import ssl
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "vendor"))

import tls_stream
import penpad_h264 as pp

PASS = 0
FAIL = 0


def check(name, ok, extra=""):
    global PASS, FAIL
    if ok:
        PASS += 1
        print("  ok   " + name + (("  " + extra) if extra else ""))
    else:
        FAIL += 1
        print("  FAIL " + name + (("  " + extra) if extra else ""))


def make_gate(plaintext_ok=True, with_ctx=True):
    """假 Server：只带闸门需要的属性。"""
    s = pp.Server.__new__(pp.Server)
    s.tls_ctx = tls_stream.server_context() if with_ctx else None
    s.tls_fp = tls_stream.describe_for_gui()
    # 实例属性上的函数不会自动绑定 self，正好当桩用。
    s._plaintext_allowed = lambda peer: plaintext_ok
    return s


class Gate:
    """起一个监听，每条连接交给 gate，回什么由用例决定。"""

    def __init__(self, server, peer="192.168.1.50"):
        self.server = server
        self.peer = peer
        self.srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.srv.bind(("127.0.0.1", 0))
        self.srv.listen(4)
        self.port = self.srv.getsockname()[1]
        self.results = []
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def _run(self):
        while True:
            try:
                conn, _ = self.srv.accept()
            except OSError:
                return
            threading.Thread(target=self._one, args=(conn,), daemon=True).start()

    def _one(self, conn):
        try:
            out = self.server._gate_connection(conn, self.peer)
            self.results.append(out)
            if out is None:
                return
            # 闸门放行后就是普通 socket：回一条，证明通道真的能用
            data = out.recv(64)
            out.sendall(b"ECHO " + data)
            time.sleep(0.1)
            out.close()
        except Exception as e:
            self.results.append(e)
        finally:
            try:
                conn.close()
            except Exception:
                pass

    def close(self):
        try:
            self.srv.close()
        except Exception:
            pass


def tls_connect(port):
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    raw = socket.create_connection(("127.0.0.1", port), timeout=5)
    return ctx.wrap_socket(raw, server_hostname="penpad.local")


def test_tls_accepted():
    print("[1] TLS 握手 → 放行")
    g = Gate(make_gate(plaintext_ok=False))
    try:
        s = tls_connect(g.port)
        s.sendall(b"hi")
        check("加密通道能收发", s.recv(32) == b"ECHO hi")
        s.close()
        time.sleep(0.1)
        check("返回的是 SSLSocket", isinstance(g.results[0], ssl.SSLSocket),
              type(g.results[0]).__name__)
    finally:
        g.close()


def test_plaintext_usb():
    print("[2] 明文 + USB 直连 → 放行（迁移期）")
    g = Gate(make_gate(plaintext_ok=True))
    try:
        p = socket.create_connection(("127.0.0.1", g.port), timeout=5)
        p.settimeout(3)
        p.sendall(b"hi")
        check("明文通道能收发", p.recv(32) == b"ECHO hi")
        p.close()
        time.sleep(0.1)
        check("返回的是普通 socket", isinstance(g.results[0], socket.socket)
              and not isinstance(g.results[0], ssl.SSLSocket))
    finally:
        g.close()


def test_plaintext_wifi_rejected():
    print("[3] 明文 + 非 USB 来源 → 拒绝")
    g = Gate(make_gate(plaintext_ok=False))
    try:
        p = socket.create_connection(("127.0.0.1", g.port), timeout=5)
        p.settimeout(3)
        data = p.recv(32)
        check("客户端收到 PENTLS", data.strip() == b"PENTLS", repr(data))
        p.close()
        time.sleep(0.1)
        check("闸门返回 None", g.results[0] is None)
    finally:
        g.close()


def test_no_cert_rejects_tls():
    print("[4] 没有证书时的 TLS 握手 → 拒绝")
    g = Gate(make_gate(plaintext_ok=True, with_ctx=False))
    try:
        try:
            s = tls_connect(g.port)
            s.settimeout(3)
            s.recv(32)
            s.close()
        except Exception:
            pass
        time.sleep(0.1)
        check("闸门返回 None", g.results and g.results[0] is None)
    finally:
        g.close()


def main():
    print("连接闸门测试（P3）")
    test_tls_accepted()
    test_plaintext_usb()
    test_plaintext_wifi_rejected()
    test_no_cert_rejects_tls()
    print()
    total = PASS + FAIL
    print("通过 %d / %d%s" % (PASS, total, "  ✅" if FAIL == 0 else "  ❌"))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())

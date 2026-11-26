#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""tls_stream 的桌面测试（不需要平板、不需要真的串流）。

覆盖四件事：
  1. 证书只生成一次，指纹稳定、格式正确
  2. TLS 能真的握手，双方看到的证书指纹一致（平板端固定指纹的前提）
  3. 连线策略：TLS → 加密；USB 直连的明文 → 放行；其他明文 → 拒绝
  4. 加密通道的吞吐开销（这条链路每秒要过 5MB，别把延迟加密出来）

跑法：python test_tls_stream.py
"""
import os
import socket
import ssl
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tls_stream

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


# ---------------------------------------------------------------- 测试 1
def test_identity():
    print("[1] 证书")
    fp1 = tls_stream.describe_for_gui()
    fp2 = tls_stream.describe_for_gui()
    check("两次取指纹一致", fp1 == fp2, fp1[:23] + "…")
    check("指纹是 32 组十六进制", len(fp1.split(":")) == 32
          and all(len(x) == 2 for x in fp1.split(":")), fp1[:23] + "…")
    cert_path, key_path, fp3 = tls_stream.ensure_identity()
    check("证书文件存在", os.path.isfile(cert_path) and os.path.isfile(key_path),
          os.path.basename(cert_path))
    check("ensure_identity 的指纹和 describe 一致", fp3 == fp1)
    with open(cert_path, "rb") as f:
        der = tls_stream._pem_to_der(f.read())
    check("PEM 能解回 DER", len(der) > 200, "%d bytes" % len(der))
    check("DER 的 SHA-256 就是那个指纹",
          tls_stream.fingerprint_of_der(der) == fp1)


# ---------------------------------------------------------------- 服务端
class MiniServer:
    """最小服务端：只做「看清第一个字节 → 加密 / 明文 / 拒绝」+ 回声。"""

    def __init__(self, ctx=None, plaintext_trusted=True):
        self.ctx = ctx
        self.plaintext_trusted = plaintext_trusted
        self.srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.srv.bind(("127.0.0.1", 0))
        self.srv.listen(8)
        self.port = self.srv.getsockname()[1]
        self.rejected = 0
        self.encrypted = 0
        self.plain = 0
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
            try:
                conn.settimeout(2.0)
                head = conn.recv(1, socket.MSG_PEEK)
            except Exception:
                head = b""
            action = tls_stream.classify_connection(head, self.plaintext_trusted)
            if action == "reject":
                self.rejected += 1
                try:
                    conn.sendall(b"PENTLS\n")
                except Exception:
                    pass
                conn.close()
                return
            conn.settimeout(10)
            if action == "tls":
                if self.ctx is None:
                    self.rejected += 1
                    conn.close()
                    return
                conn = self.ctx.wrap_socket(conn, server_side=True)
                self.encrypted += 1
            else:
                self.plain += 1
            conn.settimeout(None)
            # 读一行（模拟 PENAUTH 流程），回一条定长负载
            buf = b""
            while b"\n" not in buf:
                chunk = conn.recv(64)
                if not chunk:
                    return
                buf += chunk
            conn.sendall(b"OK\n")
            # 吞吐测试：吃满 N 字节
            need = 0
            if buf.strip().startswith(b"BULK"):
                need = int(buf.split()[1])
                got = 0
                while got < need:
                    chunk = conn.recv(65536)
                    if not chunk:
                        break
                    got += len(chunk)
                conn.sendall(b"GOT %d\n" % got)
        except Exception:
            pass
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


def tls_client(port, pin=None):
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE       # 自己校验指纹，不用 CA
    raw = socket.create_connection(("127.0.0.1", port), timeout=5)
    s = ctx.wrap_socket(raw, server_hostname="penpad.local")
    der = s.getpeercert(binary_form=True)
    fp = tls_stream.fingerprint_of_der(der)
    if pin is not None and fp != pin:
        s.close()
        raise ValueError("证书指纹不匹配")
    return s, fp


# ---------------------------------------------------------------- 测试 2/3
def test_classify():
    print("[3] 连线策略")
    cases = [
        (b"\x16", True, "tls", "TLS 握手 + USB 直连"),
        (b"\x16", False, "tls", "TLS 握手 + WiFi"),
        (b"P", True, "plain", "USB 直连的旧版明文"),
        (b"P", False, "reject", "WiFi 的明文（必须拒绝）"),
        (b"", True, "plain", "旧版平板先不发声（USB）"),
        (b"", False, "reject", "旧版平板先不发声（WiFi）"),
    ]
    for first, trusted, want, why in cases:
        got = tls_stream.classify_connection(first, trusted)
        check(why, got == want, "→ " + got)


def test_tls_roundtrip():
    print("[2] TLS 握手与指纹")
    ctx = tls_stream.server_context()
    srv = MiniServer(ctx)
    try:
        s, fp = tls_client(srv.port)
        s.sendall(b"PENP\n")
        check("服务端回了 OK", s.recv(16) == b"OK\n")
        check("客户端拿到的指纹 = 本机指纹",
              fp == tls_stream.describe_for_gui(), fp[:23] + "…")
        check("服务端走的是加密分支", srv.encrypted == 1, "encrypted=%d" % srv.encrypted)
        s.close()

        # 指纹不对时必须连不上（平板上的「确认新指纹」逻辑靠这个前提）
        try:
            s2, _ = tls_client(srv.port, pin="00:" * 31 + "00")
            s2.close()
            check("错误指纹被拒绝", False)
        except ValueError:
            check("错误指纹被拒绝", True)

        # 旧版明文：USB 直连要能照常连（迁移期不把老设备踢下车）
        p = socket.create_connection(("127.0.0.1", srv.port), timeout=5)
        p.sendall(b"PENP\n")
        check("USB 直连明文仍可用", p.recv(16) == b"OK\n")
        check("服务端走的是明文分支", srv.plain == 1, "plain=%d" % srv.plain)
        p.close()
    finally:
        srv.close()

    # WiFi 来的明文必须被拒
    srv2 = MiniServer(ctx, plaintext_trusted=False)
    try:
        p = socket.create_connection(("127.0.0.1", srv2.port), timeout=5)
        p.settimeout(3)
        data = p.recv(16)
        check("WiFi 明文被拒（收到 PENTLS）", data.strip() == b"PENTLS", repr(data))
        p.close()
        s3, _ = tls_client(srv2.port)
        s3.sendall(b"PENP\n")
        check("同一端口上 TLS 照常可用", s3.recv(16) == b"OK\n")
        s3.close()
    finally:
        srv2.close()


# ---------------------------------------------------------------- 测试 4
def test_throughput():
    print("[4] 吞吐（每秒要过 5MB，别把延迟加上去）")
    ctx = tls_stream.server_context()
    srv = MiniServer(ctx)
    try:
        n = 128 * 1024 * 1024
        payload = os.urandom(1024 * 1024)

        # 明文基线
        p = socket.create_connection(("127.0.0.1", srv.port), timeout=10)
        p.sendall(("BULK %d\n" % n).encode())
        assert p.recv(16).strip() == b"OK"
        t0 = time.time()
        sent = 0
        while sent < n:
            p.sendall(payload)
            sent += len(payload)
        got = p.recv(32)
        plain_ms = (time.time() - t0) * 1000
        plain_mb = (n / 1048576) / (plain_ms / 1000)
        p.close()

        # TLS
        s, _ = tls_client(srv.port)
        s.sendall(("BULK %d\n" % n).encode())
        assert s.recv(16).strip() == b"OK"
        t0 = time.time()
        sent = 0
        while sent < n:
            s.sendall(payload)
            sent += len(payload)
        got = s.recv(32)
        tls_ms = (time.time() - t0) * 1000
        tls_mb = (n / 1048576) / (tls_ms / 1000)
        s.close()

        print("       明文 %.0f MB/s (%.0f ms) | TLS %.0f MB/s (%.0f ms)"
              % (plain_mb, plain_ms, tls_mb, tls_ms))
        check("加密后仍远高于 40Mbps 码流（> 10 MB/s）", tls_mb > 10,
              "%.0f MB/s" % tls_mb)
        check("服务端收满 %d MB" % (n // 1048576), got.strip().startswith(b"GOT"),
              got.strip().decode("ascii", "replace"))
    finally:
        srv.close()


def main():
    print("tls_stream 测试")
    test_identity()
    test_classify()
    test_tls_roundtrip()
    test_throughput()
    print()
    total = PASS + FAIL
    print("通过 %d / %d%s" % (PASS, total, "  ✅" if FAIL == 0 else "  ❌"))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())

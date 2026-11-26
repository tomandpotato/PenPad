#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""平板端 TlsClient 的跨语言测试：Java 客户端 ↔ Python 服务端。

为什么值得写：指纹格式两边必须一字不差。Java 里 String.format("%02X")
和 Python 的 hexdigest().upper() 只要有一个小地方不同（大小写、分隔符、
有没有尾冒号），平板上就会每次连接都弹「证书变了」——而这种错误在没有
真机的情况下，光看代码是看不出来的。

依赖：桌面上有 JDK 17（android/build.ps1 用的那个）。
跑法：python test_android_tls.py
"""
import os
import socket
import ssl
import subprocess
import sys
import threading

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import tls_stream

JDK = r"D:\android-build\jdk\jdk-17.0.2"
JAVAC = os.path.join(JDK, "bin", "javac.exe")
JAVA = os.path.join(JDK, "bin", "java.exe")
OUT = os.path.join(HERE, "android", "build-tls-test")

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


def build():
    os.makedirs(OUT, exist_ok=True)
    files = [
        os.path.join(HERE, "android", "src", "com", "penpad", "app", "TlsClient.java"),
        os.path.join(HERE, "android", "test", "TlsClientTest.java"),
    ]
    r = subprocess.run([JAVAC, "-encoding", "UTF-8", "-d", OUT] + files,
                       capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    if r.returncode != 0:
        print(r.stdout)
        print(r.stderr)
        raise SystemExit("javac 失败")


class Server:
    def __init__(self, ctx):
        self.ctx = ctx
        self.srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.srv.bind(("127.0.0.1", 0))
        self.srv.listen(4)
        self.port = self.srv.getsockname()[1]
        self.error = None
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        try:
            conn, _ = self.srv.accept()
            conn.settimeout(8)
            with self.ctx.wrap_socket(conn, server_side=True) as s:
                buf = b""
                while b"\n" not in buf:
                    chunk = s.recv(64)
                    if not chunk:
                        return
                    buf += chunk
                s.sendall(b"PONG\n")
        except Exception as e:
            self.error = e
        finally:
            try:
                self.srv.close()
            except Exception:
                pass


def main():
    print("TlsClient 跨语言测试（Java ↔ Python）")
    build()
    ctx = tls_stream.server_context()
    want = tls_stream.describe_for_gui()
    srv = Server(ctx)
    r = subprocess.run(
        [JAVA, "-Dfile.encoding=UTF-8", "-cp", OUT, "com.penpad.app.TlsClientTest",
         "127.0.0.1", str(srv.port)],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=30)
    out = r.stdout.strip()
    print(out.replace("\n", " | "))
    if r.returncode != 0:
        print(r.stderr)
        print("失败：Java 客户端退出码 %d" % r.returncode)
        return 1

    vals = {}
    for line in out.splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            vals[k] = v

    check("Java 拿到证书指纹", "FP" in vals, vals.get("FP", "")[:23] + "…")
    check("指纹和 PC 端逐字节一致", vals.get("FP") == want,
          "PC " + want[:23] + "…")
    check("短格式带省略号", "…" in vals.get("SHORT", ""), vals.get("SHORT", ""))
    check("握手在 3 秒内完成", int(vals.get("MS", "9999")) < 3000,
          vals.get("MS", "?") + " ms")
    check("加密通道能收发", vals.get("LINE") == "PONG")
    if srv.error:
        check("服务端无异常", False, str(srv.error))
    else:
        check("服务端无异常", True)

    print()
    total = PASS + FAIL
    print("通过 %d / %d%s" % (PASS, total, "  ✅" if FAIL == 0 else "  ❌"))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())

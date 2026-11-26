#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""真机上的 TLS 验证：把 TlsClient 编成 dex，用 app_process 在设备上跑。

为什么需要它：桌面 JVM 能证明「Java 代码逻辑对」，但证明不了「这台 Android
的 javax.net.ssl 和 PC 端的 OpenSSL 握得起来、两边算出的指纹一致」。
真机上不给装 APK 也能验证——app_process + dex 就够了。

跑法：
    python test_device_tls.py                 # 自动挑唯一在线的设备
    python test_device_tls.py <serial>

依赖：adb、JDK 17（android/build.ps1 用的那个）、d8。
"""
import os
import socket
import ssl
import subprocess
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import tls_stream

JDK = r"D:\android-build\jdk\jdk-17.0.2"
BT = r"D:\android-build\sdk\build-tools\35.0.0"
ANDROID_JAR = r"D:\android-build\sdk\platforms\android-35\android.jar"
SRC = os.path.join(HERE, "android", "src", "com", "penpad", "app", "TlsClient.java")
TEST = os.path.join(HERE, "android", "test", "DeviceTlsTest.java")
OUT = os.path.join(HERE, "android", "build-device-test")
REMOTE_DEX = "/data/local/tmp/tls.dex"
REMOTE_RESULT = "/data/local/tmp/tls_result.txt"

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


def adb(*args, timeout=30, check_rc=False):
    r = subprocess.run(["adb"] + list(args), capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=timeout)
    if check_rc and r.returncode != 0:
        raise RuntimeError("adb %s 失败: %s" % (" ".join(args), r.stderr.strip()))
    return r.stdout.strip()


def pick_device(serial=None):
    if serial:
        return serial
    out = adb("devices")
    devs = [l.split()[0] for l in out.splitlines()[1:] if l.strip().endswith("device")]
    if not devs:
        raise SystemExit("没有在线的设备（adb devices 是空的）")
    if len(devs) > 1:
        raise SystemExit("多台设备，请传 serial：" + ", ".join(devs))
    return devs[0]


def build_dex():
    os.makedirs(OUT, exist_ok=True)
    classes = os.path.join(OUT, "classes")
    os.makedirs(classes, exist_ok=True)
    javac = os.path.join(JDK, "bin", "javac.exe")
    r = subprocess.run(
        [javac, "-source", "8", "-target", "8", "-encoding", "UTF-8",
         "-classpath", ANDROID_JAR, "-d", classes, SRC, TEST],
        capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode != 0:
        print(r.stdout, r.stderr)
        raise SystemExit("javac 失败")
    class_files = [
        os.path.join(classes, "com", "penpad", "app", f)
        for f in os.listdir(os.path.join(classes, "com", "penpad", "app"))
        if f.endswith(".class")
    ]
    env = dict(os.environ)
    env["PATH"] = os.path.join(JDK, "bin") + os.pathsep + env.get("PATH", "")
    r = subprocess.run(
        [os.path.join(BT, "d8.bat"), "--lib", ANDROID_JAR, "--min-api", "24",
         "--output", OUT] + class_files,
        capture_output=True, text=True, encoding="utf-8", errors="replace", env=env)
    if r.returncode != 0:
        print(r.stdout, r.stderr)
        raise SystemExit("d8 失败")
    return os.path.join(OUT, "classes.dex")


class Server:
    """本机 TLS 服务端：握手 → 收一行 → 回 PONG。"""

    def __init__(self):
        self.ctx = tls_stream.server_context()
        self.srv = socket.socket()
        self.srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.srv.bind(("127.0.0.1", 0))
        self.srv.listen(4)
        self.port = self.srv.getsockname()[1]
        self.got = None
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        try:
            c, _ = self.srv.accept()
            c.settimeout(15)
            with self.ctx.wrap_socket(c, server_side=True) as s:
                buf = b""
                while b"\n" not in buf:
                    d = s.recv(64)
                    if not d:
                        return
                    buf += d
                self.got = buf.strip().decode("ascii", "replace")
                s.sendall(b"PONG\n")
        except Exception:
            pass
        finally:
            try:
                self.srv.close()
            except Exception:
                pass


def main():
    serial = pick_device(sys.argv[1] if len(sys.argv) > 1 else None)
    print("TlsClient 真机验证（device " + serial + "）")
    dex = build_dex()
    adb("-s", serial, "push", dex, REMOTE_DEX, check_rc=True)

    srv = Server()
    adb("-s", serial, "reverse", "tcp:%d" % srv.port, "tcp:%d" % srv.port, check_rc=True)
    adb("-s", serial, "shell", "rm", "-f", REMOTE_RESULT)
    try:
        # app_process 有的机型不回显 stdout，所以结果落文件再读
        try:
            adb("-s", serial, "shell",
                "CLASSPATH=%s app_process /system/bin com.penpad.app.DeviceTlsTest 127.0.0.1 %d"
                % (REMOTE_DEX, srv.port), timeout=15)
        except subprocess.TimeoutExpired:
            pass
        result = ""
        for _ in range(20):
            result = adb("-s", serial, "shell", "cat", REMOTE_RESULT)
            if "DONE" in result:
                break
            time.sleep(0.3)
    finally:
        adb("-s", serial, "reverse", "--remove", "tcp:%d" % srv.port)

    vals = {}
    for line in result.splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            vals[k] = v

    want = tls_stream.describe_for_gui()
    print("       设备：" + " | ".join(result.splitlines()[:5]))
    check("设备完成握手", "DONE" in result)
    check("设备拿到证书指纹", "FP" in vals, (vals.get("FP", "")[:23] + "…") if vals.get("FP") else "")
    check("指纹与 PC 端逐字节一致", vals.get("FP") == want,
          "PC " + want[:23] + "…")
    check("TLS 版本 ≥ 1.2", vals.get("PROTO", "") in ("TLSv1.2", "TLSv1.3"),
          vals.get("PROTO", ""))
    check("加密通道收发正常", vals.get("LINE") == "PONG")
    check("握手耗时 < 3s", int(vals.get("MS", "9999")) < 3000,
          vals.get("MS", "?") + " ms")

    print()
    total = PASS + FAIL
    print("通过 %d / %d%s" % (PASS, total, "  ✅" if FAIL == 0 else "  ❌"))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())

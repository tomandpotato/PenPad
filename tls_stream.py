#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""PenPad 传输加密（P3）—— TLS + 服务端证书指纹固定。

为什么是 TLS + 自签 + 固定指纹，而不是别的：

  · 局域网里没有可信 CA。要么让用户对着浏览器的红字点「继续」（用户一定
    会点，等于没有校验），要么自签 + 让平板记住第一次见到的指纹（TOFU）。
    后者至少能保证「见过一次之后，别人换不掉中间人」。
  · 不自己拼加密：AES-GCM 的 nonce 管理、重放窗口、密钥协商，每一样写错
    都是「看起来能跑但等于明文」。OpenSSL 已经把这些坑填平了，用现成的。
  · 不碰 UDP 发现：广播里只有「我在这个 IP 这个端口」，不含画面和笔迹。

安全模型（和 SECURITY.md 对应）：

  受保护：画面（视频流）、笔事件（含压感/倾斜）、配对码在传输中的明文。
  不受保护：UDP 8768 广播内容（只有 IP/端口）、8769 配对网页（HTTP，
             里面带配对码；只在可信网络扫码，见文档）。
  信任根：平板第一次连接时记住的证书指纹。换电脑/重装 = 指纹变，平板要
          用户确认；中间人 = 指纹变，用户拒绝。
"""
import hashlib
import os
import ssl
import sys
import time

# 证书放在 %LOCALAPPDATA%\PenPad\tls 下：源码跑和安装版跑共用同一份，
# 不会因为「换了个启动方式」就让平板上的指纹失效。
def cert_dir():
    base = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA")
    if not base:
        base = os.path.expanduser("~")
    return os.path.join(base, "PenPad", "tls")


CERT_NAME = "cert.pem"
KEY_NAME = "key.pem"

# TLS 握手的第一条消息永远是 ClientHello，record 类型 0x16。
# 旧版平板（明文）什么都不先发，直接等电脑开口，所以靠这一个字节就能分开。
TLS_HANDSHAKE_BYTE = 0x16


def _load_crypto():
    """cryptography 只在「第一次生成证书」时需要。

    没装也不让整个程序挂：返回 None，调用方降级成「只接受 USB 直连的明文」，
    并在日志里说清楚——绝不静默退化成「全部不加密」。
    """
    try:
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import ec
        from cryptography.x509.oid import NameOID
    except Exception:
        return None
    return {
        "x509": x509,
        "hashes": hashes,
        "serialization": serialization,
        "ec": ec,
        "NameOID": NameOID,
    }


def available():
    return _load_crypto() is not None


def fingerprint_of_der(der):
    """证书指纹：SHA-256，写成 AA:BB:... 的常见形式，方便人眼比对。"""
    digest = hashlib.sha256(der).hexdigest().upper()
    return ":".join(digest[i:i + 2] for i in range(0, len(digest), 2))


def _generate(c, cert_path, key_path):
    x509 = c["x509"]
    NameOID = c["NameOID"]
    now = time.time()
    key = c["ec"].generate_private_key(c["ec"].SECP256R1())
    name = x509.Name([
        x509.NameAttribute(NameOID.COMMON_NAME, "PenPad"),
        x509.NameAttribute(NameOID.ORGANIZATION_NAME, "PenPad local"),
    ])
    builder = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(_ts(now - 86400, c))
        .not_valid_after(_ts(now + 86400 * 3650, c))
        .add_extension(
            x509.SubjectAlternativeName([x509.DNSName("penpad.local")]),
            critical=False,
        )
        .add_extension(
            x509.BasicConstraints(ca=False, path_length=None), critical=True
        )
    )
    cert = builder.sign(key, c["hashes"].SHA256())

    os.makedirs(os.path.dirname(cert_path), exist_ok=True)
    with open(key_path, "wb") as f:
        f.write(key.private_bytes(
            encoding=c["serialization"].Encoding.PEM,
            format=c["serialization"].PrivateFormat.PKCS8,
            encryption_algorithm=c["serialization"].NoEncryption(),
        ))
    with open(cert_path, "wb") as f:
        f.write(cert.public_bytes(c["serialization"].Encoding.PEM))
    # Windows 上 chmod 只管只读位；私钥的实际保护来自「用户目录默认 ACL」。
    # 文档里写明了这一点，别把它当保险箱。
    try:
        os.chmod(key_path, 0o600)
    except Exception:
        pass


def _ts(epoch, c):
    import datetime
    return datetime.datetime.fromtimestamp(epoch, datetime.timezone.utc)


def ensure_identity():
    """确保本机有一份证书和私钥，返回 (cert_path, key_path, 指纹)。

    已经有就复用——指纹必须稳定，否则平板每连一次都要重新确认。
    """
    cert_path = os.path.join(cert_dir(), CERT_NAME)
    key_path = os.path.join(cert_dir(), KEY_NAME)
    if os.path.isfile(cert_path) and os.path.isfile(key_path):
        try:
            with open(cert_path, "rb") as f:
                pem = f.read()
            der = _pem_to_der(pem)
            if der:
                return cert_path, key_path, fingerprint_of_der(der)
        except Exception:
            pass
        # 文件在但坏了：删掉重来，别让用户卡在一个永远起不来的握手上。
        for p in (cert_path, key_path):
            try:
                os.remove(p)
            except Exception:
                pass

    c = _load_crypto()
    if c is None:
        raise RuntimeError("没有 cryptography，无法生成证书（先 pip install cryptography）")
    _generate(c, cert_path, key_path)
    with open(cert_path, "rb") as f:
        der = _pem_to_der(f.read())
    return cert_path, key_path, fingerprint_of_der(der)


def _pem_to_der(pem):
    """PEM → DER。只有 SHA-256 指纹需要 DER，用 OpenSSL 解析最稳。"""
    try:
        pem = pem.decode("ascii") if isinstance(pem, bytes) else pem
        body = []
        started = False
        for line in pem.splitlines():
            if "BEGIN CERTIFICATE" in line:
                started = True
                continue
            if "END CERTIFICATE" in line:
                break
            if started:
                body.append(line.strip())
        import base64
        return base64.b64decode("".join(body))
    except Exception:
        return b""


def server_context():
    """构造服务端 SSLContext；证书不存在就现场生成。"""
    ident = ensure_identity()
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    try:
        ctx.options |= ssl.OP_NO_COMPRESSION   # CRIME
    except Exception:
        pass
    # 只留 AEAD + 前向保密。老的 RSA 密钥交换没有前向保密，抓到一段流量
    # 以后私钥泄露就能解历史录像——直播场景没必要留这个口子。
    try:
        ctx.set_ciphers("ECDHE+AESGCM:ECDHE+CHACHA20")
    except Exception:
        pass
    ctx.load_cert_chain(ident[0], ident[1])
    return ctx


def looks_like_tls(first_bytes):
    return bool(first_bytes) and first_bytes[0] == TLS_HANDSHAKE_BYTE


def classify_connection(first_bytes, plaintext_trusted):
    """决定这条连接怎么处理，纯逻辑（好单测，不含 socket）。

    first_bytes: MSG_PEEK 到的第一个字节（空 = 对方什么都没发，超时）
    plaintext_trusted: 对方是不是「物理 USB 直连」——只有这种连接才允许
                       明文，因为线是物理信任边界，不是网络安全边界。

    返回 "tls" / "plain" / "reject"。
    """
    if looks_like_tls(first_bytes):
        return "tls"
    if plaintext_trusted:
        return "plain"
    return "reject"


def describe_for_gui():
    """给界面/日志用的一句话；没有证书时不要抛异常。"""
    try:
        _, _, fp = ensure_identity()
        return fp
    except Exception as e:
        return "不可用（%s）" % e

#!/usr/bin/env python3
"""PenPad 局域网发现。

PC 端每秒朝两个广播地址喊一句「我在这里，IP 是 X，视频端口是 Y」，
平板端监听 8768/UDP，收到就直接连那个 IP。

为什么要这个：
    adb reverse 要求用户开开发者选项 + 装 adb 驱动，普通画师走不到第二步。
    USB 共享网络（RNDIS）不用开发者选项，但两端 IP 不固定——PC 拿到的是
    DHCP 地址，平板自己是 192.168.42.1 或 .129（各机型不一样），谁也不能
    写死。所以需要一个"PC 自报门牌号"的机制。

为什么不用官方 NsdManager：
    1. API 34 起 discoverServices 已弃用；
    2. Android 17 的 Local Network Protection 连 NsdManager 一起管；
    3. 它在 RNDIS 网络上的组播能不能过，没人验证过。
    手写 UDP 广播只有几十行，完全可控。

为什么 PC 只发不收：
    出站广播 Windows 防火墙默认放行，所以 PC 这边不需要开任何端口、
    不会弹防火墙授权框。收的一端在平板上（Android 不管 UDP 广播）。

报文格式（ASCII，一行，空格分隔，方便平板端手写解析）：
    PENPAD <proto_ver> <ip> <port>\n
例：
    PENPAD 1 192.168.42.99 8767

自测：
    python discovery.py
"""
import ctypes
import ctypes.wintypes as wt
import socket
import struct
import threading
import time

DISCOVERY_PORT = 8768
MAGIC = b"PENPAD"
PROTO_VERSION = 1

# 兜底：全局广播走默认路由。枚举网卡失败时至少还有这一条。
GLOBAL_BROADCAST = ("255.255.255.255", None)


# ============================================================
#  枚举本机 IPv4 网卡（含掩码）
#
#  必须枚举，不能写死：实测小米的 USB 共享网络是 10.37.47.0/24，
#  不是 AOSP 文档里那个 192.168.42.0/24。写死就废。
# ============================================================

class _SOCKADDR_IN(ctypes.Structure):
    _fields_ = [
        ("sin_family", ctypes.c_ushort),
        ("sin_port", ctypes.c_ushort),
        ("sin_addr", ctypes.c_uint32),
        ("sin_zero", ctypes.c_char * 8),
    ]


class _SOCKET_ADDRESS(ctypes.Structure):
    _fields_ = [
        ("lpSockaddr", ctypes.c_void_p),
        ("iSockaddrLength", ctypes.c_int),
    ]


class _UNICAST(ctypes.Structure):
    pass


_UNICAST._fields_ = [
    ("Length", wt.ULONG),
    ("Flags", wt.DWORD),
    ("Next", ctypes.POINTER(_UNICAST)),
    ("Address", _SOCKET_ADDRESS),
    ("PrefixOrigin", ctypes.c_int),
    ("SuffixOrigin", ctypes.c_int),
    ("DadState", ctypes.c_int),
    ("ValidLifetime", wt.ULONG),
    ("PreferredLifetime", wt.ULONG),
    ("LeaseLifetime", wt.ULONG),
    ("OnLinkPrefixLength", ctypes.c_ubyte),
]


class _ADAPTER(ctypes.Structure):
    pass


# 只声明我们读得到的前五个字段；后面的布局不影响这几个的偏移。
_ADAPTER._fields_ = [
    ("Length", wt.ULONG),
    ("IfIndex", wt.DWORD),
    ("Next", ctypes.POINTER(_ADAPTER)),
    ("AdapterName", ctypes.c_char_p),
    ("FirstUnicastAddress", ctypes.POINTER(_UNICAST)),
]


def list_ipv4_networks():
    """枚举本机 IPv4 网卡，返回 [(ip, prefix_len), ...]。

    用 GetAdaptersAddresses 而不是解析 ipconfig，因为后者要匹配本地化
    文字（中文系统是「子网掩码」），换个语言就坏。
    """
    size = wt.ULONG(16 * 1024)
    GAA_FLAG_SKIP_ANYCAST = 0x0002
    GAA_FLAG_SKIP_MULTICAST = 0x0004
    GAA_FLAG_SKIP_DNS_SERVER = 0x0008
    AF_INET = 2

    for _ in range(3):
        buf = ctypes.create_string_buffer(size.value)
        ret = ctypes.windll.iphlpapi.GetAdaptersAddresses(
            AF_INET,
            GAA_FLAG_SKIP_ANYCAST | GAA_FLAG_SKIP_MULTICAST | GAA_FLAG_SKIP_DNS_SERVER,
            None, buf, ctypes.byref(size))
        if ret == 0:
            break
        if ret != 111:  # ERROR_BUFFER_OVERFLOW -> size 已被更新，重来
            return []
    else:
        return []

    out = []
    node = ctypes.cast(buf, ctypes.POINTER(_ADAPTER))
    while node:
        a = node.contents
        u = a.FirstUnicastAddress
        while u:
            sa = u.contents.Address
            if sa.lpSockaddr and sa.iSockaddrLength >= 8:
                sin = ctypes.cast(sa.lpSockaddr, ctypes.POINTER(_SOCKADDR_IN)).contents
                ip = socket.inet_ntoa(struct.pack("<I", sin.sin_addr))
                plen = u.contents.OnLinkPrefixLength
                if 0 < plen <= 32:
                    out.append((ip, plen))
            u = u.contents.Next
        node = a.Next
    return out


def _is_usable(ip):
    """跳过回环和 APIPA（169.254.x 是自协商地址，没有路由）。"""
    if ip.startswith("127.") or ip.startswith("169.254.") or ip == "0.0.0.0":
        return False
    return True


def subnet_broadcast(ip, prefix_len):
    """192.168.3.116/24 -> 192.168.3.255"""
    mask = (0xFFFFFFFF << (32 - prefix_len)) & 0xFFFFFFFF
    ip_i = struct.unpack("!I", socket.inet_aton(ip))[0]
    bcast_i = (ip_i & mask) | (~mask & 0xFFFFFFFF)
    return socket.inet_ntoa(struct.pack("!I", bcast_i))


def broadcast_targets():
    """返回 [(广播地址, 本机该网段的 IP 或 None), ...]，已去重。

    每个目标都会带上网卡自己的 IP，这样广播包里的门牌号不会写错。
    """
    targets = []
    seen = set()
    for ip, plen in list_ipv4_networks():
        if not _is_usable(ip):
            continue
        bcast = subnet_broadcast(ip, plen)
        if bcast in seen:
            continue
        seen.add(bcast)
        targets.append((bcast, ip))
    # 全局广播兜底，源 IP 由系统选。
    targets.append(GLOBAL_BROADCAST)
    return targets


def _src_ip(target_host, timeout=0.2):
    """探测去往 target_host 时本机会用哪个源地址（没有对应网卡返回 None）。"""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.settimeout(timeout)
    try:
        s.connect((target_host, 9))
        ip = s.getsockname()[0]
        if ip and not ip.startswith("0.") and ip != "127.0.0.1":
            return ip
    except OSError:
        pass
    finally:
        s.close()
    return None


def build_announce(ip, port):
    """拼一个广播包。"""
    return MAGIC + b" %d %s %d\n" % (PROTO_VERSION, ip.encode("ascii"), port)


def parse_announce(data):
    """解析广播包，返回 (ip, port)，不是我们的包就返回 None。

    这是平板端 Java 解析逻辑的参考实现，两边格式必须一致。
    """
    if not data.startswith(MAGIC + b" "):
        return None
    try:
        text = data.decode("ascii")
    except UnicodeDecodeError:
        return None
    parts = text.strip().split()
    if len(parts) != 4 or parts[0] != "PENPAD":
        return None
    try:
        ver = int(parts[1])
        port = int(parts[3])
    except ValueError:
        return None
    if ver != PROTO_VERSION or not (0 < port < 65536):
        return None
    return parts[2], port


class Announcer:
    """后台线程，每秒广播一次自己的地址。"""

    def __init__(self, stream_port, extra_targets=None, interval=1.0, log=print):
        self.stream_port = stream_port
        self.extra_targets = list(extra_targets or [])
        self.interval = interval
        self._log = log
        self._stop = threading.Event()
        self._thread = None
        self._last_ips = {}

    def targets(self):
        return [USB_BROADCAST, GLOBAL_BROADCAST] + self.extra_targets

    def start(self):
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="penpad-announcer",
                                        daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=2.0)

    def _loop(self):
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            while not self._stop.is_set():
                targets = broadcast_targets() + list(self.extra_targets)
                for bcast, ip in targets:
                    if ip is None:
                        # 全局广播没有固定源网卡，让系统挑一张。
                        ip = _src_ip("1.1.1.1")
                    if not ip:
                        continue
                    if self._last_ips.get(bcast) != ip:
                        self._last_ips[bcast] = ip
                        self._log("[discover] 广播 %s → %s" % (ip, bcast))
                    try:
                        sock.sendto(build_announce(ip, self.stream_port),
                                    (bcast, DISCOVERY_PORT))
                    except OSError:
                        # 网卡不可用（虚拟网卡、已拔线）很正常，不该刷屏。
                        pass
                self._stop.wait(self.interval)
        finally:
            sock.close()


class Listener:
    """监听广播。生产环境用不到（跑在平板上），本机自测和排查用。"""

    def __init__(self, port=DISCOVERY_PORT):
        self.port = port
        self._stop = threading.Event()
        self._thread = None
        self.last = None

    def start(self, on_found=None):
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, args=(on_found,),
                                        daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=2.0)

    def _loop(self, on_found):
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(("", self.port))
        sock.settimeout(0.5)
        try:
            while not self._stop.is_set():
                try:
                    data, addr = sock.recvfrom(256)
                except socket.timeout:
                    continue
                except OSError:
                    break
                got = parse_announce(data)
                if got:
                    self.last = got
                    if on_found:
                        on_found(got[0], got[1], addr)
        finally:
            sock.close()


def _selftest():
    """本机端到端自测：起监听 + 起广播，看能不能互相找到。

    广播目标由网卡枚举自动算出来，所以这条测试同时验证了
    GetAdaptersAddresses 的封装有没有对。
    """
    print("=" * 56)
    print("  PenPad 发现协议自测")
    print("=" * 56)

    # 1) 报文编解码
    pkt = build_announce("192.168.42.99", 8767)
    print("报文样例: %r" % pkt)
    assert parse_announce(pkt) == ("192.168.42.99", 8767), "解析失败"
    assert parse_announce(b"garbage") is None
    assert parse_announce(b"PENPAD 9 1.2.3.4 8767") is None, "版本号应该被拒"
    assert parse_announce(pkt[:-1] + b" abc\n") is None
    print("[1/3] 编解码 OK")

    # 2) 枚举网卡
    nets = list_ipv4_networks()
    print("[2/3] 枚举到 %d 张 IPv4 网卡:" % len(nets))
    for ip, plen in nets:
        mark = "" if _is_usable(ip) else "  (跳过)"
        print("      %-16s /%-2d %s" % (ip, plen, mark))
    if not any(_is_usable(ip) for ip, _ in nets):
        print("      ✗ 没有可用网卡，跳过端到端")
        return 1

    # 3) 收
    found = []
    lis = Listener()
    lis.start(on_found=lambda got_ip, port, addr: found.append((got_ip, port)))
    time.sleep(0.3)
    ann = Announcer(8767)
    ann.start()
    deadline = time.time() + 4.0
    while time.time() < deadline and not found:
        time.sleep(0.1)
    ann.stop()
    lis.stop()

    if not found:
        print("[3/3] ✗ 4 秒内没收到自己的广播")
        print("      可能被防火墙拦了，或者本机不回环广播。")
        return 1

    print("[3/3] ✓ 收到 %d 条，第一条: %s:%d" % (len(found), found[0][0], found[0][1]))
    print()
    print("PASS —— 协议和网卡枚举都通了。")
    return 0


if __name__ == "__main__":
    raise SystemExit(_selftest())

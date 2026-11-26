"""离线验证 iter_aus/_wrap_au 会不会破坏码流。

拿 ffmpeg 直接生成的 test-cap.h264，按服务端同样的切分逻辑重组，
再喂给 ffmpeg 解码。如果重组后的帧是坏的，就说明切分逻辑有问题。
"""
import sys

def iter_nals(stream):
    buf = b""
    while True:
        chunk = stream.read(65536)
        if not chunk:
            break
        buf += chunk
        while True:
            i = buf.find(b"\x00\x00\x00\x01")
            j = buf.find(b"\x00\x00\x01")
            if i == -1 and j == -1:
                break
            if i != -1 and (j == -1 or i <= j):
                start, sc_len = i, 4
            else:
                start, sc_len = j, 3
            body = start + sc_len
            k4 = buf.find(b"\x00\x00\x00\x01", body)
            k3 = buf.find(b"\x00\x00\x01", body)
            if k4 != -1 and (k3 == -1 or k4 <= k3):
                nxt = k4
            elif k3 != -1:
                nxt = k3
            else:
                nxt = -1
            if nxt == -1:
                yield buf[start:]
                buf = b""
                break
            yield buf[start:nxt]
            buf = buf[nxt:]
    if buf:
        yield buf

def _sc_len(data):
    if data.startswith(b"\x00\x00\x00\x01"):
        return 4
    if data.startswith(b"\x00\x00\x01"):
        return 3
    return 0

def _wrap_au_fixed(cur, key, sps, pps):
    data = b"".join(cur)
    if not (key and sps and pps):
        return data
    sc = _sc_len(data)
    insert_at = 0
    if sc and len(data) > sc and (data[sc] & 0x1F) == 9:
        nxt = -1
        i = sc + 1
        while i < len(data):
            if data[i] == 0 and data[i:i + 4] == b"\x00\x00\x00\x01":
                nxt = i
                break
            if data[i] == 0 and data[i:i + 3] == b"\x00\x00\x01":
                nxt = i
                break
            i += 1
        insert_at = nxt if nxt != -1 else len(data)
    elif sc:
        insert_at = sc
    return data[:insert_at] + sps + pps + data[insert_at:]

def _wrap_au_old(cur, key, sps, pps):
    data = b"".join(cur)
    if key and sps and pps:
        if data.startswith(b"\x00\x00\x00\x01\x09"):
            return data[:5] + sps + pps + data[5:]
        return sps + pps + data
    return data

def iter_aus(stream, wrap):
    cur = []
    key = False
    sps = None
    pps = None
    for nal in iter_nals(stream):
        if len(nal) <= 4:
            continue
        off = 4 if nal.startswith(b"\x00\x00\x00\x01") else 3
        if len(nal) <= off:
            continue
        nal_type = nal[off] & 0x1F
        if nal_type == 7:
            sps = nal
            continue
        if nal_type == 8:
            pps = nal
            continue
        if nal_type == 9:
            if cur:
                yield wrap(cur, key, sps, pps)
                cur = []
                key = False
        cur.append(nal)
        if nal_type == 5:
            key = True
    if cur:
        yield wrap(cur, key, sps, pps)

if __name__ == '__main__':
    src = sys.argv[1]
    for mode in ('fixed', 'old'):
        wrap = _wrap_au_fixed if mode == 'fixed' else _wrap_au_old
        out = 'rebuilt-%s.h264' % mode
        n = 0
        with open(src, 'rb') as f, open(out, 'wb') as o:
            for au in iter_aus(f, wrap):
                o.write(au)
                n += 1
        print('%s -> %s, %d access units' % (mode, out, n))

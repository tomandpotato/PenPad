# -*- coding: utf-8 -*-
import json, os, sys, tempfile, threading, http.server, functools
sys.path.insert(0, r"H:\\编程区\\tablet-pad")
import update_check as uc

ok = 0
def eq(a, b, msg):
    global ok
    if a == b: ok += 1
    else: print("FAIL", msg, "got", a, "want", b)

eq(uc.parse_version("1.4.0"), (1,4,0), "parse 1.4.0")
eq(uc.parse_version("v1.4"), (1,4), "parse v1.4")
eq(uc.parse_version("junk"), None, "parse junk")
eq(uc.is_newer("1.5.0", "1.4.0"), True, "newer")
eq(uc.is_newer("1.4.0", "1.4.0"), False, "same")
eq(uc.is_newer("1.4.1", "1.4"), True, "1.4.1 > 1.4")
eq(uc.is_newer("1.4.0", "1.10.0"), False, "1.4 < 1.10")

# 起本地 feed
d = tempfile.mkdtemp()
open(os.path.join(d, "feed.json"), "w", encoding="utf-8").write(json.dumps(
    {"version": "9.9.9", "url": "https://example.com/x.exe", "notes": "test"}))
os.makedirs(os.path.join(d, "bad"), exist_ok=True)
open(os.path.join(d, "bad", "feed.json"), "w", encoding="utf-8").write("{not json")
h = functools.partial(http.server.SimpleHTTPRequestHandler, directory=d)
srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), h)
threading.Thread(target=srv.serve_forever, daemon=True).start()
base = "http://127.0.0.1:%d" % srv.server_address[1]

r = uc.check(base + "/feed.json")
eq(r and r["has_update"], True, "local feed has_update")
eq(r["latest"], "9.9.9", "latest")
eq(r["url"], "https://example.com/x.exe", "url")

eq(uc.check(base + "/missing.json"), None, "404 -> None")
eq(uc.check(base + "/bad/feed.json"), None, "bad json -> None")
eq(uc.check(""), None, "empty feed -> None")

# 异步
done = []
t = uc.check_async(base + "/feed.json", lambda x: done.append(x))
t.join(5)
eq(bool(done and done[0] and done[0]["has_update"]), True, "async")
srv.shutdown()
print("PASS", ok)

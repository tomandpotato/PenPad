import difflib, sys

a = open(r"H:/编程区/tablet-pad/versions/v1.2-pre-slim-223MB-20261118/penpad_h264.py",
         encoding="utf-8").read().splitlines()
b = open(r"H:/编程区/tablet-pad/penpad_h264.py", encoding="utf-8").read().splitlines()
d = list(difflib.unified_diff(a, b, "v1.2快照", "主目录", lineterm="", n=1))
print("差异行数: %d" % len(d))
for line in d[:80]:
    print(line)

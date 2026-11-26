"""把 DisplayActivity.java 里 ImageReader/GL 那套删掉，恢复 Surface 直出。

按行号做精确手术，做完打印结果方便核对。
"""
import io
import shutil
import sys

path = r'H:\编程区\tablet-pad\android\src\com\penpad\app\DisplayActivity.java'
bak = path + '.bak-gl'
shutil.copy(path, bak)

with io.open(path, encoding='utf-8') as f:
    lines = f.read().split('\n')

print('total lines', len(lines))

# 找到要删的区间：从 "/** 诊断用：直接读解码器输出的 Y/U/V 平面" 到 planeBytes 的结束
start = None
for i, ln in enumerate(lines):
    if '诊断用：直接读解码器输出的 Y/U/V 平面' in ln:
        start = i
        break
end = None
if start is not None:
    # planeBytes 的结尾是 "        return out;" 后跟 "    }"
    for j in range(start, len(lines)):
        if lines[j].strip() == 'return out;':
            # 后面那行应该是 }
            end = j + 1
            break

print('delete range', start, end)
if start is None or end is None:
    print('FAILED to locate block')
    sys.exit(1)

replacement = [
    '    private Surface awaitSurface() throws IOException {',
    '        long deadline = System.currentTimeMillis() + 5000;',
    '        while (System.currentTimeMillis() < deadline) {',
    '            Surface s = surface;',
    '            if (s != null && s.isValid()) return s;',
    '            try { Thread.sleep(50); } catch (InterruptedException ignored) { }',
    '        }',
    '        throw new IOException("no valid surface");',
    '    }',
]

new_lines = lines[:start] + replacement + lines[end + 1:]

with io.open(path, 'w', encoding='utf-8', newline='\n') as f:
    f.write('\n'.join(new_lines))

print('new total lines', len(new_lines))

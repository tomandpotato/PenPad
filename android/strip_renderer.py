"""删掉 YuvRenderer 这个 GL 渲染类，回到 Surface 直出。"""
import io

path = r'H:\编程区\tablet-pad\android\src\com\penpad\app\DisplayActivity.java'

with io.open(path, encoding='utf-8') as f:
    lines = f.read().split('\n')

# 找 YuvRenderer 注释块的开头
start = None
for i, ln in enumerate(lines):
    if '自己把 YUV420 画到 GLSurfaceView 上' in ln:
        start = i - 1   # 上一行的 /**
        break

if start is None:
    print('not found')
    raise SystemExit(1)

# 文件最后一行是类的结束 }
# 删到倒数第二行之前
new_lines = lines[:start] + lines[-1:]

with io.open(path, 'w', encoding='utf-8', newline='\n') as f:
    f.write('\n'.join(new_lines))

print('removed lines', len(lines) - len(new_lines), 'new total', len(new_lines))

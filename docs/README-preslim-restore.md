# 瘦身前版本（223.3 MB）—— 复原副本

生成时间：2026-11-18 00:36
来源：把 `H:\编程区\tablet-pad` 复制一份，再把 2026-11-17 晚那次瘦身（223.3 MB → 24.2 MB）
的所有改动**逐条回滚**。

## 里面有什么

| 路径 | 说明 |
|---|---|
| `dist\PenPad\PenPad.exe` | 打包好的 223.3 MB 版（1055 个文件），双击即可运行 |
| 其余源码 | 回滚到瘦身前状态的完整工程（含 `.build-venv`，可原地重新打包） |

## 回滚时改了什么（= 瘦身时改了什么）

| 文件 | 已回滚成 |
|---|---|
| `server.py` | 笔注入 `PenInjector` 重新内联（845 行），不再是 `from pen_injector import *` |
| `pen_injector.py` | **删除**（内容已回到 server.py） |
| `penpad_h264.py` | `from server import PenInjector`；ffmpeg 用 `_FFMPEG_LGPL else _FFMPEG_GPL`；配对码回到 `secrets.choice`；`encoder.args(...)` 去掉 `capture=True` |
| `encoder.py` | `_mf_args` 去掉 capture 参数与 `-vf hwdownload,...`；`PROBE_VERSION` 回到 2 |
| `PenPad.spec` | datas 指回 `vendor/ffmpeg-lgpl/*`；hiddenimports 加回 `server / numpy / mss / websockets / PIL`；`excludes=[]` |
| `pack.py` / `pack.ps1` | 检查项回到 ffmpeg-lgpl 三件套 |

## 已验证

- 导入自检：`server.PenInjector` 正常、`penpad_h264.FFMPEG` 指向 `vendor/ffmpeg-lgpl/ffmpeg.exe`、`PROBE_VERSION = 2`
- 打包产物：**223.3 MB / 1055 个文件**（与瘦身前那个包的数字完全一致）
- 老依赖都在：`_internal/numpy`、`_internal/PIL`、`_internal/websockets`、`_internal/vendor/ffmpeg-lgpl`（152MB 共享版）
- `PenPad.exe` 启动正常（4 秒内窗口 Running，随后手动结束）

## 两个小提醒

1. **文档措辞没回滚**：`THIRD-PARTY-NOTICES.md` 和 `docs/manual.html` 里仍是瘦身后的
   ffmpeg-slim 许可说明，包里那份说明书也带着这行。不影响运行，只是文案。
2. 这个副本的 `dist\PenPad\` 是按**老 spec** 打出来的，所以它用的是 152MB 的
   BtbN 共享版 ffmpeg，功能上和 24.2MB 新版等价（少一个 h264_mf 的 `-vf` 补丁）。

## 回滚到这份（可选）

把本目录的源码覆盖回主目录就行（先备份现版）：

```powershell
Copy-Item 'H:\编程区\tablet-pad\versions\v1.2-pre-slim-223MB-20261118\*' 'H:\编程区\tablet-pad\' -Recurse -Force
```

注意别把 `dist\` 一起覆盖回去 —— 那会把现版的 24.2MB 包替换成 223MB 的。

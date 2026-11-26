# 第三方组件与许可证

这份产品里用到的、**不是我们自己写的**代码，以及分发时必须遵守的条款。

发版前请对照最后一节的检查清单逐条过。

> 最后核对：2026-11-20（P4 收口）
> 对应的打包脚本：[pack.ps1](pack.ps1)；打包清单：[PenPad.spec](PenPad.spec)

---

## 1. ffmpeg（LGPL v2.1 或更新）

- **来源**：自己编译的最小静态版。源码 **FFmpeg 7.1.1**
  （https://ffmpeg.org/releases/ffmpeg-7.1.1.tar.xz）
- **文件**：`vendor/ffmpeg-slim/`
  - `ffmpeg.exe` —— 2.4 MB 单文件静态链接（原 BtbN 共享版 152 MB）
  - `LICENSE.txt` —— LGPL 2.1 全文
  - `BUILD.txt` —— 构建环境、**与二进制逐字一致的** configure 参数、源码获取方式
  - `apply-link-patch.sh` —— 唯一的源码改动，可重复执行的脚本（幂等）
- **许可证**：**LGPL v2.1 or later**
  （`--disable-gpl --disable-nonfree`，不带 `--enable-version3`）
- **为什么自己编**：BtbN 的 avcodec-63.dll 一个就 88 MB，里面 99% 的编解码器
  用不到。这个产品只需要「ddagrab 抓屏 + h264 硬编」，`--disable-everything`
  之后整包从 152 MB 掉到 2.4 MB，功能完全一致。
- **为什么这样不违反协议**：
  1. ffmpeg 是**独立可执行程序**，PenPad 只是 `Popen` 它，没有链接进 PenPad
  2. 随包附带 LGPL 全文 ✓（`vendor/ffmpeg-slim/LICENSE.txt` 与 `licenses/ffmpeg-LGPL-2.1.txt`）
  3. 提供源码获取方式 ✓（`BUILD.txt` 里的地址 + 完整构建参数 + 链接补丁脚本）
  4. 没有引入任何 GPL 组件（`--disable-gpl`，x264/x265 一个都没有）
- **源码改动**：只有一处链接补丁 —— `libavcodec/Makefile` 末尾追加
  `OBJS += aom_film_grain.o`。原因见 `BUILD.txt` 第三节，不改任何行为。
- **实测**：100 fps 抓屏 + nvenc 编码正常；`ddagrab`、`hwdownload`、
  `h264_nvenc / h264_amf / h264_mf` 都在。

### 开发机上的那份全量版

`vendor/ffmpeg-lgpl/`（BtbN 的 LGPL 共享版，152 MB）**只在开发机上做对照**，
不进货。打包脚本只收 `vendor/ffmpeg-slim/`。

---

## 2. wintab32.dll（MIT）

- **来源**：pain-studio-mask（https://github.com/stopperw/pain-studio-mask），v0.1.0
- **用途**：虚拟数位板，给 CSP / SAI 这类只认 Wintab 的软件用
- **许可证**：MIT。**MIT 第 1 条要求「保留版权声明」**，所以许可证文本和来源说明
  必须和 DLL 一起进包 —— 只放 DLL 不放许可证，等于没满足。
- **包内位置**：`_internal/wintab/LICENSE-pain-studio-mask.txt`、`_internal/wintab/SOURCE.txt`

---

## 3. cryptography（Apache-2.0 或 BSD-3-Clause，二选一）

- **版本**：50.0.2
- **用途**：P3 传输加密，第一次使用 TLS 时生成自签 EC P-256 证书
- **许可证**：双许可，使用者可任选其一。两种条款文本都在包里：
  `_internal/licenses/cryptography-LICENSE.APACHE`、`_internal/licenses/cryptography-LICENSE.BSD`
- 打了 Apache-2.0 的内容，注意 Apache 2.0 第 4 条要求保留 NOTICE 与变更说明；
  我们没有修改它的任何源码。

## 4. cffi（MIT）

- **版本**：2.1.1
- **用途**：被 cryptography 的 Rust 扩展依赖（`_cffi_backend`）
- **许可证**：MIT，全文见 `_internal/licenses/cffi-LICENSE`

## 5. segno（BSD-3-Clause）

- **版本**：随源码放在 `third_party/segno/`（纯 Python，无编译产物）
- **用途**：「扫码绑定」生成配对二维码
- **许可证**：BSD-3-Clause，Copyright (c) 2016-2025 Lars Heuer。
  全文见 `_internal/licenses/segno-LICENSE`

## 6. PyInstaller（GPL-2.0 + 特例条款）

- **版本**：6.22.3（打包工具，不是运行时依赖）
- **关键点**：PyInstaller 的 **bootloader** 是 GPL-2.0，但它带一条
  **明确的例外条款**：用它打包出来的程序**不受 GPL 约束**，可以闭源、
  可以商用、可以换任何许可证。
- 例外条款全文见 `_internal/licenses/PyInstaller-COPYING.txt`
  （这是随包必须附带的，否则「我们的程序可以闭源」这句话没有依据）。

## 7. Python / CPython 3.11（PSF License）

- 打包出来的 exe 里带着 CPython 运行时（`python311.dll` 等）
- 许可证：Python Software Foundation License，全文见
  `_internal/licenses/Python-PSF-LICENSE.txt`

## 8. setuptools 65.5.0（MIT）

- PyInstaller 收集时带进来的，全文见 `_internal/licenses/setuptools-LICENSE`

---

## 不构成第三方组件的东西

- **Windows 系统 DLL**（`api-ms-win-*.dll`、`VCRUNTIME140.dll`、`vcruntime140_1.dll`）
  是 PyInstaller 从系统复制的运行时重定向层，属于 Windows 的一部分，
  随程序携带是正常的、也不需要额外声明。
- **Python 标准库**（`_ssl.pyd`、`_socket.pyd`、`_tkinter.pyd` 等）已包含在
  上面第 7 条的 CPython 许可里。
- `numpy` / `Pillow` / `mss` / `websockets` 只属于老的网页版 `server.py`，
  已经被 `PenPad.spec` 的 `excludes` 排掉，**不在分发包里**，所以不需要声明。

---

## 分发检查清单

发版前逐条确认（`pack.ps1` 会自动检查前 11 条，全部 OK 才算打包成功）：

- [ ] `_internal/vendor/ffmpeg-slim/LICENSE.txt` 在包里
- [ ] `_internal/vendor/ffmpeg-slim/BUILD.txt` 在包里
- [ ] `_internal/vendor/ffmpeg-slim/apply-link-patch.sh` 在包里
- [ ] `_internal/wintab/LICENSE-pain-studio-mask.txt` 在包里
- [ ] `_internal/wintab/SOURCE.txt` 在包里
- [ ] `_internal/licenses/` 下 8 个文件齐全（ffmpeg / cryptography×2 / cffi / segno / PyInstaller / Python / setuptools）
- [ ] `THIRD-PARTY-NOTICES.md` 在包根目录
- [ ] `ffmpeg.exe -version` 的 configuration 里**没有** `--enable-gpl`、没有 `--enable-version3`
- [ ] `ffmpeg.exe -encoders` 里没有 `libx264` / `libx265`
- [ ] 包里没有 `vendor/ffmpeg-lgpl`（152 MB 的开发用对照版不该进货）
- [ ] 包内没有 `x264` / `x265` 任何文件

第 12 条由 `tools/ffbuild/check_ffmpeg_config.py` 自动核对（`pack.ps1` 的第 4 步会调它）：

- [ ] `BUILD.txt` 里的 configure 参数和 `ffmpeg.exe -version` 打出来的 **`configuration:` 行逐字一致**
      —— 这条一旦漂移，「源码可复现」就是假话。2026-11-20 就真漂移过一次
      （少了 `wrapped_avframe` 两处和四组单引号），是逐字对比才发现的。

手工确认（脚本查不了、需要人看一眼）：

- [ ] 如果更新过 ffmpeg，`apply-link-patch.sh` 仍然能在新源码树上跑通

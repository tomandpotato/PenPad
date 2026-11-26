# 第三方组件与许可证

这份产品里用到的第三方代码，以及分发时需要遵守的条款。

## ffmpeg（LGPL v2.1 或更新）

- **来源**：自己编译的最小静态版。源码 **FFmpeg 7.1.1**
  （https://ffmpeg.org/releases/ffmpeg-7.1.1.tar.xz）
- **文件**：`vendor/ffmpeg-slim/` 下 3 个文件
  - `ffmpeg.exe` —— 2.4 MB 单文件静态链接（原 BtbN 共享版 152 MB）
  - `LICENSE.txt` —— LGPL 2.1 全文
  - `BUILD.txt` —— 构建环境、完整 configure 参数、源码获取方式、补丁说明
- **许可证**：**LGPL v2.1 or later**（`--disable-gpl --disable-nonfree`，不带
  `--enable-version3`）
- **为什么自己编**：BtbN 的 avcodec-63.dll 一个就 88 MB，里面 99% 的编解码器
  我们一辈子用不到。这个产品只需要「ddagrab 抓屏 + h264 硬编」，
  `--disable-everything` 之后整包从 152 MB 掉到 2.4 MB，功能完全一致。
- **为什么这样不违反协议**：
  1. ffmpeg 是**独立可执行程序**，PenPad 只是 `Popen` 它，没有链接进 PenPad
     —— 所以 PenPad 自己可以闭源
  2. 随包附带 LGPL 全文 ✓（`LICENSE.txt`）
  3. 提供源码获取方式 ✓（源码地址和完整构建参数在 `BUILD.txt` 里）
  4. 没有引入任何 GPL 组件（`--disable-gpl`，x264/x265 一个都没有）
- **源码改动**：除 `libavcodec/Makefile` 里追加一行 `OBJS += aom_film_grain.o`
  （纯链接补丁，不改行为）之外，源码零修改。详见 `BUILD.txt`。
- **实测**：100 fps 抓屏 + nvenc 编码正常；`ddagrab`、`hwdownload`、
  `h264_nvenc / h264_amf / h264_mf` 都在。

### 开发机上的那份全量版

`vendor/ffmpeg-lgpl/`（BtbN 的 LGPL 共享版，152 MB）**只在开发机上做对照**，
不进货。打包脚本只收 `vendor/ffmpeg-slim/`。

## wintab32.dll（MIT）

- **来源**：pain-studio-mask（https://github.com/stopperw/pain-studio-mask），v0.1.0
- **用途**：虚拟数位板，给 CSP / SAI 这类只认 Wintab 的软件用
- **许可证**：MIT，允许商用与再分发，须保留版权声明
- **完整文本**：`wintab/LICENSE-pain-studio-mask.txt`

## 其他 Python 依赖

打包版现在只用标准库 + ctypes（连 numpy / Pillow / websockets 都没有了，
它们只属于老的网页版 `server.py`，打包时被 `excludes` 排掉）。

## 分发检查清单

发版前逐条确认：

- [ ] `vendor/ffmpeg-slim/LICENSE.txt` 在包里
- [ ] `vendor/ffmpeg-slim/BUILD.txt` 在包里
- [ ] `wintab/LICENSE-pain-studio-mask.txt` 在包里
- [ ] `ffmpeg.exe -version` 的 configuration 里**没有** `--enable-gpl`、没有 `--enable-version3`
- [ ] `ffmpeg.exe -encoders` 里没有 `libx264` / `libx265`
- [ ] 包里没有 `vendor/ffmpeg-lgpl`（152 MB 的开发用对照版不该进货）

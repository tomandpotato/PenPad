# PenPad — 把安卓平板变成数位屏

> **Turn an Android tablet into a wired pen display for Windows.**
> Video is streamed as H.264 over a single USB cable; pressure, tilt and eraser come
> back to the PC as real Windows Ink / Wintab events (CSP, SAI, Photoshop work out of the box).
> Free, open source, no dongle, no developer options needed. Measured end-to-end latency: 73–82 ms.

Windows 主机 + 安卓平板，**一根 USB 线**：画面走 H.264，笔的压感 / 倾斜 / 橡皮回传到 PC，
变成真正的 Windows 笔事件（支持 Windows Ink 与 Wintab，CSP / SAI / PS 都能用）。

> **当前状态：alpha+（有安装包了，但仍不是给普通用户的双击即用版）。**
> 能画、能连、能做副屏；安装包会装程序、带 APK、配防火墙、做首次检查。
> 还差：非高通机型的解码兜底、一键体检页、代码签名。诚实的差距见下面「已知限制」。

## 它和别的方案有什么不同

| | PenPad | 商业数位屏 | 无线串流（spacedesk 等） |
|---|---|---|---|
| 连接方式 | USB 有线（RNDIS，不需要开发者选项） | 专用硬件 | WiFi |
| 压感 / 倾斜 | 有 | 有 | 基本没有 |
| Wintab（CSP / SAI） | 有 | 有 | 没有 |
| 可审计 / 可自己改 | 开源 | 否 | 部分 |
| 价格 | 免费 | 几百到几千 | 免费/付费 |

## 工作原理

```
PC: ddagrab(DXGI) → NVENC/AMF/QSV → H.264 Annex-B → TCP 8767
平板: TCP → MediaCodec(硬解) → SurfaceView
平板: 笔事件(25 字节) → TCP → Windows Ink 注入 / Wintab 通道
发现: PC 每 0.3s UDP 8768 广播自己的 IP
```

## 快速开始

1. **装 PC 端**，二选一：
   - **免安装版**（推荐先试）：从 [Releases](https://github.com/tomandpotato/PenPad/releases)
     下 `PenPad-1.5.0-win64.zip`，解压到任意目录，双击 `PenPad.exe`。
     绿色版，删掉文件夹就等于卸载，不写注册表。
   - **安装包**：`PenPad-Setup-1.5.0.exe`——自动配防火墙规则、做首次检查、带卸载入口。
     安装包不随仓库发布（内有 ffmpeg 二进制），用 `installer/build-installer.ps1` 自己编。
2. **装平板 App**：把安装目录里 `android\PenPad.apk` 传到平板装上
   （或者电脑上有 adb 时，在「首次设置引导」里按 a 一键装）
3. **用 USB 线连平板**：平板上打开「USB 共享网络」，再打开 PenPad App
4. **连不上？** 平板上点右上角 **IP**，手动填电脑地址（电脑 IP 在 PenPad 窗口底栏）。
   广播被防火墙/AP 隔离吃掉时，这是唯一救命的路
5. **要当副屏**（可选）：先装 [Virtual Display Driver](https://github.com/VirtualDrivers/Virtual-Display-Driver)

> **电脑上先点一次「体检」**（窗口左下角）。它会把 ffmpeg、硬件编码、
> 主屏/虚拟屏、adb、端口、防火墙、APK、本机 IP 一次列出来，
> 少什么直接说缺什么——比对着黑屏猜快得多。

> 平板上装过以前测试版的，先卸载再装。旧包是 debug 签名，新包是正式签名，
> 不能覆盖升级（见 [android/SIGNING.md](android/SIGNING.md)）。

### 从源码运行（开发者路径，不是给普通用户的）

普通用户请用上面的发布包。想自己跑源码，除了 Windows 10/11 + Python 3.11，还要有：

- **一块支持硬件编码的 GPU**（NVENC / AMF / QSV）。软件编码在 1080p 下会明显掉帧。
- **ffmpeg**。程序按这个顺序找：
  `vendor/ffmpeg-slim/ffmpeg.exe` → `vendor/ffmpeg-lgpl/ffmpeg.exe` → `vendor/imageio_ffmpeg/...`。
  发布包里的 slim 版是**唯一实测过**的组合——低延迟参数 `-rc cbr_ld_hq` 要求
  NVENC SDK 12.2+ 编进构建里，随手换一个全量版大概率在编码器探测阶段就报错。
  构建参数和许可证见 [THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md)。

```powershell
git clone https://github.com/tomandpotato/PenPad.git
cd PenPad
pip install -r requirements.txt
python PenPad.pyw
```

平板 APK 是构建产物，不在仓库里：从 [Releases](https://github.com/tomandpotato/PenPad/releases)
下载，或用 `android/build.ps1` 自己编（需要 Android SDK）。

安装包怎么构建、装到哪里、卸载清什么，见 [installer/README.md](installer/README.md)。
完整步骤见 [docs/manual.html](docs/manual.html)。

## 版本与更新

- 版本号唯一来源是 [version.py](version.py)，界面底部显示 `v1.5.0`。
- 「检查更新」按钮会读 `UPDATE_FEED_URL` 指向的 JSON（示例见
  [docs/update-feed.example.json](docs/update-feed.example.json)）。**默认留空 = 完全不联网。**
- 只提示「有新版本 + 打开下载页」，不做静默自我替换。

## 已知限制（别看漏）

- 安卓端会扫系统里的 H.264 解码器，厂商硬解优先（高通 `c2.qti`、麒麟 `OMX.hisi` 等），扫不到才退回软件解码；软件解码在 1080p 下会明显掉帧
- 笔采样被限制在约 62.5Hz（Windows 注入 API 的节流限制），快速画线会有棱角
- 副屏模式依赖第三方 VDD 驱动，驱动没起来时需要手动重建虚拟屏
- 不支持音频、剪贴板、文件拖拽；仅支持 Windows 主机
- 延迟实测 **73~82ms**（端到端，含抓屏相位与上屏）；日志里 17ms 只是最后一段，不要引用
- 仅保证「兼容性表」内机型，其他机型欢迎反馈

## 兼容性

| 机型 | 连接 | 压感 | 备注 |
|---|---|---|---|
| 联想小新 Pad（ZUI，高通） | ✅ USB 共享网络 | ✅ | 主力开发机，73~82ms 数据出自这里 |
| 华为 nova 7 Pro 5G（JER-AN10，麒麟 985 / Android 12） | ✅ WiFi 或 adb reverse | ❌ 无笔 | 2026-11-19 实测：硬解 `OMX.hisi.video.decoder.avc` 正常，1080p@60 稳定、无积压；60Hz 屏，建议 `fps=60` |

## 许可

- 代码：[GPL-3.0](LICENSE)。**PenPad 的名称和图标不在 GPL 授权范围内**，修改版必须改名换图标，见 [NOTICE.md](NOTICE.md)。
- 第三方组件与许可证：[THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md)

## 赞助

官方版本永远免费，没有广告，也不解锁任何付费功能。

- 爱发电：（待上线）
- 赞助只用于支付签名证书、测试设备与服务器；名单见 `SPONSORS.md`（待建）

> **官方免费。** 任何在淘宝 / 闲鱼上售卖本软件的都不是官方，请举报并退款。

## 贡献

先看 [OPEN-SOURCE-SPONSOR.md](OPEN-SOURCE-SPONSOR.md) 与 issue 模板。
提交 PR 前请确认你有权提交该代码（后续可能启用 CLA，以保留商业授权的可能性）。

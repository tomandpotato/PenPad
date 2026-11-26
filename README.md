# PenPad

把安卓平板当数位屏用。**USB 直连，不经过 WiFi。**

## 它做了什么

```
平板 Chrome                    Windows
┌──────────┐   JPEG 帧    ┌─────────────────┐
│  canvas  │ ←─────────── │ mss 抓屏 → JPEG │
│          │   WebSocket  │                 │
│ pointer  │ ─────────────→│ ctypes          │
│  事件    │   x/y/p/tilt │ InjectSynthetic │
└──────────┘              │  PointerInput   │
     ↑                    │  (PT_PEN)       │
     │  adb reverse       └─────────────────┘
     └──── USB 数据线 ────────→ Windows Ink
```

- 画面：`mss` 抓主屏 → 缩到 1600 宽 → JPEG → WebSocket
- 输入：浏览器 PointerEvent（pressure / tiltX / tiltY）→ WebSocket → 两条路：
  - `InjectSyntheticPointerInput(PT_PEN)` → Windows Ink（Chrome / Krita / PS 这类认）
  - `psm_bridge` → 虚拟 wintab32.dll → Wintab（CSP / SAI 这类只认 Wintab 的认）
- 传输：`adb reverse`，所有流量走 USB 线

## 启动

### 用打包好的 exe（推荐）

解压 `dist\PenPad-win64.zip`，双击里面的 `PenPad.exe`。

**第一次先点「测试笔注入」**——弹「创建成功」就说明这台机器能用，再点「启动」。

> 为什么给的是一个文件夹而不是单个 exe：单文件模式运行时要先把自己解压到 `%TEMP%`，在安全软件/受限环境里经常失败（`Could not create temporary directory!`）。目录模式不解压、启动更快、更稳。

### 用源码

双击 `PenPad.pyw`，点「启动」。

它会自己做完：起 adb server → 检查平板 → 建 USB 隧道 → 拉起服务 → 在平板上打开页面。
日志直接显示在窗口里，关窗口会问你要不要一起停掉服务。

**平板端**：第一次打开后，Chrome 右上角菜单 → **「添加到主屏幕」**。

之后从桌面图标直接进——**全屏、没有地址栏**，跟原生 App 一样。这是 PWA，不用装 APK。

> 注意：从桌面图标打开时，PC 端服务必须已经在跑（否则是白屏）。

也可以纯命令行（不用 GUI）：

```
pwsh -File .\start.ps1
```

或者手动：

```
adb reverse tcp:8765 tcp:8765
adb reverse tcp:8766 tcp:8766
python server.py
```

## 文件

| 文件 | 用途 |
|---|---|
| `PenPad.pyw` | **Windows 启动器**，双击运行 |
| `server.py` | 主服务：抓屏 + WebSocket + 笔注入 + PWA |
| `psm_bridge.py` | **Wintab 专用通道**：把笔事件发给 CSP 里那块虚拟数位板 |
| `install_wintab.ps1` | 给画图软件装/卸 Wintab 通道 |
| `wintab/` | 虚拟数位板 `wintab32.dll` + `psm.json`（来自 pain-studio-mask，MIT） |
| `wintab_probe.py` | Wintab 小画板，验证压力（开图形界面） |
| `test_wintab_link.py` | Wintab 端到端自检（命令行，PASS/FAIL） |
| `start.ps1` | 纯命令行一键启动 |
| `probe_pen.py` | 自检：PT_PEN 设备能否创建 |
| `test_inject.py` | 自检：往画图注入一条波浪线 |
| `vendor/` | mss / websockets 依赖 |

## Wintab 专用通道（CSP / SAI）

CSP 这类画图软件默认走 **Wintab**，认不出 Windows Ink 注入的笔：坐标能进，
**压力进不去**，画出来永远是等宽线。

所以给它们单开一条路：把一个虚拟 `wintab32.dll` 放到画图软件的 exe 旁边。
这个 DLL 会在 `127.0.0.1:40302` 上开一块「数位板」，`server.py` 把同一批笔事件
再发一份过去 —— 软件以为自己插了块真的数位板。

**不装内核驱动、不要签名、不重启。** 删掉文件就干净了。

### 装

```powershell
.\install_wintab.ps1 -App "$env:ProgramFiles\CELSYS\CLIP STUDIO 1.5\CLIP STUDIO PAINT"
```

它会：
1. 备份原来的 `wintab32.dll`（如果软件自带）
2. 按这台机器的屏幕重写 `psm.json`（设备坐标 = 像素×1000）
3. 把 `wintab32.dll` + `psm.json` 放进软件目录

然后 **完全退出画图软件再重开**，数位板设置里选 **Wintab**（不要选 Windows Ink）。

### 先验通道，再开 CSP

```powershell
python wintab_probe.py      # 弹个小画板，线有粗细就是通了
python test_wintab_link.py  # 命令行自动断言，最后打印 PASS
```

`wintab_probe.py` 直接开一块 Wintab 上下文，和平板上画 —— 看到线从细变粗，
就说明「平板 → server → 虚拟数位板 → 软件」整条链路是通的，剩下的只是软件设置。

### 卸

```powershell
.\install_wintab.ps1 -App "..." -Uninstall
```

### 限制

- **没有倾斜（tilt）**。PSM 协议本身只带 x/y/pressure/buttons，不带 orientation。
  要倾斜得改他们的协议和 DLL。压力够用，倾斜目前没有。
- 只影响放在那个目录里的软件，不动系统的 `wintab32.dll`。
- 画图软件必须和 `server.py` 在同一台机器上（走本机 TCP）。

## Android APK

`android\PenPad.apk`（约 41 KB）——**WebView 全屏壳**，加载 `http://localhost:8765`，
隐藏地址栏和状态栏、锁横屏、防息屏、加载失败自动重连。

它仍然依赖 PC 端服务在跑（走 `adb reverse` 的 USB 通道），不是独立应用。

### 安装

小米 / 红米（HyperOS）**会拦 `adb install`**，报 `INSTALL_FAILED_USER_RESTRICTED`。
两个办法：

**手动装（最快）**

APK 已经推到平板 `/sdcard/Download/PenPad.apk`：
`文件管理 → 下载 → PenPad.apk → 安装`，提示「安装未知应用」时允许。

**开 USB 安装（以后方便）**

`设置 → 更多设置 → 开发者选项 → USB 安装` 打开（可能要小米账号），然后：

```
adb install -r android\PenPad.apk
```

### 重新构建

```
cd android
powershell -ExecutionPolicy Bypass -File build.ps1
```

需要 JDK 17 + Android SDK（本机装在 `D:\android-build`，build-tools 35.0.0 + android-35）。
不用 Gradle，直接 `aapt2 → javac → d8 → zipalign → apksigner`。

## 调参数

`server.py` 顶部：

| 变量 | 默认 | 说明 |
|---|---|---|
| `TARGET_FPS` | 30 | 抓屏帧率上限 |
| `TARGET_WIDTH` | 1600 | 传输宽度，越小越流畅越糊 |
| `JPEG_QUALITY` | 70 | 画质/带宽 |
| `PAGE_PORT` / `WS_PORT` | 8765 / 8766 | 改了两个都要重新 `adb reverse` |

## 已知限制

- **笔注入到当前前台窗口**，目标软件必须在前台
- **CSP / SAI 用 Wintab 专用通道（见上）**，数位板设置选 Wintab；倾斜没有，只有压力
- `mspaint` 不认压感，画出来是等宽的；要验粗细用 Krita / PS（Windows Ink）或 CSP（Wintab）
- 只抓主显示器，多屏没做
- 手指触摸也会被当成笔（没过滤 `pointerType === 'touch'`）
- 没有加密，`0.0.0.0` 监听——同一局域网里别人也能连。只想 USB 用的话把 `start_page_server` 和 `websockets.serve` 的 host 改成 `127.0.0.1`
- `CreateSyntheticPointerDevice` 在受限沙箱里会报错 5（拒绝访问），需要普通用户权限的桌面会话

## 自检

```
python probe_pen.py     # 看 PT_PEN 设备建不建得起来
python test_inject.py   # 往画图里注入一条带压力的波浪线并截图
```

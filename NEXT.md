# 待办与想法

> ⚠️ **当前状态以 [STATE.md](STATE.md) 为准，架构决定以 [DECISIONS.md](DECISIONS.md) 为准。**
> 这份是历史最全的踩坑记录，但里面的数字和结论会过期（比如「必须管理员」已被推翻）。

> 最后更新：2026-11-17 晚
>
> 笔输入方案的完整调研（各家产品怎么做、两条路线的取舍、我们踩过的坑）
> 见 [STYLUS-RESEARCH.md](STYLUS-RESEARCH.md)。要动笔这一块先看那份。

## 瘦身：223.3 MB → 24.2 MB（2026-11-17 深夜）

先说结论：**「numpy / PIL 那套」只占 38MB，真正的胖子是 ffmpeg**——
BtbN 的 LGPL 共享版 9 个文件 152MB，光 `avcodec-63.dll` 就 88MB，
里面 99% 的编解码器我们一辈子用不到。

| 项 | 之前 | 现在 | 怎么省的 |
|---|---|---|---|
| ffmpeg | 152.1 MB（9 文件共享版） | **2.38 MB**（单文件静态） | 自己编，`--disable-everything` 只留 ddagrab + h264 硬编 |
| numpy + PIL + mss + websockets | 38.0 MB | 0 | 笔注入拆成 `pen_injector.py`，`server.py` 整块被 excludes 排掉 |
| libcrypto + _hashlib | 5.0 MB | 0 | 配对码不再用 `secrets.choice`（它把 hashlib 拖进来），改 `os.urandom` |
| 其他 | 28 MB | 22 MB | python311 / tcl+tk / wintab / unicodedata |
| **合计** | **223.3 MB** | **24.2 MB** | 983 个文件 |

### 代码侧改了什么

- `server.py` 的整段 Windows Ink 笔注入搬到 **`pen_injector.py`**（只依赖 ctypes）。
  `server.py` 里 `from pen_injector import *` 保住了老诊断脚本的 `from server import PenInjector`。
- `penpad_h264.py` 改成 `from pen_injector import PenInjector` —— 一行之差，
  打包时不再顺着 `server.py` 把 numpy/PIL/mss/websockets 全拖进来。
- `penpad_h264.load_token()` 用 `os.urandom` 取字符，不再 import `secrets`。
- `PenPad.spec`：`excludes` 里硬排 numpy/PIL/mss/websockets/server/asyncio/hashlib/ssl，
  并注释**为什么**——免得哪天有人随手 import 又把 38MB 背回来。

### ffmpeg 自编译（`vendor/ffmpeg-slim/`）

源码 FFmpeg 7.1.1 + MSYS2 mingw64 gcc 16.2.0。构建脚本：
[tools/ffbuild/build_ffmpeg_slim.sh](tools/ffbuild/build_ffmpeg_slim.sh)，
完整参数和许可说明写在 [vendor/ffmpeg-slim/BUILD.txt](vendor/ffmpeg-slim/BUILD.txt)。

**踩过的七个坑，一条一条记在这里：**

1. **MSYS2 安装器拒绝非 ASCII 路径**（我们项目在 `H:\编程区`），装到 `H:\msys64` 才行；
   而且它从命令行跑还会要求提权 → 改用官方 base tar.xz 手动解压。
2. **没有符号链接权限**（没开开发者模式、非管理员）时，pacman 解包**静默丢掉所有
   hardlink/symlink 条目**——`gcc.exe`、`ld.exe`、`make.exe`、`pkgconf.exe` 全都不见了，
   pacman 却报「已经是最新版本」。修法：从 `/var/cache/pacman/pkg/*.pkg.tar.zst`
   里读 `link to` 条目，用 `ln -f`（硬链接可创建）补回来，`make.exe` 从 `mingw32-make.exe` 拷。
3. **`--disable-autodetect` 会把 d3d11va / ffnvcodec / mediafoundation 一起关掉**，
   结果 nvenc、ddagrab、h264_mf 全部 `Disabled ... dependencies not satisfied`。
   组件裁剪用 `--disable-everything`，**别动 autodetect**。
4. **`--disable-avdevice` 会连带关掉 lavfi indev**（`-f lavfi -i ddagrab=...`），
   报错还很隐蔽（`Disabled lavfi_indev because` 后面是空字符串）。
5. **lavfi 输入产生的是 `wrapped_avframe` 包**，必须 `--enable-decoder=wrapped_avframe`，
   否则启动就 `Decoding requested, but no decoder found`。
6. **链接缺 `ff_aom_uninit_film_grain_params`**：`h2645_sei.o` 无条件调它，而这个 .o
   平时只在 HEVC_SEI/HEVC_DECODER 打开时才编。修法：`libavcodec/Makefile` 追加
   `OBJS += aom_film_grain.o`（纯链接补丁，不改行为）。
7. **`--extra-ldflags` 必须带 `-static`**：不带的话 exe 依赖 `libwinpthread-1.dll`，
   拷到没装 MSYS2 的机器上启动直接 `0xC000007B`。

### 行为验证

- 抓屏 + nvenc：用 slim 二进制跑原来那条完整命令，60 帧 3,000,005 字节（40M CBR 对得上）✓
- `encoder.py` 探测：nvenc 可用（用 slim 二进制测的）✓
- 包里只剩系统 DLL 依赖（KERNEL32/ole32/bcrypt…），没有 mingw 运行时 ✓
- 打出来的 `PenPad.exe` 起了 4 秒正常退出 ✓

### 两个已知缺口

- **qsv 没编进 slim 版**（要 libvpl + 多带一个 DLL）。Intel 核显用户会落到 `mf-hw`，
  而 `h264_mf` 的**探测**在本机（N 卡）本来就失败（`Error applying encoder options`）——
  这是瘦身之前就有的问题，不是这次弄坏的。要补就在 build_slim 里加 `--enable-libvpl`。
- **h264_mf 抓屏需要显式 `-vf hwdownload,format=bgra,format=nv12`**
  （7.1.1 的 mf 编码器不吃 d3d11 帧，自动转换在裁剪版里会失败）。
  已经写进 `encoder.py` 的 `_mf_args(capture=True)`，只对真实抓屏生效——
  探测那一路用的是 lavfi color（软件帧），带这个会报错，所以分开传参。

### 开发机上的残留

- `vendor/ffmpeg-lgpl/`（152MB 全量共享版）留着做对照，**不进货**（spec 只收 ffmpeg-slim）。
- `H:\msys64` 是这次的构建环境（约 1.5GB），以后要重编 ffmpeg 还用它；
  不打算再编就可以整个删掉。

## 界面 v2：重做启动器（2026-11-17 晚）

老窗（760×560 的黑框）换掉了，对应三条抱怨：**丑/挤、操作绕、状态不明**。

- **一个主按钮**：没跑时是「开始串流」，跑起来自己变成「停止服务」并转红。按 F5 也能切。
- **第一屏给结论**：状态灯（灰 / 黄 / 绿）+ 一行大字；右边直接摆帧率和延迟，
  不用再翻日志找 enc / lat 那两行。
- **指标从服务输出里抠**：enc 行 → 帧率 / 带宽 / 笔统计，lat 行 → 端到端中位延迟，
  tcp client 行 → 平板台数。解析有自检：`python test_ui_logic.py`（12 项全过）。
- **日志分级**：全部 / 警告 / 错误 三个筛选；颜色区分；清空 + Ctrl+L。
- **右下角一个槽位按钮**：平时是灰的「修复上网」；笔注入不可用（err=5）时
  变成「以管理员重启」，检测到 RNDIS 抢路由时才点亮「修复上网」。不再五个按钮糊一排。
- **副屏开关记得住**：落在 `%APPDATA%\PenPad\ui.json`，下次打开还是上次的样子。

实现上没引第三方 UI 库（CustomTkinter 要额外收 data 文件，打包会变脆）：
整块是 Canvas 自绘，圆角 / 按钮 / 状态灯都是画出来的，尺寸走一个全局 scale，
按屏幕高度钳制，125% / 150% 下不会顶到任务栏。

改界面时不用真起服务：

    python _ui_preview.py      # 喂假数据进「运行中」，6 秒后自己关

截图留档：[_ui_v2.png](_ui_v2.png)（未启动）· [_ui_live.png](_ui_live.png)（运行中）。

## 当前状态：V2 传输层已经打通（真机验证）

```
手机/平板 ──USB线── 开「USB共享网络」
        ↓
PC 多出一张 RNDIS 网卡（Win10/11 自动装驱动，实测小米无黄标）
        ↓
PC 每秒枚举网卡、朝各自的定向广播地址发 "PENPAD 1 <ip> <port>"
        ↓
App 收到广播 → 认出 rndis0 的网段 → 锁定 → TCP 连 8767
        ↓
H.264 100fps → MediaCodec 硬解 → SurfaceView 直出（按视频比例居中）
```

**实测数据：**
- 手机 ping PC 平均 **0.53ms**（真 USB 直连）
- 入站 TCP 没有被防火墙拦（Win10 默认对私有网络放行）
- 拔掉 `adb reverse` 之后照样出画面
- 编码 100fps / 4800 KB/s 稳定

**踩过的坑（别再踩）：**
1. **USB 共享网络的网段不是固定的 192.168.42.0/24**。小米实测是 `10.37.47.0/24`，所以广播目标必须枚举网卡现算，不能写死。
2. **`ffmpeg -encoders` 列出了 ≠ 能用**。没有 N 卡的机器照样列出 `h264_nvenc`。必须拿真数据跑一帧探测。
3. **`h264_mf -hw_encoding 1` 在 N 卡上不可用**——NVIDIA 没给 Media Foundation 注册 H.264 硬编 MFT。真正的兜底链是 `nvenc → amf → qsv → mf-hw → mf-sw`。
4. **`mf-sw` 软件编码 1080p 实测 304fps**，没独显的用户能跑，但 CPU 吃满。
5. **App 里 `_port_open()` 探活会被服务端当成真客户端**，每秒连一次 = 每秒触发推流 + 计数虚高。

## 现在做（按优先级）

- [x] **A. token 认证**：已做。协议是服务端先说 `PENAUTH`（非 USB 网段）
      或直接给 `PENP` 流头（USB / 回环）。App 读 4 字节判断走哪条。
      USB 用户零感知，WiFi 用户第一次输一次码（存 SharedPreferences）。
      配对码在 `token.txt`，也打在启动日志里。
      **验证过：错误码 → PENFAIL；正确码 → PENP；USB 免认证照常出画面。**
- [ ] **C. 黑屏提示**：已做（连不上显示三步排查清单，已用无障碍树验证）。
- [x] **P4. LGPL ffmpeg**：已做完，但**没有自己编译**——发现 BtbN/FFmpeg-Builds
      提供现成的 `win64-lgpl-shared` 构建，直接下载替换（78MB 压缩 / 152MB 解压）。
      实测 `configuration` 里没有 `--enable-gpl`、`libx264/libx265` 已禁用，
      而 `nvenc / amf / qsv / mf / d3d12va` 和 `ddagrab` 全在。
      **性能零损失**：100.0fps / 4882KB/s，和 GPL 版完全一致。
      许可证全文在 `vendor/ffmpeg-lgpl/LICENSE.txt`，
      分发清单在 [THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md)。
      另外注意：BtbN 的 LGPL 构建没有 `--enable-d3d11va`，但那只影响
      `-hwaccel d3d11va` 解码加速，`ddagrab` 抓屏不受影响（已实测）。
- [x] **E. RNDIS 抢默认路由**：已做。`detect_route_conflict()` 检测，
      GUI 加「修复上网」按钮（UAC 提权跑 netsh metric=9000）。
- [ ] 「收到 stream header 才算连上」：现在 TCP 连上（哪怕是 adb 转发端口）
      就显示「已连接，等画面…」，会闪一下。改成收到 PENP 头才切成功态。
- [ ] 倾斜：Windows Ink 那条路**一直是带 tiltX/tiltY 的**（server.py 注入时
      三个 mask 都设了），只有 Wintab/PSM 那条不带。产品文案要分软件写清楚。
- [x] **端到端延迟测量**：协议没动。服务端发每一帧时记下自己的墙钟时刻，
      平板每 30 帧回一条 `type 10`（buttons = 这一帧的 pts 毫秒），服务端收到
      回执时用自己的钟减发送时刻 = **单向延迟，不需要两台机器对表**（对表本身
      还要一次往返，反而更不准）。APK 已带回执并装到平板。
      跑法：源码起服务（`python penpad_h264.py`），日志里会出现
      `[lat] 端到端 X.Xms 中位 / X.Xms p95 / X.Xms 最大`。
      **数字还没测**——要先把老 PenPad 关掉腾出 8767 端口。

## 以后再说（有价值的想法，现在别动手）

### 渲染/传输层（游戏串流思路）

- **ffmpeg 直接输出 TCP**（`-f h264 tcp://`），砍掉"stdout → Python → socket"
  这一层，估计省 **5~8ms**。代价：平板端要自己解析 Annex-B 切帧。
  → 这是所有优化里性价比最高的一条，改动小、可回滚。

- **DXGI + NVENC 原生重写**：能再省 2~4ms，但要 C++/Rust 重写，1~2 周，
  而且要为 NVENC / AMF / oneVPL 各写一套后端。**不划算，除非要冲专业级。**

- **UDP + FEC**：TCP 丢包会卡（等重传），游戏串流都走 UDP + 前向纠错。
  注意：**`adb reverse` 只能转 TCP，转不了 UDP**——要走 UDP 就必须用
  USB 共享网络（现在已经是这条了，所以路是通的）。
  → 这是将来真正能拉开差距的地方，不是 DX，是传输协议。

- **动态码率**：画面不动就降码率，动起来就升。现在固定 40Mbps。

### 副屏（V2.2）—— 代码已接完，只差装一块虚拟屏

- 方案、装驱动、参数、验收清单全部搬到 [SECOND-SCREEN.md](SECOND-SCREEN.md)。
- 代码：新增 `displays.py`（枚举屏/改分辨率/摆位置/定位 ddagrab 序号），
  `penpad_h264.py` 加 `--display / --set-mode / --arrange`，
  GUI 加「副屏」开关。**默认行为不变**（不点就是抓主屏）。
- **之前「卡在 EV 证书 $300~500/年」的结论作废**：那个只对「自己写驱动」成立。
  现成的 Virtual Display Driver 由 SignPath Foundation 免费签名，
  `winget install --id=VirtualDrivers.Virtual-Display-Driver -e` 就装完，
  不用测试模式、不用关 Secure Boot。
- **真机验收已过（2026-11-17 21:31，驱动是本会话装的）**：

  | 项 | 结果 |
  |---|---|
  | 驱动安装 | VDD 25.7.23，SignPath 签名有效；走官方 silent-install 的路子（导证书 + nefconw install MttVDD.inf Root\MttVDD），**没重启**就出屏 |
  | 配置文件 | C:\VirtualDisplayDriver\vdd_settings.xml，1 块屏，1920x1200 / 2560x1600 各 60/90/100/120Hz |
  | 虚拟屏 | ROOT\DISPLAY\0000 → \\.\DISPLAY5；set_mode 设成 1920x1200@100，摆主屏右边 (1920,0) |
  | ddagrab 对号 | output_idx=1 → \\.\DISPLAY5（抓帧量尺寸实测对出来的） |
  | 流头 | PENP v1 1920x1200@100，和 16:10 的平板正好同比例 |
  | 画面 | verify_secondary.py --picture → 与主屏相关系数 **0.025 → PASS** |
  | 笔 | verify_secondary.py 九点：**误差 0px，按下 9 / 抬起 9 → PASS** |
  | 延迟 | [lat] 中位 16.1ms / p95 19.6ms |

- **「重新排列显示器 → 平板冻在最后一帧」已修（2026-11-17 21:52）**：

  | 现象 | 真正的原因 |
  |---|---|
  | 画面冻住、笔还通、TCP 还是 ESTABLISHED、日志只有 `0.0 fps` | 重排显示器让 DXGI 的 Output Duplication 收到 Access Lost，ddagrab 不会重建，ffmpeg 直接退出。服务进程活着、笔也活着，只是没人抓屏了 |
  | 连一句错误都没有 | ffmpeg 的 stderr 原来接的是 DEVNULL，原因一个字都没留下 |

  修法（`Capture` 重写成带看门狗的）：
  1. **看门狗**：每 0.4 秒看一眼——ffmpeg 进程没了，或者 4 秒没新帧 → 杀掉重开。
     只在一个客户端连着的时候动手（锁屏/断连时 DDA 本来就可能不吐帧，别空转）。
  2. **重抓时重新解析**：重排之后显示器位置和 DXGI 序号都可能变，
     所以每次都重跑 `build_resolver`（先按设备名找，没了再按 `--display` 兜底），
     不再沿用启动时算出来的 output_idx。
  3. **分辨率变了就让客户端重连**：`cap.epoch` 一变，服务端主动断开连接；
     平板重连后拿到新的 WxH + 新 SPS/PPS（MediaCodec 必须按新分辨率配）。
  4. **笔的映射矩形跟着更新**：`on_monitor` 回调把新坐标交给
     `injector.set_target_rect`，否则画面回来了笔却整体偏出去。
  5. **ffmpeg 的 stderr 进日志**（`[ffmpeg!]` 前缀），重抓时把最后 6 行再打一遍。
  6. 新客户端接入时手上若有 1 秒内的 IDR，直接先发它——不用干等下一个关键帧
     （原来是 1.2 秒黑屏）。
  7. `SO_REUSEADDR` 的坑：旧实例没关就再起一个，Windows 允许两个进程同时
     bind 8767，新连接落到谁那儿是掷骰子。`run_secondary.bat` 现在先调
     [kill_penpad.ps1](kill_penpad.ps1)，只杀命令行带 `penpad_h264.py` 的 python
     （千万别 `taskkill /im python.exe`，DSH 的记忆服务也是 python）。

  自测（不需要管理员、不占 8767）：
  - [test_capture_recover.py](test_capture_recover.py)：掐死 ffmpeg → 看门狗重抓 → 画面恢复 ✅
  - [test_stream_reconnect.py](test_stream_reconnect.py)：用 8768 验
    「重抓 → 踢客户端 → 重连拿新头 → 接着出帧」✅

- **不用管理员了（2026-11-17 22:00 实测，推翻旧结论）**：

  | 旧结论 | 实测 |
  |---|---|
  | 「笔注入必须管理员，否则 err=5」 | **错。** Medium 完整性、非管理员下，`CreateSyntheticPointerDevice` 和 `ChangeDisplaySettingsEx` 都正常（[probe_ctx.py](probe_ctx.py)、[probe_pen_inject.py](probe_pen_inject.py) 可复验） |
  | 那个 err=5 哪来的 | DSH 受限沙箱当时的令牌。换成普通用户进程就没了 |

  顺带挖到两个坑：
  1. **`.build-venvScriptspython.exe`（venvlauncher）拿不到桌面权限**：同一份脚本、同一个外壳里，
     venv 的 python / pythonw 建合成笔和改显示设置一律返回 5，系统装的 `Python311` 全 OK。
     所以启动器显式用系统的 pythonw（见 [run_penpad_hidden.ps1](run_penpad_hidden.ps1)）。
  2. **`.ps1` 要有 UTF-8 BOM**（PowerShell 5.1 按 ANSI 读中文会解析崩）；
     **`.bat` 要么纯 ASCII、要么存成 GBK**（cmd 按代码页读字节，UTF-8 中文会把 `rem` 行变成命令）。
     这次 [PenPad_restart.bat](PenPad_restart.bat) 就踩过一遍。

  现在的开机自启（不需要管理员、不弹 UAC）：
  ```
  HKCU\...\Run\PenPad
    → wscript start_silent.vbs            （无窗口）
    → powershell run_penpad_hidden.ps1    （先 kill 旧实例，再起新的）
    → pythonw penpad_h264.py --display virtual --set-mode 1920x1200@100 --arrange right
  ```
  - 日志：程序自己写 **penpad.log**（不再依赖启动脚本的 Tee，谁拉起来都有日志）
  - 想重启：双击 [PenPad_restart.bat](PenPad_restart.bat)（3 秒，不弹 UAC）
  - 试过但放弃的「自重启」：`os.execv` 在 pythonw 里会把自己弄死、新进程没起来；
    脱离启动器（DETACHED_PROCESS）同样活不下来。所以老老实实走 bat。

- **笔尖光圈可以关了（2026-11-17 22:11）**：画面右上角 48dp 的 ◎ / ○，点一下开/关，
  状态存在 SharedPreferences 的 `ink_overlay`，重启 App 也记得。
  - `InkOverlay` 加了总开关：关掉之后连 `invalidate()` 都不做（全屏 View，笔一动就重绘）。
  - 按钮**别贴边**：一开始放在离边 8dp，实测离边 14px 的点会被系统边缘手势吃掉，
    现在 20dp 边距 + 48dp 大小，5/5 次点击都命中。
  - 代价：光圈是 0 延迟的本地锚点，关掉之后笔尖的视觉会落后手约 19ms（PC 上的笔迹不受影响）。

- **还没做的：虚拟屏的自动建/删**（连着才出现、拔了消失）。但挖到一条真接口：
  驱动 DLL 里有命名管道 \\.\pipe\MTTVirtualDisplayPipe，另有一批官方社区脚本
  （toggle-VDD.ps1 / virtual-driver-manager.ps1，已下到 vdd-setup/scripts/）。
  下次要自动建删，优先试这条，不用自己写 IddCx。
- **一处待复查**：我用带边框的 Tk 画布、按 16ms 间隔喂事件时，笔迹偶发锯齿；
  同一套坐标改成 45ms 间隔就全直。官方九点脚本（无边框窗口）是干净通过的，
  所以「快速甩笔的真实笔迹质量」还得用真笔再画一次确认，别只信合成测试。
- 验收脚本已就位：[verify_secondary.py](verify_secondary.py)（双击版
  [verify_secondary.bat](verify_secondary.bat)）。
  - `--picture`：拿真实镜像验证过（相关系数 0.785 → 正确判 FAIL），
    装完驱动后应判 PASS；
  - `--dry-run`：窗口摆位已验证（SetWindowPos 铺满 1920x1080，零打扰）；
  - 笔的 9 点验收（含 n 字回归）**必须装完驱动才能跑**。
- **验收只能主人双击跑**：DSH 会话的受限令牌下 `CreateSyntheticPointerDevice`
  返回 5，笔注入不进来；PenPad 本体也得跑在正常登录会话里。
  所以「我验」= 我写脚本 + 我读结果，「点下去」这一步绕不过人。
- **n 字已解决**（2026-11-17 21:22 主人实测确认）。之前 20:47 那次
  `strokes_seen=1` 是对着还没重启的旧进程测的，那个结论作废——
  节流「只跳过 move」+ APK 侧「只丢 move」两条一起生效后，快速甩笔不再连斜线。

### 其他

- 倾斜补进 Wintab/PSM 协议：要改那个 MIT 的 DLL 和协议，风险高收益小。
- 上 Google Play：**别上**。自签分发反而能躲开 targetSdk 强制升级，
  也就躲开了 Android 17 的 Local Network Protection
  （`ACCESS_LOCAL_NETWORK` 那个雷：提前声明会把你白拿的局域网访问
  换成"默认拒绝"，所有 LAN 请求超时）。

## 商业判断（2026-11-17）

- 定位**不是**"远程串流软件"（打不过 ToDesk/Parsec/Sunshine），是
  **"免驱动的安卓数位屏"**。
- 市场空位：Windows + 免 adb + 压感 + 倾斜。SuperDisplay（$10 / 4.62★ / 2万评）
  占了全部格子，但它两个稳定差评点是「联网验证弹窗」和「驱动装不上」，
  正好是我们"绿色免安装"的长处。
- Linux 侧已有三个 MIT 项目证明链路成立（Drawing Tablet / UScreen / MoreSpace），
  Windows 空着是因为没人愿意啃 Windows Ink 注入和驱动适配——**这两块我们已经啃完一块**。
- 现实收入预期：卖几百份算成功，是回血 + 作品集，不是能养活人的生意。
  最大的成本不是开发，是售后邮件。

## 延迟 0.45 秒：抓屏队列积压（2026-11-18）

### 现象
平板上的时钟比电脑慢 **0.45 秒**（毫秒时钟 + 两边同时截图实测：451 / 464 ms，
改完客户端后仍有 368 / 405 ms）。但日志里 `[lat]` 一直是 19~20ms。

### 为什么日志看不出来
`[lat]` 量的是「服务端 sendall 那一刻 → 平板 releaseOutputBuffer」，中间漏了两段：
1. 帧在抓屏队列 `Capture.frame_q` 里排队的时间
2. 交给 SurfaceFlinger 之后到真正上屏的时间

### 根因
`frame_q` 原来只在**超过 30 帧**时清空重同步。编码器出帧比「发送 + 解码」能吃下的快
几个百分点（编码均值 96fps、抖动 57~134；解码约 98fps），每秒多出来的那几帧就变成
延迟存在队列里，稳定在几十帧 = **几百毫秒**。旧日志里出现过 25 次
`backlog, resync`，每次清空后平板要干等下一个 IDR（最多 1.2 秒），看着就是「卡一下」。

### 改了什么
- `penpad_h264.py`
  - `BACKLOG_MAX = 3`：队列超过 3 帧就**反压**——`_reader` 停下不读，ffmpeg 堵在管道上，
    ddagrab 拿不到消费者就丢旧帧、只留最新画面。延迟按在几十毫秒，代价是画面偶尔跳一下。
  - `[enc]` 行加 `队列 N 帧 / 停留 X ms`，以后一眼看出攒没攒。
- APK `DisplayActivity`
  - `releaseOutputBuffer(index, targetNs)` → `releaseOutputBuffer(index, true)`。
    按 pts 时间线排队的前提是「帧均匀到达」，实际是成串到的，队列只进不出。
    这一条只贡献了约 60ms，大头在抓屏队列。

### 切换方法
旧 exe 从桌面启动（Medium IL），当前 shell 是 Low IL 杀不掉，所以新包打在 `dist_new\`：
**双击 `switch_new.bat`** 一键停旧的、起新的。
切换后看 `[enc]` 行的「停留」是否 < 50ms，再重跑时钟实测。

### 教训
端到端延迟不能只信链路上某一个点自报的数字。这次 `[lat]` 20ms 和实测 450ms 差了 20 倍，
差的就是「没人量的那一段」。以后加任何队列，都要顺手把队列停留时间打出来。


### 实测结果（00:53，三处修复全上）

服务端日志：

```
[cfg] 队列上限 3 帧 · 读帧 read1 · 编码器 ffmpeg.exe
[enc] 100.5 fps, 4905 KB/s | 队列 0 帧 / 停留 0 ms
[lat] 端到端 17.0ms 中位 / 21.9ms p95
```

**队列稳定在 0 帧**——反压起作用了，编码器不再抢跑。

毫秒时钟实测（截屏开始时刻 vs 平板显示的时刻）：

| 轮次 | 截屏开始 | 平板显示 | 差 |
|---|---|---|---|
| 1 | 00:53:57.751 | 00:53:57.669 | **82 ms** |
| 2 | 00:53:58.973 | 00:53:58.900 | **73 ms** |
| 3 | 00:54:00.196 | 00:54:00.119 | **77 ms** |

对照修复前：451 / 464 ms（更早）、368 / 405 ms（只改客户端之后）。
**降了 5 倍多**，剩下的 ~80ms 里包含抓屏 + 编码 + USB + 解码 + 上屏，属于硬件成本。

### 一个副作用：笔注入

从 DSH 的 shell（Low IL）启动的实例，`CreateSyntheticPointerDevice` 照样报 **err=5**：

```
[inject] 笔注入不可用（画面照常）：CreateSyntheticPointerDevice 失败 5
```

**画面和延迟不受影响**，但笔要生效必须**从桌面右键「以管理员身份运行」**启动。
这条和修复无关，是这个 API 的权限要求。


## 80ms 剩下的钱花在哪（2026-11-18 凌晨，代码复查）

00:53 修完三处之后，毫秒时钟实测还剩 73~82ms，而 `[lat]` 只报 16ms。
差的 60ms 不在 bug 上，在四段没人量的地方。逐段查过代码，证据如下：

| # | 段 | 代码位置 | 实测/估算 | 能不能砍 |
|---|---|---|---|---|
| 1 | 桌面→DDA 抓到像素 | ddagrab（代码外） | 5~15ms | ❌ 虚拟屏要等 DWM 合成 |
| 2 | NVENC 编码 | `encoder.py` | 10~15ms | 小改（码控模式） |
| 3 | **等下一帧的 AUD** | `iter_aus()` | **10ms 固定** | ⚠️ 要改切帧协议，没动 |
| 4 | ffmpeg→管道 | `-f h264 -` | 0（动态）~ 十几帧（静止） | ✅ 这次改 |
| 5 | 管道→发送 | `read1` + 反压 | 已经 0~1ms | ✅ 上轮已修 |
| 6 | USB（现在走 adb reverse） | 127.0.0.1 | 1~3ms | 开 USB 共享网络能省一点 |
| 7 | 平板硬解 | `DisplayActivity` | 8ms | ❌ |
| 8 | 解码→上屏 | SurfaceFlinger vsync | 8~17ms | ✅ 这次请求 120Hz |

### 第 3 条要说清楚

`iter_aus()` 是按 AUD（每帧前的分隔符）切帧的。H.264 裸流没有长度前缀，
**必须看到下一帧的 AUD 才能确定这一帧结束**——所以「帧 N 编码完」到「帧 N 发出去」
天然隔一帧，100fps 下就是 10ms。这不是写错了，是 Annex-B 格式的代价。
真要消掉只能换传输格式（MPEG-TS / 长度前缀），平板端也得跟着改，这轮不动。

### 这次改的三处

1. `encoder.py`：nvenc 的 `-rc cbr` → **`-rc cbr_ld_hq`**（NVIDIA 给串流做的低延迟
   CBR，逐帧即时出，普通 cbr 会先攒几帧再平滑）。ffmpeg 本机实测这两个值都可用。
2. `penpad_h264.py`：输出加 **`-flush_packets 1 -avioflags direct`**。AVIO 默认攒
   32KB 再写，动态画面每帧 50KB 会自然溢出；**静止画面只剩 2KB/帧，要攒十几帧
   才吐一次**——你一动，先出来的是一串旧帧。这也解释了「停一会儿再动，第一下特别拖」。
3. `DisplayActivity.java`：`Surface.setFrameRate(120, FIXED_SOURCE)`（API 30+）。
   平板有 60/90/120 三档，App 不声明时 SF 会把 100fps 内容判成「够不上 120」落到
   90Hz——一个 vsync 11.1ms 对 8.3ms，每帧白丢 2.8ms，叠 2~3 层 buffer 就是 8~17ms。

### 怎么切

PC：`switch_v3.bat`（停旧的 → 起 `dist_v3\PenPad\PenPad.exe`）。
APK 已经重新编译（`android/PenPad.apk`，60.9 KB），装完重开一次 App。

### 还是那句话

剩下的 60ms 里只有 10ms 是我们代码能干净消掉的（AUD），其余是 DDA 合成、
NVENC 硬件管线、USB 传输、Android 显示管线的物理成本。**真要 20ms 以内只有一条路：
pc 显示器上看，平板当数位板**（那 19ms 的笔延迟就是全部）。


# 副屏（V2.2）：把平板变成 Windows 的第二块显示器

> 最后更新：2026-11-17 晚
>
> 状态：**代码已接进主程序，缺的只是一块虚拟屏**。装完驱动就能用。
> 之前「卡在 EV 证书」的结论**要改**——见下面「签名那件事」。

## 一、一句话原理

Windows 要让桌面「扩展」到平板上，系统里必须先有一块**显示器**。
平板跑的是我们的 App，不是显示器，所以中间得插一块**虚拟屏**（IddCx /
Indirect Display Driver）。链路就变成：

```
虚拟屏（2560x1600，Windows 以为是真的显示器）
        ↓ 桌面扩展到它
ddagrab 抓「这块屏」而不是主屏        ← --display / 副屏开关
        ↓
H.264 硬编 → TCP → 平板硬解 → 上屏
        ↓
平板上产生的笔事件 → 归一化坐标
        ↓ 映射到「虚拟屏在桌面里的那块矩形」
Windows Ink 注入 → 落到副屏上的窗口
```

和「镜像主屏」相比，只有三处不一样：

| | 镜像（原来的 PenPad） | 副屏（V2.2） |
|---|---|---|
| 抓哪块屏 | `output_idx=0`（主屏） | 虚拟屏对应的 `output_idx` |
| 笔落到哪 | 整个虚拟桌面 | 只映射到虚拟屏那块矩形 |
| 用户怎么用 | 平板 = 电脑屏幕的复制 | 平板 = 第二个桌面，窗口拖过去画 |

## 二、装驱动（一次性，两分钟）

```powershell
# 右键「使用 PowerShell 运行」
pwsh -ExecutionPolicy Bypass -File .\install_vdd.ps1
```

它等价于（手动就这一步）：

```powershell
winget install --id=VirtualDrivers.Virtual-Display-Driver -e
```

装完系统里就多一块显示器。用 `python displays.py` 能看到：

```
[0] \\.\DISPLAY1  Generic PnP Monitor      1920x1080@180 (0,0)   主屏
[1] \\.\DISPLAY2  MTT Virtual Display      2560x1600@60  (1920,0) 虚拟屏
```

### 实测记录（2026-11-17 21:25，这台机器）

- **没重启就生效了。** 驱动装完，虚拟屏立刻出现在桌面里（`\\.\DISPLAY5`，
  默认 1280x800@60，摆在主屏右边）。所以「装完必须重启」这条要降级成
  「一般不用；没出现再重启」。
- ddagrab 也立刻抓得到：`output_idx=0 → 1920x1080`、`output_idx=1 → 1280x800`。
  说明「输出序号」和「桌面显示器」的对号在真机上对得上。
- VDD 支持的尺寸/刷新率（`displays.supported_modes` 读出来的）：
  **1280x800 / 1920x1080 / 1920x1200 / 2560x1440 / 2560x1600，各 60/90/100/120Hz**。
  也就是说平板原生的 **2560x1600 是能直接给的**（60fps 更稳），
  1920x1200@100 也在列（画面比例同样是 16:10，平板不会出现黑边）。
- **注意 exe 版本**：`dist\PenPad\PenPad.exe` 是 20:47 打的，副屏功能 21:07
  才进源码 —— 那个 exe **不认 `--display`，也没有「副屏」开关**。
  测试期用 [run_secondary.bat](run_secondary.bat)（源码跑，会自动提权，
  日志同时写 `stream_secondary.log`）；要给别人的版本得先重打包。

### 签名那件事（之前的结论要改）

之前写的是「卡点是 $300~500/年的 EV 证书」。那句话**只对「我们自己写一个驱动」成立**。

现实是：用现成的 [Virtual Display Driver](https://github.com/VirtualDrivers/Virtual-Display-Driver)
根本不用碰签名——它的驱动代码签名由 **SignPath Foundation 免费提供**，
装机不需要测试模式、不需要关 Secure Boot、不需要改任何启动项。
**所以我们不背签名成本，也不碰用户的引导配置。**

（只有哪天要做「比微软官方的 IddCx 更底层的虚拟屏」才回到 EV 证书那条路，
现在没必要。）

## 三、怎么用

### 图形界面

PenPad 主界面 → 「显示」一行会显示 `主屏 1920x1080 · 虚拟屏 2560x1600`
→ 点「副屏：关」变「副屏：开」→ 启动。
没有虚拟屏时按钮会拒绝，并把安装命令打在日志里。

### 命令行

```powershell
python penpad_h264.py --list-displays          # 看有几块屏、ddagrab 序号
python penpad_h264.py --display auto           # 有虚拟屏就抓它（副屏）
python penpad_h264.py --display virtual        # 必须是虚拟屏，没有就报错
python penpad_h264.py --display 1              # 按列表序号
python penpad_h264.py --display "\\.\DISPLAY2"   # 按设备名
python penpad_h264.py --display auto --set-mode 1920x1200@100 --arrange right
python penpad_h264.py --no-pen-map             # 调试：笔满桌面跑
```

| 参数 | 作用 |
|---|---|
| `--display` | 抓哪块屏（默认主屏，行为不变） |
| `--set-mode WxH[@Hz]` | 把那块屏的分辨率/刷新率改掉（虚拟屏专用） |
| `--arrange right\|left` | 把副屏摆到主屏右边/左边 |
| `--fps` / `--bitrate` / `--keyint` | 覆盖 100fps / 40M / 120 |
| `--no-pen-map` | 不把笔限制到那块屏（只在排查时用） |

## 四、代码里改了什么

新增 [displays.py](displays.py)（**只有它碰 Windows 显示 API**）：

- `list_monitors()`：EnumDisplayMonitors + EnumDisplayDevices，拿到每块屏的
  设备名、型号、分辨率、**在虚拟桌面里的坐标**，并按型号/适配器名判断是不是虚拟屏
- `set_mode(device, w, h, hz)`：ChangeDisplaySettingsEx，给不支持的尺寸会自动
  退到最接近的受支持模式（虚拟屏只认它 EDID 里列的模式）
- `place_at` / `attach_right_of_primary`：改副屏在桌面里的位置
- `probe_dda_outputs()` / `map_outputs()`：把 ddagrab 的 `output_idx` 和
  Windows 的 `\\.\DISPLAYn` 对上（下面单独说）
- `enable_dpi_awareness()`：进程按物理像素工作

[penpad_h264.py](penpad_h264.py)：`Capture` 多了一个 `output_idx`；
`main()` 里选屏 → 改分辨率/摆位置 → 设笔的目标矩形 → 起抓屏；
流头的宽高改成跟被抓的那块屏一致（原来写死 1920x1080）。

[PenPad.pyw](PenPad.pyw)：状态栏多「显示」一行，工具条多「副屏」开关。

## 五、两个必须知道的坑

### 1. ddagrab 只能按序号选，不能按名字

ffmpeg 的 ddagrab 只有 `output_idx`，没有 `output_name`（看过 `-h filter=ddagrab`，
确实没有）。序号是 DXGI 枚举输出的顺序，和 `\\.\DISPLAYn` 没有官方映射。

所以 `map_outputs()` 是**实测**出来的：对每个 idx 真抓一帧，量出尺寸，再和
Windows 那边的分辨率对号。分辨率不同的两块屏一测就分得开；同分辨率的只能按
顺序猜（DXGI 顺序通常≈DISPLAYn，但不保证）。

**所以：PenPad 正在推流时不要去跑探测** —— DDA 不允许同一个输出被复制两次，
探测会失败（代码里会打 warning 然后按顺序兜底）。

### 2. 笔坐标：DPI 和负坐标

- 注入用的是**物理像素**。进程如果没声明 DPI 感知（python.exe 默认没有），
  有 125%/150% 缩放的机器上会整体偏一个系数。已在启动时声明
  `PER_MONITOR_AWARE_V2`。
- 副屏摆主屏左边时，桌面坐标是**负数**，映射公式不用特殊处理（`tx` 可以是负的），
  但 `place_at` 里别把它 clamp 到 0。
- 映射公式就一行：`x = tx + nx * (tw - 1)`，`tx/tw` 是那块屏在虚拟桌面里的矩形。
  `InjectSyntheticPointerInput` 收的是「桌面坐标」，不是「这块屏内部的坐标」——
  这是最容易写错的一步。

## 六、性能怎么配

虚拟屏的分辨率 = 编码分辨率 = 平板要解的分辨率。三个数一起变，不是独立的。

| 虚拟屏 | 帧率 | 码率 | 平板解码压力 | 适用 |
|---|---|---|---|---|
| 1920x1200 | 100 | 40M | 和现在一样 ✅ | **默认推荐** |
| 2560x1600 | 60 | 60M | 硬解上限附近，可能掉帧 | 要看字/画细节 |
| 2560x1600 | 100 | 80M | 大概率超解码能力 | 不建议 |

平板实测硬解 `c2.qti.avc.decoder` 上限约 112fps@1080p；2560x1600 是 1.98 倍像素，
按同一算力上限折算大约 55~60fps。所以「4K 屏 + 高刷」这套在 H.264 上到头了，
真要 2560x1600@120 只能等换传输/编码那一步（HEVC 或 AV1，另开一条线）。

## 七、已知限制（产品文案要提前说）

1. **创建/销毁显示器的瞬间主屏会黑一帧**，这是 Windows 重新枚举显示设备，谁都躲不掉。
2. **虚拟屏是常驻的**：平板拔了，系统里那块屏还在（等于多一块空桌面）。
   要彻底干净得在 VDD Control 里 uninstall 或者 disable 显示器。
   （VDD 目前只有 GUI，没有我们能调的 CLI/IPC —— 想让 PenPad 自动建/删，
   得自己去读它的驱动接口，那是下一步。）
3. **显卡驱动大版本更新前要先卸掉 VDD**，否则可能出现黑屏/显示器优先级乱掉
   （README 里作者自己写的坑，症状是开机黑屏，按 Win+P 能救回来）。
4. 虚拟屏只有 SDR 之外还有 HDR 选项，但 HDR 会让编码色彩参数不对，先别开。
5. 这是「扩展桌面」，不是「远程控制」——平板上的触摸只在笔注入这条路上，
   手指画的也是笔（我们没做「触摸面板」模式）。

## 八、验收清单

| 项 | 标准 |
|---|---|
| 虚拟屏出现 | 系统显示设置里多一块，`python displays.py` 能列出且标「虚拟屏」 |
| 抓到的是它 | 启动日志 `[display] 抓 \\.\DISPLAY2「MTT Virtual Display」…虚拟屏` |
| 画面 | 平板上看到的是**空白副桌面**，不是主屏的复制 |
| 笔位置 | 在平板的四个角各点一次，落点都在这块虚拟屏内（不跑到主屏） |
| 窗口拖过去 | 把一个画图窗口拖到屏幕 2，平板上点哪里画哪里 |
| 压力/倾斜 | 和镜像模式一致（这两项沿用原来的注入代码，没动） |
| 拔掉平板 | PenPad 停掉；系统里那块空屏还在（已知限制 2） |
| 换回镜像 | 副屏关掉 → 启动，和以前完全一样 |

### 怎么跑（不用靠眼睛）

`verify_secondary.py` 把上面「画面」和「笔位置」两条做成了可执行的判定，
双击 `verify_secondary.bat` 或单独跑：

```powershell
python verify_secondary.py --picture   # 画面：平板上是副桌面还是主屏的复制？
python verify_secondary.py             # 笔：3x3 九个点，落点误差、抬笔有没有丢
python verify_secondary.py --dry-run   # 摆位自检：不显示窗口，只验矩形对不对
```

- **--picture**：adb 抓一张平板截图，和主屏缩到 96x60 灰阶算相关系数。
  还在镜像 → ≥0.6 → FAIL。**这条已经拿真实镜像验证过**（当时 0.785，判 FAIL 正确）。
- **笔**：它自己铺一张无边框黑窗口在目标屏上，然后假装成平板连上 PenPad，
  按甩笔的节奏发 9 笔（up 紧贴最后一个 move，所以同时是 n 字的回归测试）。
  每笔必须严格收到 1 次按下 + 1 次抬起；落点误差 ≤3px 才算过。
  **它会顶掉平板的连接**，测完在 App 里重连一次。
- **--dry-run**：窗口用 SetWindowPos 摆到显示器矩形上再读回来核对，
  不显示窗口，零打扰。**已经在这台机器上验过**（1920x1080 正好铺满）。

两个必须知道的：
1. **这些脚本要你自己双击跑**。DSH 那种受限令牌下 `CreateSyntheticPointerDevice`
   返回 5，笔根本注入不进来 —— 不是脚本的问题，是令牌；
   PenPad 本体也必须跑在正常登录会话里（不是被沙箱拉起来的子进程）。
2. `--picture` 要求平板**正在**连着 PenPad（真 App），笔的验收则要求平板断开
   （同一个服务端只喂得动一个客户端）。

## 九、下一步

- **自动建/删虚拟屏**：理想是「平板连上 → 虚拟屏出现；断开 → 消失」。
  需要 VDD 的控制接口，或者我们自己接 IddCx（那时才回到签名那条路）。
- **按平板分辨率自动设虚拟屏尺寸**：现在要手动 `--set-mode`。
  真做的话需要 App 在握手时把自己的屏幕尺寸报上来（协议加 4 字节）。
- **触摸 ≠ 笔**：副屏上没有「手指当鼠标」的模式，平板上只想点点按钮的时候
  还是得用主屏。

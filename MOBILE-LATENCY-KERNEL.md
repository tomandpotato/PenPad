# 移动端延迟：内核级手段的边界与可行清单

> 调研报告 · 2026-11-19 · 针对 PenPad 安卓端（garnet / SM7435）
> 结论全部基于**本机实测**，未实测的显式标注「推测」。
> 相关：[STATE.md](STATE.md) · [LATENCY.md](LATENCY.md) · [latency/README.md](latency/README.md)

---

## 摘要：三条结论

1. **内核级能做，但本机几乎没有可挖的余量。** 解码线程已经是 `nice=-19`（应用能拿到的最高档），
   合成已经走 HWC 硬件直出（`composition type=DEVICE`）。这两段本来是内核级最想动的地方，**都已经是最优路径**。
2. **真正的问题不在内核，而在刷新率没人管。** App 一次都没调过 `Surface.setFrameRate()`，
   而系统开着 `DynFPS` + 内容检测 + 静止降频——面板可能在你不在意的时刻掉到 90 / 60 / 30Hz，
   那一帧就要多等 8.3 / 8.3 / 25ms。**这条不用 root，改一行。**
3. **要动内核就得解 BL。** `ro.build.type=user`、`ro.boot.flash.locked=1`。
   解完能拿到的第一部分（面板自刷新 / 常刷）估计 8~33ms，但**没有任何一项经本机验证**，
   而代价是清空数据 + 保修 + 可能的 PSR 节点根本不存在。

**建议：先做第 2 条，其余等相机定标有数了再谈。**

---

## 一、本机事实（实测）

### 1.1 设备

| 项 | 值 | 来源 |
|---|---|---|
| 型号 / 代号 | 2312DRA50C / garnet | `getprop ro.product.model` |
| SoC | SM7435（骁龙 7s Gen 2），board=parrot | `getprop ro.soc.model` |
| CPU | 8 核：cpu0-3 @1.9584GHz，cpu4-7 @2.4GHz | `cpuinfo_max_freq` |
| Android | 16 | `ro.build.version.release` |
| 构建类型 | **user** | `ro.build.type` |
| Bootloader | **locked**（flash.locked=1） | `ro.boot.flash.locked` |

### 1.2 显示

| 项 | 值 |
|---|---|
| 分辨率 | 1220 × 2712（AMOLED） |
| 支持刷新率 | 60.0 / 90.0 / 120.0 |
| 当前 | 120Hz |
| `appVsyncOff` | 1,000,000 ns（1ms） |
| `presentationDeadline` | **13.333ms @120Hz** / 16.667ms @60Hz |
| VRR | **不支持**（`vrrConfig=N/A`）——只能在 60/90/120 三档间跳 |

### 1.3 合成路径（`dumpsys SurfaceFlinger`）

```
Build configuration: [sf PRESENT_TIME_OFFSET=0 FORCE_HWC_FOR_RBG_TO_YUV=1
                     NUM_FRAMEBUFFER_SURFACE_BUFFERS=3]
Composition list (bottom to top)
      composition type=SOLID_COLOR (3)
      composition type=DEVICE (2)      ← 视频层走 HWC 硬件合成
```

**`DEVICE` 就是最理想的合成类型**——画面由显示控制器直接叠上去，不过 GPU。
内核级在这一段没有可挖的东西，除非去写 DRM/KMS 直扫（见 5.3）。

顺带两个观察：

- `NUM_FRAMEBUFFER_SURFACE_BUFFERS=3`：三缓冲。理论上是 +2 帧的排队余量，
  但实际深度取决于 MediaCodec 自己给的 buffer 数，**没量过，不下结论**。
- `HWC missed frame count: 298440`：这是开机以来的累计值，不能直接当"每秒丢帧"用。
  **要监测就前后两次相减**，别引用绝对值。

### 1.4 线程优先级（本机实测 `/proc/<tid>/stat` 第 19 字段）

| 线程 | nice | 结论 |
|---|---|---|
| `CodecLooper` ×3（解码回调） | **-19** | **已经是应用能拿到的最高档**，vendor 自己提上去了 |
| `RenderThread` | -10 | 系统抬高 |
| **`penpad-stream`（socket 收包）** | **0** | **唯一没人管的那一个** |

**这一条直接推翻了「提升解码线程优先级」这个常见建议：** 它已经是 -19 了，没得提。
真正能动的是 `penpad-stream`，但收益预期 <1ms 且只在尾巴上，见 5.2。

### 1.5 App 现状（代码级）

| 项 | 状态 | 位置 |
|---|---|---|
| `TCP_NODELAY` | ✅ 已开 | [DisplayActivity.java:782](android/src/com/penpad/app/DisplayActivity.java#L782) |
| 接收缓冲 | 用户态 `BufferedInputStream` 256KB | [DisplayActivity.java:791](android/src/com/penpad/app/DisplayActivity.java#L791) |
| `KEY_LOW_LATENCY=1` | ✅ | [DisplayActivity.java:1043](android/src/com/penpad/app/DisplayActivity.java#L1043) |
| `KEY_OPERATING_RATE=fps` | ✅ | [DisplayActivity.java:1050](android/src/com/penpad/app/DisplayActivity.java#L1050) |
| `KEY_PRIORITY=0` | ✅ | [DisplayActivity.java:1051](android/src/com/penpad/app/DisplayActivity.java#L1051) |
| `releaseOutputBuffer(index, true)` | ✅ 立即上屏 | [DisplayActivity.java:1100](android/src/com/penpad/app/DisplayActivity.java#L1100) |
| **`surface.setFrameRate()`** | ❌ **一次都没调** | — |
| **`preferredDisplayModeId`** | ❌ 没锁 | — |

---

## 二、内核在这条链上的边界

```
USB 线 ─→ USB 主机驱动 ─→ TCP 栈 ─→ 用户态 socket 读   ┃ 内核（亚毫秒）
   ─→ MediaCodec ─→ vendor 解码驱动(Venus) ─→ BufferQueue  ┃ 半个内核，没源码
   ─→ SurfaceFlinger ─→ HWC ─→ DRM/KMS ─→ 面板             ┃ 一半用户态
```

| 段 | 内核能改吗 | 本机现状 | 还有多少可挖 |
|---|---|---|---|
| 网络栈（收包） | ✅ | 收包线程 nice=0 | **<1ms** |
| 线程调度 | ✅ | 解码已 -19 | **≈0**（没得提了） |
| 解码器（Venus） | ❌ vendor 驱动 | 8~10ms/帧 | **0** |
| SurfaceFlinger 合成 | ❌ 用户态 | 已 DEVICE 直出 | **≈0**（已经是最好） |
| vsync 等待 | ⚠️ 一半 | 120Hz / 13.3ms 窗口 | **0~13.3ms 随机** ← 值钱 |
| 面板自刷新 / 动态刷新 | ✅ sysfs 节点 | DynFPS 开着 | **8~33ms** ← 但没验证 |

---

## 三、发现 A：刷新率没人管（最值钱的一条）

### 证据

```
ro.surface_flinger.use_content_detection_for_refresh_rate = true
idle_screen_refresh_rate_timeout = true
SurfaceFlinger: Mode:Video Primary:true DynFPS:true  FPS min:30 max:120 cur:120
```

四件事叠在一起：

1. SF **按内容判断**该用多少刷新率（内容检测）；
2. `DynFPS` 允许它在 30~120 之间动态跳；
3. 静止一段时间会**主动降频**（`idle_screen_refresh_rate_timeout`）；
4. **App 从来没告诉过系统「我在放 100fps 的视频」**（没调 `setFrameRate`）。

### 两个具体风险

**风险 1：停笔 → 降频 → 第一笔拖。**
画面静止两秒后系统可能降到 30Hz，那时下一帧要等 **33ms** 的 vsync。
这和已知的「停一会儿再动，第一下特别拖」是同一个体感，
而你之前用 `-flush_packets 1 -avioflags direct` 治的是 **AVIO 那一头**，显示这一头没人管过。

**风险 2：100fps 内容 + 120Hz 面板，节奏天然不匀。**
100 不是 120 的整数分之一——平均每帧要摊 **1.2 个 vsync**，
这 0.2 会在 5 帧里攒成一次"重复显示"或"跳过"。
这是**推测**，不是实测：它是「一顿一顿」的另一个候选来源，值得单独 A/B。

### 没能验证的部分（诚实标注）

本机第一次采样时 PenPad 正在推流（pid 23512），画面一直动，**6 秒间隔两次采样都还是 120Hz**，
所以「静止会不会降频」这次**没测到**。要测就照附录 A.3 关掉 App 再做。

### 修法（不用 root）

```java
// Surface 可用之后：明确告诉系统「我是 100fps 的固定源」
if (Build.VERSION.SDK_INT >= 30) {
    try {
        surface.setFrameRate(100f, Surface.FRAME_RATE_COMPATIBILITY_FIXED_SOURCE);
    } catch (Throwable ignored) { }
}
```

或者直接锁档（更硬）：

```java
// 120Hz 对应 modeId=2（见 dumpsys display 的 supportedModes）
getWindow().setAttributes(
    ((WindowManager.LayoutParams) /* attrs 副本 */ attrs) {{ preferredDisplayModeId = 2; }});
```

两者取其一即可，建议**先试 `setFrameRate`**（更礼貌，不阻止系统省电），
不行再上 `preferredDisplayModeId` 硬锁。

---

## 四、发现 B / C：解码与合成已经是最优（所以内核级没得做）

- **`CodecLooper` nice=-19**：解码回调线程已是最高优先级；而且回调跑在 CodecLooper 上，
  **不是主线程**（`dumpsys` 里能看到三个 `CodecLooper` 线程），UI 卡顿不会卡解码。
- **`composition type=DEVICE`**：HWC 硬件直出，不走 GPU。

这两条合起来的意思是：**「内核级优化解码 / 优化合成」这个方向本来就不存在**。
之前我口头说的「提解码线程优先级」是猜的，**现在实测有证据，收回。**

---

## 五、可行手段清单

### 5.1 不用 root（先做这些）

| # | 手段 | 改哪 | 估计收益 | 怎么验 |
|---|---|---|---|---|
| 1 | **锁 120Hz / `setFrameRate`** | Java，一行 | **0~33ms**（消掉降频那一下） | `dumpsys display` 看 mode 是否恒定 120 |
| 2 | `penpad-stream` 提到 `URGENT_DISPLAY`(-8) | Java，一行 | 尾巴 <1ms | p95 可能动，中位不会 |
| 3 | 收包 socket `setReceiveBufferSize` 收紧 | Java | 0.5~1ms（降缓冲深度） | `[lat]` 中位 |
| 4 | 编码帧率 A/B（100 vs 60） | PC 端 `--fps` | 不改中位，改**观感均匀度** | 人眼 + 抽帧数重复帧 |

> **第 3 条别做过头**：rcvbuf 收太小会掉吞吐，40Mbps 下 256KB 大约是 50ms 的缓冲量，
> 收到 32~64KB 是更合适的深度。**低于带宽×RTT 就要开始丢包了。**

### 5.2 要 root（后做，收益小、风险大）

| # | 手段 | 估计收益 | 前提 / 风险 |
|---|---|---|---|
| 5 | 关面板自刷新（PSR） | 8.3~33ms | 要找到 vendor sysfs 节点，**可能根本不存在** |
| 6 | 关 `DynFPS` / `idle_screen_refresh_rate_timeout` | 与 #1 重叠 | 改 SF 属性，可能影响功耗与其它 App |
| 7 | `SCHED_FIFO` + 绑大核（cpu4-7） | 1~3ms 尾巴 | 与 codec 的 -19 抢；收益未知 |

**注意：#5 和 #1 是同一个病**。如果 #1（锁 120Hz）已经消掉了降频，
PSR 还能不能省出 8ms 就变数很大了。**先做 #1 再判断要不要解 BL。**

### 5.3 不建议 / 做不到

| 手段 | 为什么放弃 |
|---|---|
| IRQ 亲和 / RPS / `SO_BUSY_POLL` | RNDIS 是软中断，驱动不支持 busy-poll；收益 <1ms |
| 自写 USB gadget（FunctionFS + WinUSB）替代 RNDIS | 两端驱动 + Windows 签名，周级工程量换 1~2ms |
| DRM/KMS 直扫绕开合成 | 需要厂商级内核补丁，不现实——而且合成**已经是 DEVICE 直出**了 |
| 改 Venus 解码驱动 | 没源码 |
| 押宝「内核一改就快 20ms」 | **没有证据支撑。** 本机三段最值钱的地方都已经最优，剩下的全在 vsync 和面板 |

---

## 六、诊断口径（很重要，别踩）

`[lat]` 日志量的是：

```
sendall() ──────────────→ releaseOutputBuffer() 返回
                         ↑ 到这里就截止
   之后：BufferQueue → SF 合成 → HWC → vsync → 面板 → 玻璃
```

**所以：**

| 改什么 | `[lat]` 会动吗 | 只能靠什么验 |
|---|---|---|
| 网络 / 收包 / 线程调度 | ✅ 会动 | `[lat]` 中位 / p95 |
| 刷新率 / 面板 / PSR / vsync | ❌ **一动不动** | **相机定标**（`latency/QUICKSTART.md`） |

这条能挡掉一大半「改完看着没变化，以为白干了」的自我怀疑。
现在 `[lat]` 的 24~26ms **不含** 合成与 vsync；对外宣称的总延迟仍然是相机定标那套 73~82ms。

---

## 七、建议顺序

1. **锁 120Hz / `setFrameRate`**（5.1 #1）—— 一行，先做；
   做完**关掉 App 静置 10 秒**再验一次 mode，确认「静止降频」真的被堵住了。
2. `penpad-stream` 提到 -8（5.1 #2）—— 一行，顺手。
3. **跑一次相机定标**（`latency/QUICKSTART.md`），把 vsync + 面板到底占多少毫秒量出来。
4. 有了 #3 的数，**再决定要不要解 BL** 去做 PSR（5.2 #5）。
5. 如果解了 —— 先找 `/sys/class/...` 里的 panel / psr 节点，**找不到就立刻收工**，
   别为一个不存在的节点继续折腾。

---

## 八、待验证（我没测的，别当结论用）

- [ ] 画面静止 10 秒后是否真的降到 90/60/30Hz（本次因 App 在推流，未测到）
- [ ] `setFrameRate` 之后 SF 是否真的钉在 120
- [ ] 100fps / 120Hz 的节奏不匀，肉眼能否分辨（A/B：编码 60 vs 100）
- [ ] `penpad-stream` 提优先级后 p95 是否真的降
- [ ] 本机是否存在 PSR / 常刷 sysfs 节点（需 root）
- [ ] 三缓冲实际深度（`NUM_FRAMEBUFFER_SURFACE_BUFFERS=3` 是分配上限，不是稳态深度）

---

## 附录 A：本次实测命令

### A.1 设备与显示

```bash
adb shell getprop ro.product.model
adb shell getprop ro.soc.model
adb shell getprop ro.board.platform
adb shell getprop ro.build.type
adb shell getprop ro.boot.flash.locked
adb shell dumpsys display | grep -E 'mActiveSfDisplayMode|supportedModes'
```

### A.2 合成与线程优先级

```bash
adb shell dumpsys SurfaceFlinger | grep -iE 'composition type|NUM_FRAMEBUFFER|missed frame'
PID=$(adb shell pidof com.penpad.app | tr -d '\r')
adb shell "for t in /proc/$PID/task/*; do printf '%s ' \$(basename \$t); cat \$t/comm; done"
adb shell cat /proc/<tid>/stat | awk '{print $19}'      # 第 19 字段 = nice
```

### A.3 静止降频怎么验（需要先停 App）

```bash
# 1. 停掉推流，让画面真的静止
adb shell am force-stop com.penpad.app
# 2. 静置 10 秒
sleep 10
# 3. 看当前模式
adb shell dumpsys display | grep -o 'mActiveSfDisplayMode=DisplayMode{[^}]*}'
# 4. 再点一下屏幕（产生一帧），立刻再读一次
adb shell input tap 600 1300
adb shell dumpsys display | grep -o 'mActiveSfDisplayMode=DisplayMode{[^}]*}'
```

如果第 3 步掉到 90/60、第 4 步又回 120，**风险 1 就坐实了**。

---

## 附录 B：建议的最小改动（未提交）

```java
// —— 改动 1：锁内容帧率（setSurface 之后）——
// DisplayActivity.setSurface(Surface s) 里，s != null 时：
if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
    try {
        s.setFrameRate(100f, Surface.FRAME_RATE_COMPATIBILITY_FIXED_SOURCE);
        Log.i(TAG, "surface.setFrameRate(100, FIXED_SOURCE)");
    } catch (Throwable e) {
        Log.w(TAG, "setFrameRate failed: " + e.getMessage());
    }
}

// —— 改动 2：收包线程优先级（streamThread.start() 之前 / 线程首行）——
Thread t = new Thread(this::connectLoop, "penpad-stream");
t.start();
// 在线程内部第一行：
//   android.os.Process.setThreadPriority(android.os.Process.THREAD_PRIORITY_URGENT_DISPLAY);
```

两处加起来不到 15 行，不动 PC 端，不改协议。

---

## 一句话

**这场的瓶颈不是内核，是没人告诉系统「我在放快到需要 120Hz 的东西」。**
先花十分钟把那行补上，再决定要不要为 8ms 去解 BL。

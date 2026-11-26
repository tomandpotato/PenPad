# PenPad 延迟：全部环节 + 解决方法（含出处）

> ⚠️ **口径提醒（2026-11-18 01:40 补）**：下面这个 34~46ms 是**按代码逐段估算**出来的，
> 不是实测。毫秒时钟实测是 **73~82ms**（NEXT.md 00:53 那节），两个数差 2 倍是因为
> 「抓屏相位 + DWM 合成 + AVIO/管道」这段没有监控点。
> **在相机定标跑完之前，不要单独引用任何一个数字。** 状态见 [STATE.md](STATE.md)。

> 结论先行：**现在真实的端到端约 34~46ms，不是日志里的 16.5ms。**（此为逐段估算值）
> 同类成熟产品的公开数字：scrcpy 官方宣称 **35~70ms**，kimera 宣称 **~35ms**。
> 也就是说，35ms 左右是这条路线的正常水平；要继续往下，只能逐段抠。

---

## 0. 先把计时口径钉死

| 计时器 | 起点 | 终点 | 值 |
|---|---|---|---|
| `[lat]`（日志） | `sendall` 之前（penpad_h264.py:863） | 平板 `releaseOutputBuffer` 后回执 | **16.5ms** |
| 真实端到端 | PC 屏幕出现新像素 | 平板玻璃上亮 | **约 34~46ms** |
| 差距来源 | 抓屏相位 + NVENC 编码 + AUD 切帧等待 | | **约 18~23ms，从未被测量** |

任何优化，先确认它落在哪一段。落在 `sendall` 之前的那一段，日志永远看不见。

---

## 1. 抓屏：ddagrab（DXGI Desktop Duplication）

**现状**：`ddagrab=output_idx=1:framerate=100`，实测出帧 88fps。

**已知成本**
- DDA 抓的是 **DWM 合成后**的画面。DWM 合成被推迟到 vsync，所以抓屏天然落后一帧。
  - 依据：WebRTC 源码注释「On Windows, DXGI can be slow ... because DWM composition is deferred to vsync」，<https://webrtc.googlesource.com/src/+/fc7f8509f2db6fb8f78782ee302c6cdb409ac153>
  - 旁证：ForceComposedFlip 项目说明「DXGI 与 WGC 都从 DWM 合成器取帧，只能看到通过合成的帧」，<https://github.com/fernandoenzo/ForceComposedFlip>
- `framerate=100` 是固定节拍轮询，平均白等 **5ms**，最坏 10ms。

**网上做法**

| 做法 | 出处 | 省 | 改动 | 风险 |
|---|---|---|---|---|
| **抓屏帧率 100 → 120**（与屏刷新率对齐） | Sunshine 抓屏节拍设计 | 1.5~2ms | 改 `FPS` 常量 | 低 |
| **Windows.Graphics.Capture 代替 DDA** | Magpie 官方文档明确「无特殊需求应使用 Graphics Capture，它提供最好的兼容性和流畅度」<https://github.com/SAOG0721/Magpie/blob/experimental/docs/捕获方式对比.md> | 不确定，需实测 | 重写 Capture 层 | 中 |
| **unpaced / DwmFlush 节奏控制** | Sunshine PR #1203「Add experimental unpaced and serial processing options」，`DwmFlush()` 等价于 WaitForVBlank | 0~8ms（去掉排队） | 需要原生代码 | 高 |

---

## 2. 编码：NVENC

**现状**：已拉满。`p4 / tune ll / zerolatency 1 / delay 0 / rc cbr_ld_hq / bufsize 1M / rc-lookahead 0 / bf 0`（[encoder.py](tablet-pad/encoder.py)）。

**网上做法**

| 做法 | 出处 | 省 | 改动 | 风险 |
|---|---|---|---|---|
| **NVIDIA 控制面板开 Fast Sync** | Sunshine 官方 Performance Tuning：「Enabling Fast Sync in Nvidia settings may help reduce latency」<https://docs.lizardbyte.dev/projects/sunshine/v2025.628.4510/md_docs_2performance__tuning.html> | **一帧**（120Hz 下约 8ms） | 驱动设置，0 行代码 | 低 |
| `-tune ll` → `-tune ull`（ultra low latency） | ffmpeg nvenc 选项 | 1~2ms | 改一个参数 | 低（画质略降） |
| 编码器换 HEVC / AV1 | 同码率画质更好，解码算子更重 | 不省延迟 | — | 不建议 |

**这条是性价比之王：改一个驱动开关，可能直接拿走 8ms。**

---

## 3. 打包：AUD 切帧（这是我们自己写的锅）

**现状**：[penpad_h264.py:329](tablet-pad/penpad_h264.py#L329)，每帧必须**等到下一帧的 AUD 到达**才能确认上一帧结束并 yield。

- 88fps 下 = **+11.4ms**；100fps 下 = **+10ms**。
- 发生在 `sent_at` 之前，`[lat]` 永远量不到。

**为什么 Sunshine 没有这个问题**：它直接用 libavcodec 拿 `AVPacket`，编码器吐包的瞬间就知道包边界，不需要从裸流里猜。

**解决方法**

| 做法 | 原理 | 省 | 改动 | 风险 |
|---|---|---|---|---|
| **A. PC 端不切帧，流式直发** | 读到多少字节发多少；平板喂 MediaCodec 前不用自己划帧（Annex-B 带 start code，解码器自己找） | **10~11.4ms** | PC 协议改「块长度+字节」，APK 改输入循环 | 中 |
| **B. 用 PyAV 替换 ffmpeg 命令行** | 直接拿 `AVPacket`，消灭管道边界问题，顺带省掉一次进程间拷贝 | 10~12ms | 重写 Capture 层 | 中高 |
| **C. 保持现状，只把帧率提到 120** | 帧间隔从 11.4ms 降到 8.3ms | 3ms | 一行常量 | 低 |

**A 是这条链上最大的一刀，也是唯一不需要买硬件的。**

---

## 4. 传输

**现状**：TCP，两端 `TCP_NODELAY` 都已开（penpad_h264.py:783、DisplayActivity.java:675）；USB RNDIS ping 0.53ms。

**网上做法**

| 做法 | 出处 | 省 | 结论 |
|---|---|---|---|
| UDP + FEC | Sunshine/Moonlight 的标准做法（RTP over UDP + 前向纠错） | USB 下 1~2ms | **不值得**：USB 共享网络丢包极低，TCP 重传不会触发；重写协议代价太大 |
| `adb reverse` → USB 共享网络 | 已经做了 | — | 已完成 |

**这一段已经到极限，别动。**

---

## 5. 解码：MediaCodec

**现状**：`KEY_LOW_LATENCY=1` + `KEY_OPERATING_RATE`，`releaseOutputBuffer(index, true)` 立即上屏（不按时间线排队，那个 0.45 秒的坑已经填了）。

**网上做法**

| 做法 | 出处 | 省 | 风险 |
|---|---|---|---|
| 换 `c2.qti.avc.decoder.low_latency` 变体 | 高通低延迟解码器 | 2~3ms | **中**：Android 16 上绿过屏，必须验颜色 |
| 直接喂流（配合方案 3-A） | 见上 | 免去平板端划帧 | 中 |
| 分辨率降一档（1920×1200 → 1600×1000） | scrcpy 官方建议「Reducing resolution may greatly improve performance」<https://github.com/Genymobile/scrcpy> | 2~3ms | 画质轻微插值 |

---

## 6. 上屏：Surface / vsync

**现状**：SurfaceView + `releaseOutputBuffer(true)` + `Surface.setFrameRate(120, FIXED_SOURCE)`。

**问题**：流 100fps（10ms/帧）vs 屏 120Hz（8.33ms/vsync）**不同步**，有的帧立刻上屏，有的要等一个甚至两个 vsync。

| 做法 | 省 | 改动 | 风险 |
|---|---|---|---|
| **流帧率对齐 120fps** | 2~4ms | 常量 + 解码器上限（当前 112fps，需配合 low_latency 变体） | 中 |
| 120 不行就试试 60fps | 反而更差（16.7ms 一帧） | — | 不要 |

---

## 7. 整体换方案（如果逐段优化不值得）

| 方案 | 延迟 | 压感笔 | 结论 |
|---|---|---|---|
| **SuperDisplay**（商业，几十块） | 与自研同档 | ✅ | 要省事就买它，不要自己造 |
| **Sunshine + Moonlight** | 20~40ms | ❌ **不传压感笔**，只传键鼠/手柄 | 不适合数位屏 |
| **scrcpy** | 35~70ms（官方） | ❌ 方向相反 | 只能作参考基线 |
| **kimera** | ~35ms（官方宣称） | ❌ | 只能作参考基线 |

**结论**：压感笔这一条把我们锁死在自研上，抄不了现成的。

---

## 8. 组合与目标

| 阶段 | 措施 | 预计总延迟 |
|---|---|---|
| 现在 | — | **34~46ms** |
| 第一步 | Fast Sync（驱动） + 抓屏 120 | 26~38ms |
| 第二步 | + 方案 3-A（消灭 AUD 一帧） | **15~27ms** |
| 第三步 | + low_latency 解码 + 帧率 120 对齐 | **12~22ms** |

**要到 20ms 以内，第 3 节（AUD）必须做。不做，前面所有优化加起来也进不去。**

---

## 9. 落地顺序（按性价比）

1. **NVIDIA Fast Sync** —— 0 行代码，可能 8ms
2. **抓屏帧率 120** —— 1 行，1.5ms
3. **AUD 流式直发** —— 最大一刀，10~11ms，要改两端
4. low_latency 解码变体 —— 2~3ms，有绿屏风险
5. 分辨率降档 —— 最后手段

---

## 10. 笔是独立链路：能直接消灭「飘」的那一刀

**代码事实**：笔上行与画面下行虽然共用一条 TCP，但逻辑上完全独立，两端都是非阻塞队列（`outbox` / `freeInputs`）。

| 方向 | 内容 | 延迟 |
|---|---|---|
| **上行（笔）** | 平板触摸 → `sendInput` → TCP → PC `InjectSyntheticPointerInput` | **1~3ms** |
| **下行（画面）** | PC 屏幕 → 抓屏 → 编码 → AUD 等待 → 传输 → 解码 → 上屏 | **34~46ms** |

**用户看到的「跟手感」= 上行 + 下行，串联。** 笔再快，也救不了画面这 40ms。

### 现在已有的缓解：InkOverlay（只是光圈）

[InkOverlay.java](tablet-pad/android/src/com/penpad/app/InkOverlay.java) 的注释写得很准：

> 笔事件 1~3ms 就到 PC 了，但画面绕一圈回来要 25~50ms……差多少还忽大忽小——数位屏最难忍的不是「卡」，是「飘」。

但它只画一个**光圈 + 圆点**标出笔尖位置，**没有画线**。所以你看到的是：光圈 0 延迟在跑，线在后面 40ms 追。这就是「飘」的来源。

### 建议的升级：本地墨迹预测

| 做法 | 效果 | 风险 |
|---|---|---|
| **InkOverlay 从「光圈」升级成「本地墨迹」**：按当前画笔颜色/粗细在本地描一段线，PC 真实画面到达后淡出/擦除本地线 | **跟手感接近 0**，不依赖降低链路延迟 | 预测线与真实线可能有偏差（重影、颜色/粗细对不上） |

业界同类做法：iPad 的 Pencil 预测笔迹、三星 S Pen 的低延迟绘制层，都是这个思路——**先让眼睛立刻看到回应，再等真实画面追上**。

**这条不砍任何延迟，但直接改善体感。而且完全在我们自己的代码里，不依赖驱动、不依赖解码器。**

### 优先级建议

| 顺位 | 事项 | 理由 |
|---|---|---|
| 1 | Fast Sync（驱动） | 0 行代码 |
| 2 | **本地墨迹预测** | 不砍延迟也能让「飘」消失，感知收益最大 |
| 3 | AUD 流式直发 | 真延迟最大一刀，10~11ms |
| 4 | 抓屏/解码/分辨率微调 | 各 1~3ms |

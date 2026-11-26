# 笔输入方案调研（2026-11-17）

Windows 上「把触摸笔事件注入系统」到底有几种做法，各家产品怎么做的，我们踩过什么坑。
以后要动笔这一块，先看这份，别重新查一遍。

## 一、各家方案总表

| 方案 | 笔怎么进 Windows | 要驱动 | 门槛 |
|---|---|---|---|
| **高漫 / XP-Pen / 绘王** | 真 USB HID 设备 | 要 | 厂商驱动，已签名 |
| **三星 Galaxy Tab** | **没有「当 Windows 数位屏」这个产品** | — | Second Screen 只是无线投屏 |
| **Astropad**（iPad 当数位屏） | 装桌面端 | 要 | **只能镜像，不能扩展显示** |
| **Duet Display** | 装桌面端 | 要 | 压感/倾斜/悬停要 **Pro 订阅** |
| **SuperDisplay** | 官网下载 Windows driver | 要 | 一次性买断 |
| **OpenTabletDriver**（42k★） | Windows Ink 输出模式要 **VMulti** | 要 | 不装只有光标没压感 |
| **VMulti**（djpnewton） | 虚拟 HID 内核驱动 | 要 | **测试模式 + 自签名** |
| **VHF + HIDInjector**（微软官方） | 虚拟 HID（KMDF 源驱动） | 要 | 必须签名；自定义报告描述符有已知问题 |
| **Weylus** | SendInput | 不要 | **没压感，只有鼠标** |
| **我们** | `InjectSyntheticPointerInput` | 不要 | 有 n 字缺陷（见下） |

**结论：除了功能残缺的 Weylus，所有能画出带压感线条的方案都装了驱动。**

## 二、驱动这条路比想象中难

- **VMulti**：`xaviersykora/vmulti-win11` 明确要求 `bcdedit /set testsigning on` + 自签名证书。
  代价是桌面右下角永久水印、每次开机提示、系统安全等级下降。**不能卖给普通用户。**
- **VHF**：微软官方框架（`Vhf.sys` 作为下层过滤驱动），是正解，但同样必须签名。
  微软的 `HIDInjector` 示例还有已知问题：自定义 HID 报告描述符可能不被系统识别（ms-iot/samples#523）。
- **想免签名**：只有买 EV 证书做 attestation signing（约 $300~500/年），和虚拟显示器驱动是同一笔成本。

## 三、两条路线的真实差距

| | 免驱动注入（我们） | 虚拟 HID 驱动（VMulti/VHF） |
|---|---|---|
| 压感上限 | **1024** | **8192** |
| 悬停状态 | 靠 flags 手工拼，容易错 | HID 原生，系统自己管 |
| 稳定性 | 有 n 字这类缺陷 | 好 |
| 抗作弊 | 可能被拦 | 内核级，不拦 |
| 用户要做什么 | 装个 App | 开测试模式 / 厂商买签名 |
| 分发成本 | 0 | 证书 + 维护 |

**「免驱动」和「完美笔输入」在 Windows 上不可兼得。** 商业产品是用钱填这个坑的
（SuperDisplay 买签名、Duet 收订阅费），我们是打算用工程填。

## 四、`InjectSyntheticPointerInput` 的正确用法

这是我们在自己这条路上唯一的标准答案来源：
[trycua/cua 的 Rust 实现](https://github.com/trycua/cua/blob/3ed0a914c77d97cecd46fe2b923c97fd35b10b9d/libs/cua-driver/rust/crates/platform-windows/src/input/inject.rs)

```rust
down = POINTER_FLAG_DOWN | POINTER_FLAG_INRANGE | POINTER_FLAG_INCONTACT
move = POINTER_FLAG_UPDATE | POINTER_FLAG_INRANGE | POINTER_FLAG_INCONTACT
up   = POINTER_FLAG_UP          // 只这一个，别的不带
```

### 踩过的坑

1. **`up` 带太多标志**：曾经是 `INRANGE | PRIMARY | UPDATE | UP`。
   Windows 会把它当成「一次更新」而不是「抬起」，笔一直按着不放 ——
   上一笔的终点被直接连到下一笔的起点，快速画一排竖线就成了锯齿状的「n」。
2. **`POINTER_FLAG_PRIMARY` 全程不该带**。标准用法里根本没有这个标志。
3. **`historyCount` 必须是 0**。`InjectSyntheticPointerInput` 不支持历史点，
   设成 1 会让系统去读结构体后面的内存当成一个额外坐标，每笔掺一个垃圾点。
4. **`PF_CANCELED` 是 `0x00008000`**，不是 `0x00080000`（后者是 `POINTER_FLAG_WHEEL`）。

## 五、采集端：Android 官方的掌拒规则

Windows 侧的注入修完还可能画得乱，因为**发出去的坐标流本身就是脏的**。
Android 官方对掌拒有明确规定，见
[拒绝触控笔手掌轻触](https://developer.android.com/develop/adaptive-apps/cookbook/stylus-palm-rejection)：

> - **单指针事件**：检查 `ACTION_CANCEL`。**Android 13+ 还要检查 `FLAG_CANCELED`**
> - **多指针事件**：Android 13+ 检查 `ACTION_POINTER_UP` + `FLAG_CANCELED`
> - 忽略带这些标记的事件

另外 AOSP 里有专门的 `TOOL_TYPE_PALM = 5`（**不在公开 SDK 里，要自己定义常量**）。

### 我们原来错在三个地方

| 问题 | 后果 |
|---|---|
| 只查 `getToolType(0)` | 手掌先落下时笔是 pointer 1，**真笔被当成手指整个丢掉** |
| 不处理 `ACTION_POINTER_DOWN/UP` | 笔在手掌之后落下时发的是 POINTER_DOWN，**笔的落笔/抬笔根本没进来** |
| 不看 `FLAG_CANCELED` | 系统判定的手掌取消信号，照样往 PC 发 |

还有一个隐蔽的：非笔事件原来只做 `pressure = 0` 然后**照发**，
于是手掌的 down/move/up 混进真笔的坐标流里——Windows 收到的是
「笔在画、突然跳到手掌位置、又跳回来」，画出来全是乱连线。
`pen_trace.log` 里的证据：有整笔 `pressure=0.00` 的"笔"，真笔压不出 0。

### 正确写法要点

1. 先查 `(e.getFlags() & FLAG_CANCELED) != 0` → 整条丢弃
2. 遍历所有 pointer 找 `TOOL_TYPE_STYLUS`/`ERASER`，遇到 `TOOL_TYPE_PALM` 直接丢
3. `ACTION_POINTER_DOWN/UP` 用 `getActionIndex()` 判断触发的是不是笔
4. 坐标用 `getX(penIndex)`，**不能用 `getRawX()`**（它只返回 pointer 0 的位置，多指时会把笔算到手指上）
   换算技巧：`getRawX() + (getX(penIndex) - getX())`，偏移与坐标系无关

## 六、`InjectSyntheticPointerInput` 的速率限制（2026-11-17 实测）

**微软文档没写，但这是「n 字」的真正根因。**

这台机器上穷举了 11 种 flags 组合 + 6 档调用间隔，结论：

### 两次调用间隔必须 ≥ 约 16ms

| 间隔 | 5 个 move 里成功几个 | up |
|---|---|---|
| 0ms | **0/5** | FAIL |
| 5ms | **2/5** | FAIL |
| 10ms | 3/5 | OK |
| **16ms** | **5/5** | **OK** |
| 25ms | 5/5 | OK |
| 40ms | 5/5 | OK |

**16ms ≈ 62.5Hz**，正好是 60fps 的节奏。超过这个频率，Windows 直接返回
`ERROR_INVALID_PARAMETER(87)`，不是排队，是**拒收**。

平板快速甩笔时每秒发上百个事件，背靠背塞进去 → 70% 被拒 → 画出来只剩
稀疏几个点连成直线，就是那个「n」。

### 修复方式：限速必须放在**平板端**

**踩过的两个坑：**

1. **在 PC 端 sleep 等够 16ms** → 阻塞输入线程 → 平板还在按 100Hz 发 →
   `outbox` 积压满 → 平板按「保 down/up、丢 move」的规则把笔迹抽干 →
   **只剩两个端点，一笔都画不出来**（用户侧现象：笔完全不能用）。

2. **在 PC 端丢弃多余的 move** → 直接丢 72% 的点 → 笔迹断掉，同样画不出线。

**正确做法：在平板端 `DisplayActivity.sendInput()` 里对 move 限速到 62.5Hz。**

```java
if (type == 2) {                       // move
    long now = System.nanoTime();
    if (now - lastMoveNanos < 15_500_000L) return;   // 太密，合并掉
    lastMoveNanos = now;
} else {                               // down/up/cancel 立即发
    lastMoveNanos = System.nanoTime();
}
```

PC 端只保留一个纯防御性的跳过（正常不会触发）。**不阻塞、不积压。**

### 端到端验证（2026-11-17 20:35）

用模拟客户端按 60Hz 连发三笔，共 51 个事件：

```
笔: 收到 34 成功 34 失败 0
笔: 收到 17 成功 17 失败 0
```

画图上画出**三条互不相连的独立线**，没有任何连线。注入链路通了。

### flags 的修正结论

之前穷举时（**没有节流**）所有带 `INRANGE`/`INCONTACT` 的组合都返回 87，
我据此误判成「只有纯 UPDATE 合法」——**错了**。加上 16ms 节流后重测：

| flags | 结果 |
|---|---|
| 纯 `UPDATE` | 3/3 通过，但**窗口不画线**（被当成未接触的移动） |
| `INRANGE\|UPDATE` | 3/3 通过 |
| `INRANGE\|INCONTACT\|UPDATE` | 3/3 通过 ✓ （语义正确，就该用这个） |

**必须是完整语义。** 纯 `UPDATE` 会让事件「收下但不生效」。

## 七、小米笔的两个额外特性（来自 Krita 的 workaround）

Krita 的 [MR #2597](https://invent.kde.org/graphics/krita/-/merge_requests/2597/diffs)
给小米设备加过三条适配：

1. **忽略历史移动事件**："Ignore historic tablet motion events, because they are badly
   interpolated, jaggy garbage." → 所以我们 App 里不再补发 `getHistoricalX/Y`。
2. 小米笔的侧键会莫名发出 PageUp/PageDown 键码。
3. **小米笔几乎压不到最大压力**，要用更陡的压力曲线。实测我们的数据最大只到 0.26，
   从没接近 1.0。**这条还没动**，等用户觉得"压感不够有劲"时再调。

## 七、n 字的真正根因（2026-11-17 20:47 端到端复现）

前一版把锅甩给了「注入速率」，修完速率以后 n 字还在。用
`verify_pen.py`（全屏置顶画布 + 模拟平板事件流 + 截图）一次就抓到了：

```
sent 5 strokes
strokes_seen=1 events=32
```

发了 5 笔，画布只收到 **1 次落笔**。截图里就是那个锯齿：
第一笔到底 → 斜线连到第二笔顶部 → 下来 → 再连上去。

### 根因

PC 端 `PenInjector.send()` 的节流对**所有**事件生效：

```python
if (now - self._last_send_t) < 0.0155:
    return True      # ← 连 up/down 都这么处理
```

平板端的 `up` 是**立即发**的（只有 move 被限速），所以它距最后一个 move
永远是 0ms，必然低于 15.5ms —— **每一笔的 up 都被吞掉，还返回 True、
计入「成功」**。日志上完全看不出来。

Windows 认为笔一直按着，下一笔的 down 被拒（不能重复按下），
move 的轨迹从上一笔终点直接连到下一笔起点 = n。

### 为什么之前 60Hz 模拟测试「通过」了

模拟客户端每笔之间 `sleep(0.15)`，up 距最后一个 move 正好 15.5ms，
卡在阈值上没触发。**测试的节奏比真实甩笔温柔**，所以没暴露。

### 修复

- PC 端节流**只跳过 move**；down/up/cancel 距离太近时 `sleep` 等够间隔再发
  （每笔最多 15.5ms），绝不跳过。
- 日志增加「跳过move」计数，让本地合并可见；「少注入」必须恒为 0。

### 同时修掉的两个采集端隐患

1. `onTouchEvent` 里原来「任何一个 pointer 是 PALM 就丢弃整条事件」。
   笔和手掌同时压屏时，一条含手掌的 MOVE 会吞掉真笔的整段轨迹。
   改成只挑笔的 pointer，手掌触发的 POINTER_DOWN/UP 由 actionIndex 挡。
2. `outbox` 满时原来无脑 `poll()` 队头，可能把这一笔的 down 丢掉。
   改成只丢 move，状态事件一个不丢。

## 八、当前决定

**先留在免驱动这条路**，因为「装完就能用」是核心差异化卖点。
如果 flags 修完 n 字仍然存在，再考虑把 VMulti 做成**可选高级模式**（明确提示要开测试模式）。

# 延迟怎么验（重做版）

> 结论先说：[lat] 那条 16.5ms 不是错，是**只量了最后一段**。
> 这份东西做的是「把整条链拆成可量的几段，再用相机二次核对」，
> 不是再把一个数往下压。

---

## 一、现有数字到底量了什么

代码位置：`penpad_h264.py:716-720`、`:1388-1398`

    t_send ──发送这一帧──▶ 平板解码、releaseOutputBuffer 交给 Surface ──▶ [lat] 统计到这里

注释里写得很清楚：**「不含 Surface 到玻璃的物理刷新」**。所以 16.5ms 是
「发出之后 → 交给屏幕之前」，不是眼睛看到的时间。

它前面还压着三段，同样的注释在 `:225`、`:455`、`:724` 都点了名：

| 段 | 位置 | 现在有没有数 |
|---|---|---|
| ddagrab 抓屏 + 进队列 | sent_at 之前 | 只有 `q_dwell`（队列停留，平均） |
| NVENC 编码 | sent_at 之前 | **没有单独计时** |
| AVIO 攒包 | sent_at 之前 | 已用 `-flush_packets 1 -avioflags direct` 干掉，但没有数字证明 |
| 发送 → 交给 Surface | **[lat]** | 有，16.5 中位 |
| 合成 + 扫描 + 面板 | 之后 | **软件层面量不到** |

另外还有一条完全在画面链路之外的：**笔 → PC**（注入到 `mousedown` 的那一截），
现在 `笔: 收到 N 成功 N 失败 0` 只数成败，不数时间。

---

## 二、方案分四层，从便宜到贵

### 层 1 · 软件闭环（今晚就能做，不改架构）

目标：让每一帧带一条**完整时间线**回来，而不是只有一个差值。

做法（改 PenPad 内部，不改协议）：

1. 抓屏那一刻给帧打 `t_grab`（time_ns）。
2. 编码器把这块字节交出来时打 `t_enc`。
3. 现有的 `t_send`。
4. 平板回执里除了 pts，再回 `t_dec`（解码完）和 `t_surf`（releaseOutputBuffer）。
5. 服务端算四个差值，按分钟打一行：

    [lat] grab→enc 4.1 | enc→send 1.2 | send→dec 9.8 | dec→surf 3.4 | 合计 18.5 (p50)
          缺：Surface→玻璃（量不到，交给层 3）

判读：只要 `dec→surf` 稳定，说明平板没在等 vsync；它一涨就是 `releaseOutputBuffer`
之后被 SurfaceFlinger 排队了（这时去对帧率，别乱改编码参数）。

### 层 2 · 无相机探针（半天，可选）

思路来自 [linckosz/moonlight-web 的 glass-to-glass 文档](https://github.com/linckosz/moonlight-web/blob/master/docs/design/glass-to-glass.md)
里的「方法 C」：主机那边用**操作系统窗口**（不是往纹理里画）在点击时闪一条
三色带，这样它不进入 capture→encode 管线，不污染被测对象；客户端每帧采样
自己被显示的像素，第一次读到三色 = 这一帧到了屏幕。

落到 PenPad：

- 主机：`latency/flag_page.html`（已经写好了，见下）全屏放在被采集的那块屏上。
  它用 `mousedown` 触发，笔注入的正是鼠标事件，所以**笔点一下就能触发**。
- 平板：`SurfaceView` 上做 `PixelCopy`（API 26+），每帧采 3 个像素。
  代价：Java 改一小段；`PixelCopy` 本身异步，会引入约 1 帧的不确定，
  所以它给的是「上界」，不是精确值。
- 好处：不用相机、不用人眼，能连续跑 100 次自动出 p50/p90。

### 层 3 · 相机定标（10 分钟，但它才是真数）

这是唯一能量到「玻璃」的办法，也是上面文档开头那句：软件时间戳到
draw() 就停了，合成器、扫描、面板都在后面。

1. 主机全屏打开 `latency/flag_page.html`（大号毫秒时钟 + 触发闪带）。
2. 平板放旁边，同时进画面。
3. 手机开 240fps 慢动作（iPhone：设置→相机→慢动作 1080p 240），拍 10 秒，
   期间点 8~10 次。
4. 分析：

    python latency/g2g_probe.py --dump 60                      # 先导一帧，量两个屏幕的坐标
    python latency/g2g_probe.py --video clip.mp4 --fps 240 \
        --host 0,0,1920,700 --client 0,900,1920,700 --csv run1.csv

它自己找闪光、自己配对、出中位/p90/最大。**已经自检过**：
`--selftest` 造一段「平板比主机晚 15 帧」的假视频，量出来 62.50ms
（=15/240），标称值一致。

精度：一帧 = **4.17ms**，这是量化误差；再往下要靠层 4。

### 层 4 · 硬件（可选，别现在买）

- [Reemote/glass-to-glass-latency-meter](https://github.com/Reemote/glass-to-glass-latency-meter)：LED + 光敏三极管 + Arduino，直接读两个光信号的时间差，±0.1ms 量级。适合做 A/B（对帧率前后各测一次），不适合日常。
- Android 官方 [WALT Latency Timer](https://android.googlesource.com/platform/external/walt)：测 tap→显示，需要一块 Arduino 和光敏元件，几十块，量的是**笔的延迟**——这条正好是我们现在完全没数的。

---

## 三、怎么判「验过了」

三个数摆在一起，误差在一帧以内（平板 120Hz → 8.3ms）才算讲得清：

| 来源 | 数 |
|---|---|
| 层 1 合计（grab→surf） | A |
| 层 3 相机（glass→glass） | B |
| 差 B − A | = 合成 + 扫描 + 面板 |

如果 B − A 落在 8~16ms，那就是正常的显示尾巴，没 bug；
如果 B − A 超过 20ms，说明中间有我们没看见的排队（SurfaceFlinger、背光，或者平板在降频）。

**这一步的产出不是「更低的数」，是「知道那 34ms 里哪几毫秒是硬件、哪几毫秒是软件」。**

---

## 四、文件

| 文件 | 干什么 |
|---|---|
| `flag_page.html` | 主机全屏页：大号毫秒时钟 + 触发时闪一条蓝白红（100ms） |
| `g2g_probe.py` | 慢动作视频分析：找闪光、配对、出 p50/p90；`--selftest` 自检 |

跑法（用 PenPad 自带的 python，numpy 在 `vendor/` 里）：

    python latency/g2g_probe.py --selftest

---

## 五、来源与许可

只用了**方法**，没抄代码：

- [mikewzr/latency-clock](https://github.com/mikewzr/latency-clock)（LGPLv2.1）——把时间戳画进视频、由采集端读回来这条思路。
- [linckosz/moonlight-web · glass-to-glass.md](https://github.com/linckosz/moonlight-web/blob/master/docs/design/glass-to-glass.md)——三层方法（240fps 相机 / 光电二极管 / 应用内三色探针）和「软件量不到玻璃」的边界划分。
- [Reemote/glass-to-glass-latency-meter](https://github.com/Reemote/glass-to-glass-latency-meter)——LED + 光敏的硬件方案。
- [aws-samples/sample-glass-to-glass-latency-benchmarking-amazon-ivs](https://github.com/aws-samples/sample-glass-to-glass-latency-benchmarking-amazon-ivs)——两台机器各带一个相机的基准流程。

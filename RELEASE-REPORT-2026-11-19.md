# PenPad 架构与发布差距报告

> 日期：2026-11-19 19:20
> 范围：`H:\编程区\tablet-pad`（PC 端 Python + Android 端 Java）
> 性质：**评估报告**，不含代码改动。所有数字标明口径；所有结论区分「实测」与「推断」。

---

## 摘要

**一句话：功能层已经过线，产品化层还是毛坯。**

- 核心链路（抓屏 → 硬编 → TCP → 硬解 → 上屏，压感笔反向注入）已闭环，并在真机上跑过：
  100fps / 4.8MB/s / 服务端内部端到端中位 21~27ms / Drop 0。
- 真正的整链路体感延迟是 **73~82ms**（毫秒时钟实测，2026-11-18），
  日志里的 `[lat] 21ms` 只覆盖「发送 → 平板释放输出缓冲」这一段，**不能当标称值**。
- 离「敢发给陌生人」还差 **10~14 人日**；离 1.0 正式发布差 **25~35 人日**。
- 最大的两个外部卡点：**只有一台高通手机可用于兼容性验证**；**代码签名证书要花钱**。

---

## 一、系统架构

### 1.1 部署形态

三方：Windows 主机（一个 GUI 进程 + 一个服务进程 + 一个 ffmpeg 子进程）、
Android 设备（单个 App）、USB 共享网络（RNDIS）作为传输介质。

```
┌─────────────────────────── Windows PC ────────────────────────────┐
│                                                                   │
│  PenPad.pyw  ── GUI / 启动器（1268 行，Tk Canvas 自绘）             │
│    ├─ 起停 penpad_h264.py 子进程，解析日志出帧率 / 延迟             │
│    ├─ pairing.py → HTTP :8769 出二维码（penpad://connect）          │
│    └─ displays.py → 枚举显示器 / 改模式 / 摆副屏位置                │
│                                                                   │
│  penpad_h264.py  ── 主服务（1554 行）                               │
│    Capture ── ffmpeg-slim 子进程 ───────────────────────┐          │
│      ddagrab (DXGI 桌面复制)                            │          │
│        · 主屏 180Hz 采样抖动 p90 −14.4ms                │          │
│        · 虚拟屏 DWM 固定 ~60fps（模式表写多少都一样）    │          │
│      → h264_nvenc (cbr_ld_hq / tune ull / surfaces 1)   │          │
│      → Annex-B 裸流 → stdout → iter_aus 切 AU           │          │
│      ← BACKLOG_MAX=0 硬反压；看门狗 4s / 30s 重启抓屏    │          │
│                                                        ↓          │
│    Server :8767 TCP                                                 │
│      · 鉴权 PENAUTH（仅非 USB 网段）→ PENP 流头 → SPS/PPS           │
│      · 帧循环：len+pts+flags 头 + Annex-B AU                        │
│      · 按 pts 卡节奏发送（SEND_LAG_MAX_MS=600，连续 3 次触发重同步） │
│      · 反向 25B 输入包 → pen_injector（Windows Ink）                │
│      ·                   └→ psm_bridge（Wintab 通道，CSP / SAI）    │
│      · type=10 延迟回执 → 单向端到端统计                            │
│                                                                   │
│    discovery.py :8768 UDP，每 0.3s 广播 "PENPAD 1 <ip> <port>"      │
│    encoder.py  探测 nvenc → amf → qsv → mf-hw → mf-sw，结果缓存      │
└───────────────────────────────────────────────────────────────────┘
                     │ USB 共享网络（RNDIS），实测 ping 0.53ms
                     ▼
┌─────────────────────────── Android ───────────────────────────────┐
│  DisplayActivity（单个 Activity 承载全部逻辑，61KB 源码）           │
│    UDP 8768 收广播 → 识别 usb 网段 → 锁定 → TCP 8767 连接           │
│    → 解析 PENP 流头 / SPS / PPS → MediaCodec 硬解 → SurfaceView     │
│    → 触摸/笔事件 25B 回传 → 每 30 帧回执                            │
│    + 两道积压哨兵：                                                 │
│        ① 解码器喂不进（>100ms）→ 丢到下一个 IDR                     │
│        ② 帧到达过密（连续 30 帧 < 标称间隔 35%）→ 丢到下一个 IDR    │
│  InkOverlay（本地墨迹 / 笔尖光圈）                                  │
│  MainActivity（引导页）  HelpActivity（内置帮助）                   │
│  构建：aapt2 + javac + d8 裸流程，无 Gradle，APK 62KB               │
└───────────────────────────────────────────────────────────────────┘
```

### 1.2 模块清单

| 模块 | 文件 | 行数 | 职责 | 状态 |
|---|---|---:|---|---|
| 主服务 | [penpad_h264.py](penpad_h264.py) | 1554 | 抓屏、切帧、TCP 服务、鉴权、节奏控制、看门狗、延迟统计 | ✅ 主力；耦合最重 |
| 图形界面 | [PenPad.pyw](PenPad.pyw) | 1268 | 起停服务、状态灯、指标解析、日志分级、副屏开关、二维码 | ✅ 已修未响应 |
| 显示管理 | [displays.py](displays.py) | 602 | 枚举屏、改分辨率/刷新率、摆位置、定位 ddagrab 序号 | ✅ |
| 笔注入 | [pen_injector.py](pen_injector.py) | 365 | Windows Ink 合成笔（压感 / 倾斜 / 橡皮），ctypes 实现 | ✅ 不需管理员 |
| 编码器探测 | [encoder.py](encoder.py) | 259 | 五档后端探测 + 参数模板 + 指纹缓存 | ✅ |
| 配对 | [pairing.py](pairing.py) | 160 | 二维码生成 + HTTP 配对页 | ⚠️ 本机验过，未真机扫码 |
| Wintab 桥 | [psm_bridge.py](psm_bridge.py) | — | PSM 协议 → 虚拟数位板 DLL | ✅ |
| 发现 | [discovery.py](discovery.py) | — | 多网卡定向广播 | ✅ |
| 打包 | [pack.py](pack.py) / [PenPad.spec](PenPad.spec) | — | PyInstaller 目录版 + 产物检查 | ⚠️ 配置有问题，见 P0 |
| 平板端 | [DisplayActivity.java](android/src/com/penpad/app/DisplayActivity.java) | 61KB | 连接、解码、渲染、输入、积压处理 | ✅ |
| ffmpeg | `vendor/ffmpeg-slim/` | 2.38MB | 自编 7.1.1，只留 ddagrab + h264 硬编 | ✅ |

**自研核心只有四块**：抓屏相位与反压、AUD 切帧、Windows Ink 注入、副屏定位。
其余是把现成组件正确地接起来——这也是为什么「换语言重写」不会带来延迟收益。

---

## 二、协议规格

| 通道 | 端口 | 帧格式 | 备注 |
|---|---|---|---|
| 发现 | UDP 8768 | ASCII `PENPAD 1 <ip> <port>\n` | 每 0.3s，广播到所有网卡的定向广播地址；版本号不符直接丢弃 |
| 串流 | TCP 8767 | `PENP` 16B 头：magic + ver u16 + w u16 + h u16 + fps u16 + codec u8 + 3B 保留 | 之后是两个长度前缀块：SPS、PPS |
| 帧 | 同上 | `len u32 + pts u64 + flags u8(bit0=key) + 3B 保留` + Annex-B AU | pts 由服务端按 1/FPS 固定步长递增，不依赖对表 |
| 鉴权 | 同上 | `PENAUTH <token>\n`，失败回 `PENFAIL` | **仅非 USB 网段要求**；RNDIS 网段内免认证 |
| 输入 | 同上（反向） | 25B：`type u8 + x f32 + y f32 + pressure f32 + tiltX f32 + tiltY f32 + buttons u32` | `type` 1=down 2=move 3=up 4=cancel，**10=延迟回执**（payload 为 pts 毫秒） |
| 配对 | HTTP 8769 | 二维码 → `penpad://connect?host=&port=&token=` | 需设备装相机扫码；端口未加防火墙规则 |

**设计取舍**：延迟回执用「服务端自己记发送时刻 → 收到回执减一下」，全程只用一台机器的钟，
避免对表本身引入一次往返误差（[penpad_h264.py:962-991](penpad_h264.py)）。

---

## 三、关键运行机制

| 机制 | 实现 | 解决什么问题 | 代价 |
|---|---|---|---|
| 抓屏反压 | `BACKLOG_MAX=0`：本地队列一满，读取线程停读，ffmpeg 堵管道，ddagrab 丢旧帧 | 编码端比平板能吃的快几个百分点，队列会慢慢涨成几百毫秒延迟 | 画面偶尔跳一下 |
| 发送端卡节奏 | 按 pts 时间线睡到点再发；落后 >30ms 重锚；快 0.5s 以上视为时钟跳变 | 出站方向（adb reverse + 手机 socket）是内核缓冲，**没有反压**，突发帧会焊死在 2.8 秒 | 编码端被反压成 ddagrab 丢帧 |
| 回执哨兵 | 连续 3 次端到端 > 600ms → 丢非关键帧等下一个 IDR | 下游真的堆起来时的兜底 | 最多顿 1.2 秒（IDR 间隔） |
| 客户端积压① | 拿不到解码器输入缓冲超过 100ms → 丢到下一个 IDR | 解码器内部排队 | 阈值 20ms 时误判过一次（丢 990ms 画面） |
| 客户端积压② | 连续 30 帧到达间隔 < 标称 35% → 丢到下一个 IDR | 内核 socket 缓冲里的积压（解码器不忙，第①道抓不到） | 同上 |
| 抓屏看门狗 | 4s 无新帧不重启（静止桌面本就不出帧）；30s 才判硬故障；**有输入但画面冻着**立即重抓 | 重排显示器导致 DXGI Access Lost，ddagrab 不自愈 | 频繁重抓会踢客户端 |
| 抓屏恢复 | 每次重抓重解析 output_idx；epoch 变化主动断开客户端 | 分辨率/位置变了，MediaCodec 必须按新参数重配 | 断开重连一次 |
| 新连接起步 | 若手上有 1 秒内的 IDR 直接先发 | 原来是等下一个关键帧，黑屏 1.2 秒 | 无 |
| 连接刷新 | App 右上角 ↻：关 socket 立刻重连，**不重建 Surface** | 卡住时用户自救 | 实测点击到重连日志 2ms，画面 1~2 秒恢复 |

---

## 四、现状评估

### 4.1 已确认能跑（有实测依据）

| 项 | 数值 / 结果 | 口径 |
|---|---|---|
| 编码 | NVENC `cbr_ld_hq` + `tune ull` + `surfaces 1`，100fps，4.8~4.9MB/s | 服务端日志 |
| 服务端内部延迟 | 中位 21~27ms，p95 30~48ms | `[lat]`，「发送 → 平板释放缓冲」 |
| 整链路延迟 | **73~82ms** | 毫秒时钟双机截图，2026-11-18 |
| 平板解码 | `c2.qti.avc.decoder`，Qin≈500/5s，Drop 0 | 真机日志 |
| 长跑稳定性 | 90 秒中位 26.5~26.9ms 不涨；全屏闪烁压测不积压 | 2026-11-19 手机实测 |
| 笔 | 压感 / 倾斜 / 擦除全通；九点验收误差 0px（副屏） | `verify_secondary.py` |
| 副屏 | VDD 25.7.23 + 虚拟屏 1920x1200@100 + 笔映射 | 真机验收 |
| 自恢复 | 掐死 ffmpeg → 看门狗重抓 → 画面恢复；重抓 → 踢客户端 → 重连拿新头 | `test_capture_recover.py` / `test_stream_reconnect.py` |
| GUI 逻辑 | 12 项解析自检全过 | `test_ui_logic.py` |

### 4.2 当前代码/产物与文档不一致（本次核对新发现）

| 事实 | 证据 | 影响 |
|---|---|---|
| **出货 spec 主动把图像依赖拖进包** | [PenPad.spec:22](PenPad.spec) 的 `hiddenimports` 含 `server / numpy / mss / websockets / PIL`，`excludes=[]`；[penpad_h264.py:216](penpad_h264.py) 仍 `from server import PenInjector` | 包体积 78MB，而不是 27MB |
| **STATE.md 有一条过期警告** | 文档称「工作区缺 `-flush_packets 1` / `-avioflags direct` / `tune ull` / `surfaces 1`」；实际四样都在（[penpad_h264.py:463-464](penpad_h264.py)、[encoder.py:51-58](encoder.py)） | 后续会话会按错误前提做决策 |
| **测试开关仍在** | [DisplayActivity.java:82](android/src/com/penpad/app/DisplayActivity.java) `PEN_ONLY = false` | 平板手指会当笔发送，污染笔迹 |
| **版本号不跳** | `AndroidManifest.xml`：versionCode=1 / versionName=1.0 | 无法覆盖升级、无法做更新检查 |
| **产物四份并存** | `dist/`(78MB)、`dist_new/`、`dist_v3/`(27MB)、`versions/` | 无唯一出货版；曾因跑错包排查一整晚 |
| **工作区未提交** | `git status` 有 9 个已改 + 11 个未跟踪 | 发布前无法从 tag 重建 |

### 4.3 验证状态矩阵（分清「验了」和「没验」）

| 项 | 状态 | 说明 |
|---|---|---|
| 主屏串流 + 笔（高通） | ✅ 验过 | 当前 ADB 设备：`2312DRA50C` / Android 16 / platform `parrot` |
| 副屏（VDD）全流程 | ✅ 验过 | 11-17 真机验收 |
| 副屏自动建/删 | ❌ 未做 | 只挖到 `\\.\pipe\MTTVirtualDisplayPipe` 与社区脚本 |
| 非高通硬解兜底 | ❌ 未做 | 现在只认 `c2.qti.avc.decoder` |
| 扫码配对（真机） | ❌ 未验 | 本机只验了 HTTP 200/403 + 二维码生成 |
| 本地墨迹 InkOverlay（真机） | ❌ 未验 | APK 编译通过 |
| 相机定标真延迟 | ❌ 未做 | `latency/` 脚本就位，需要人拍 240fps 视频 |
| 平板长时间挂机 | ⚠️ 部分 | 手机跑过 90 秒；平板没做小时级 |

---

## 五、发布差距

### 5.0 三道闸门

| 闸门 | 定义 | 现状 |
|---|---|---|
| A. 自己能用 | 能连、能画、能当副屏 | **已过** |
| B. 敢发给陌生人 | 双击装、装完能连、报错能看懂、杀软不拦 | **差 10~14 人日** |
| C. 1.0 正式发布 | B + 兼容矩阵 + 加密 + 更新 + 支持体系 | **差 25~35 人日** |

### 5.1 P0 代码与产物一致性（0.5~1 人日）

| # | 事项 | 具体动作 | 收益 |
|---|---|---|---|
| 1 | 摘掉图像依赖 | `penpad_h264.py` 改 `from pen_injector import PenInjector`；spec 的 `hiddenimports` 删掉 `server/numpy/mss/websockets/PIL`，恢复 `excludes` | 78MB → 27MB |
| 2 | 关掉测试开关 | `PEN_ONLY = true` | 手指不再污染笔迹 |
| 3 | 版本号机制 | versionCode 递增规则 + 打包脚本自动写 | 可升级、可判断版本 |
| 4 | 收敛产物 | 只保留 `dist/`，删或移走 `dist_new` / `dist_v3` / `versions` | 不再跑错包 |
| 5 | 修文档口径 | 改掉 STATE.md 那条过期警告；给每条结论标证据日期 | 后续会话不再被误导 |
| 6 | 入库 | 提交工作区，打 `v1.3.1` tag | 可复现构建 |

### 5.2 P1 签名与安装（3~5 人日）

| 事项 | 现状 | 为什么必须做 |
|---|---|---|
| PC 代码签名 | **零签名** | 73MB PyInstaller 目录 + 未知发行者，SmartScreen 必拦；国内杀软大概率直接删 |
| APK 正式签名 | 现在用 `debug.keystore`（口令 `penpad123`） | 换密钥后无法覆盖升级——**必须在 1.0 前固定下来**，越晚换代价越大 |
| 安装包 | 只有 zip + 一排 bat | 防火墙规则、VDD 驱动、RNDIS 都得用户自己搞，是售后成本最大的一块 |
| 自动更新 / 版本检查 | 无 | 发出去就失联，修了 bug 也送不到用户手上 |

### 5.3 P2 兼容性与自救（5~8 人日）

| 事项 | 现状 | 说明 |
|---|---|---|
| 解码兜底 | 只认 `c2.qti.avc.decoder` | 非高通机型现在大概率黑屏；README 自己写着「正在加兜底」 |
| 手填 IP | 无 | 发现失败只剩 `127.0.0.1`（adb reverse）兜底；二维码只能配 USB 网段 |
| 一键体检页 | 无 | 驱动 / 虚拟屏 / 防火墙 / 编码器 / APK 版本，一次性判清楚；这是消灭「报错指错方向」的唯一办法 |
| 兼容性矩阵 | 表是空的 | **当前只有一台高通机可用**，这是硬约束 |
| 异常自恢复 | 有部分 | `onError` 状态机还没系统化 |

### 5.4 P3 安全（3~5 人日）

| 事项 | 现状 | 风险等级 |
|---|---|---|
| 传输加密 | **明文 TCP** | 同网段可嗅探画面与笔迹；WiFi 模式尤其 |
| 认证边界 | USB 免认证（合理），WiFi 需 token | 需写进威胁模型 |
| 配对端口 | 8769 无防火墙规则 | 首次扫码可能被拦 / 暴露 |
| 凭据存储 | token 明文存 SharedPreferences | 可接受，但要在文档说明 |

### 5.5 P4 文档与支持（3~5 人日）

- [README.md](README.md) 与 [manual.html](docs/manual.html) 已有，但缺：
  **故障排查树、已填的兼容性表、CHANGELOG、issue 模板**（README 引用了 issue 模板，仓库里没有 `.github`）
- 延迟口径必须收敛成一句：**整链路 73~82ms**，`[lat] 21ms` 只作内部指标
- 需要一页「已知限制与不支持」清单（音频 / 剪贴板 / 拖拽 / 非高通 / Linux 主机）

### 5.6 可延后（不进 1.0 也不影响发布）

| 事项 | 成本 | 判断 |
|---|---|---|
| 砍 AUD 那 10ms | 2~3 人日 + 真机回归 | 是唯一还能干净拿到的一档延迟，但要改两端协议，放 1.0 后 |
| 相机定标测真延迟 | 1 人日（需人拍视频） | 1.0 前最好做一次，之后所有优化才有基准 |
| 本地墨迹描线 | 2~3 人日 | 体感收益最大、风险最低，建议 1.1 |
| 副屏自动建删 | 2~3 人日 | 依赖第三方驱动管道，用户可手动替代 |

---

## 六、里程碑与工时

| 里程碑 | 内容 | 累计工时 | 交付物 |
|---|---|---:|---|
| M0 | P0 全部 | 0.5~1 | 27MB 包、新 APK、v1.3.1 tag |
| M1（Beta） | M0 + P1 + P2 前半（体检页 + 手填 IP） | 10~14 | 能发给 10 个陌生人试用的安装包 |
| M2（RC） | M1 + P2 全部 + P3 | 18~24 | 加密通道、兼容兜底、兼容性表初版 |
| M3（1.0） | M2 + P4 + 真机回归 | 25~35 | 可公开发布的 1.0 |

> 工时按单人计，不含等设备、等证书、等测试反馈的时间。
> 兼容性矩阵的验证工时**无法估算**，因为它取决于手上有几台不同芯片的设备。

---

## 七、风险登记

| # | 风险 | 影响 | 缓解 |
|---|---|---|---|
| R1 | 只有一台高通设备 | 兼容矩阵做不了；非高通黑屏无法复现和修 | 先加解码兜底 + 用户日志上报；或借第二台非高通设备 |
| R2 | 无代码签名证书 | SmartScreen / 杀软拦截，转化率断崖 | 先买 OV 证书；或先以开源 + 自编译分发 |
| R3 | APK 用 debug 密钥 | 换密钥即断升级链 | 发布前一次性换正式密钥并固定 |
| R4 | 延迟口径混乱 | 宣传数字与体感不符，差评 | 统一对外口径 73~82ms；内部指标另标 |
| R5 | 工作区未提交 / 产物多版本 | 无法复现构建，发布事故 | P0 入库 + 收敛产物 |
| R6 | 明文传输 | 局域网安全质疑 | P3 加密；文档写清威胁模型 |

---

## 八、建议的下一步

**先做 P0，它不依赖任何人拍板。**

理由：6 项全部是「改配置 / 删引用 / 改一行常量」，不需要真机、不需要证书、不需要外部输入，
却能同时解决包体积、测试开关污染、版本号、产物混乱、文档误导五个问题。
做完之后，后面每一步（签名、安装包、体检页）都建立在一个干净的基线上。

具体三刀：
1. `penpad_h264.py` → `from pen_injector import PenInjector`
2. `PenPad.spec` → 删 `server/numpy/mss/websockets/PIL`，恢复 `excludes`
3. `PEN_ONLY = true` + `versionCode 2`

预期结果：包 78MB → 27MB，APK 重新构建，启动与出帧行为不变。

---

## 附录 A：证据清单

本报告核对过的文件与命令：

- 源码：[penpad_h264.py](penpad_h264.py)、[encoder.py](encoder.py)、[PenPad.spec](PenPad.spec)、[pack.py](pack.py)、[DisplayActivity.java](android/src/com/penpad/app/DisplayActivity.java)、`AndroidManifest.xml`、`android/build.ps1`
- 文档：[STATE.md](STATE.md)、[DECISIONS.md](DECISIONS.md)、[NEXT.md](NEXT.md)、[README.md](README.md)、[WORK-REPORT-2026-11-19-pm.md](WORK-REPORT-2026-11-19-pm.md)、[MOBILE-LATENCY-KERNEL.md](MOBILE-LATENCY-KERNEL.md)
- 状态：`git log --oneline`（12 个提交，HEAD `b4448fc`）、`git status`、`du -sh dist*/`、`adb getprop`
- 设备：`2312DRA50C` / Android 16 / `ro.board.platform=parrot`（高通）

## 附录 B：数据口径

| 数字 | 覆盖范围 | 来源 | 可信度 |
|---|---|---|---|
| 21~27ms | 服务端 `sendall` → 平板 `releaseOutputBuffer` | `[lat]` 日志 | 实测，**不含解码上屏** |
| 34~46ms | 逐段估算（抓屏 5 + 编码 8 + AUD 11.4 + 传输 0.5 + 解码 8 + vsync 5） | [LATENCY.md](LATENCY.md) | 估算 |
| 73~82ms | 截屏开始 → 平板玻璃 | 毫秒时钟双机截图 | 实测，**当前唯一可对外的口径** |
| 451 / 464ms | 同一方法，修复抓屏积压前 | 同上 | 实测（已修复） |
| 17~20ms | 只量最后一段的历史值 | 2026-11-18 前日志 | 已作废，勿引用 |

> 规矩：任何延迟数字必须同时写「量的是哪一段」。没有口径的数字等于没有数字。

# STATE —— 唯一口径的当前状态

> 这份文件是**所有会话共用的唯一真相**。别的文档可以旧、可以局部错，
> 冲突时以这里为准。改完东西请更新这里（日期 + 一行），不要只留在聊天里。
>
> 建立：2026-11-18 01:40（清了 23 个编程区会话之后）
> 项目根：`H:\编程区\tablet-pad`

---

## 2026-11-20 更新（06:15，P4 合规收口：包里真的缺许可证）

上一轮 11-17 说的「P4 ✅」只做对了一半：ffmpeg 那段是合规的，但**分发包实际缺文件**。
这次是把包拆开一个文件一个文件对出来的，不是看文档。

**查出来的四个真缺口：**

| 缺什么 | 谁要求的 | 现在 |
|---|---|---|
| `wintab/LICENSE-pain-studio-mask.txt` + `SOURCE.txt` 没进包 | MIT 第 1 条「保留版权声明」 | spec datas 补上，`_internal/wintab/` 下齐了 |
| `cffi`（MIT）、`segno`（BSD）、`PyInstaller` bootloader（GPL-2.0+例外）没有任何许可证进包 | 三个许可证各自的附带义务 | 新建 `licenses/` 目录，8 份全文 + README 进包 |
| `THIRD-PARTY-NOTICES.md` 只讲了 ffmpeg 和 wintab，P3 引入的 cryptography/cffi/segno 一个字没提 | 文档必须覆盖全部第三方 | 重写，8 个组件逐个列版本/许可/包内位置 |
| `BUILD.txt` 的 configure 参数和 `ffmpeg.exe -version` 对不上（少 `wrapped_avframe` 两处、少四组单引号） | LGPL 的「源码可复现」 | 逐字对齐，并写了核对方法 |

**怎么改的：**

- 新增 `licenses/`：ffmpeg-LGPL-2.1 / cryptography APACHE+BSD / cffi / segno / PyInstaller-COPYING / Python-PSF / setuptools，各带出处（见 `licenses/README.md`）
- `PenPad.spec` datas 加 `('licenses/*','licenses')` + wintab 两份 + 不再指望 datas 把 NOTICES 放到包根
- `pack.ps1` 检查项从 6 条加到 **17 条**（含 8 份许可证、wintab 两份、NOTICES、GPL 组件扫描），并把 NOTICES 复制到 `dist\PenPad\` 根目录
- `vendor/ffmpeg-slim/apply-link-patch.sh`：那唯一一处源码改动（`OBJS += aom_film_grain.o`）原来是散文描述，现在是个幂等脚本
- `penpad.spec` 的 `pack.ps1` 踩到一个坑：**UTF-8 无 BOM 的 ps1 会被 PowerShell 5.1 按 GBK 读**，中文全变乱码、引号被吃掉、语法检查直接崩。加 BOM 解决

**实测（重新打包后）：**

```
总大小 44.1 MB，1026 个文件
OK  ×17（许可证全在、没有 GPL 组件）
```

包内抽查：`_internal/licenses/` 8 份 + README、`_internal/wintab/` 有 MIT 许可证、
`dist/PenPad/THIRD-PARTY-NOTICES.md` 在包根、`_internal/vendor/` 只有 `ffmpeg-slim`（无 152MB 的 lgpl 对照版）。
`ffmpeg.exe` configuration 里 `--enable-gpl`/`--enable-version3` 都没有，`-encoders` 里没有 libx264/libx265。

**新增自动核对**：`tools/ffbuild/check_ffmpeg_config.py`，现在是 `pack.ps1` 的第 4 步。
它把 BUILD.txt 的 configure 段连成一行，和 `ffmpeg.exe -version` 的 `configuration:` 行逐字比对，
不一致就让打包失败。这条以前是「手工确认」，实际上就是没人确认——所以才会漂移两个月没人发现。
（写脚本时自己先踩了一坑：BUILD.txt 里 `./configure \` 后面那个**孤立的续行反斜杠**会被当成一个空参数，
 拼出多一个空格，于是我一度以为文档还是不对。脚本里显式跳过这种行才行。）

**体量变大是 P3 的账，不是这次的**：24.2 MB → 44.1 MB 主要是 cryptography 的 Rust 扩展（`_cffi_backend` + `cryptography` 那套 .pyd）。

**还没做**：git 提交（这条 shell 的 PATH 上依然没有 git）。改动文件：
`PenPad.spec`、`pack.ps1`、`THIRD-PARTY-NOTICES.md`、`licenses/`（9 个新文件）、`vendor/ffmpeg-slim/BUILD.txt`、`vendor/ffmpeg-slim/apply-link-patch.sh`

---

## 2026-11-20 更新（06:00，调试插件第一次真正用起来）

- **「虚拟屏 0.0 fps」的真因找到了，不是抓屏坏**：这轮 debug 通道可用之后一条一条验过——手动跑 app 那条 ffmpeg 命令 **2 秒出 9.9MB**，ddagrab output 0/1 都能抓，服务起来是 **85~107 fps**。所以 11-19 04:30 记的「虚拟屏抓不到画面」是**误判**。
- **真 bug**：Capture._watchdog 里 `if not self.has_client: continue`，没有客户端时**抓屏进程退出后永远没人管**——日志只剩一路 0.0 fps，连一行原因都没有（11-20 04:38~04:43 那五分多钟就是这样，事后完全查不出）。复现：服务跑着 → 杀掉它的 ffmpeg → 8 秒内 fps 掉到 0 并**永久停在那里**。
  - 修法：无客户端时也看进程死活，死了**只报一次**（`[capture] 抓屏进程已退出（返回码 X），当前没有客户端，等下次接入时再重抓`），重抓成功后自动复位。不重抓——锁屏/无客户端时 DDA 本来就可能不吐帧。
  - 顺带那个「客户端接入时画面已经是死的 → 重抓」原来是**异步**的，于是 _handle 紧接着把**上一次那条死流**的 SPS/PPS 发出去，2 秒后 _spawn 把 epoch 加一，发送循环又「主动断开让平板重连」——**刚接上必被踢一轮**。现在改成**同步重抓**：spawn 先把 sps 清空、epoch 加完，_handle 等的是新流的 SPS，不再有假断开。
  - 复测（同一场景）：修前 = 客户端拿到 stale SPS → 3 秒后被 reset；修后 = 服务先重抓（约 3.2s），再发 SPS，客户端 **298 帧/3s 一路不断**。
- **P3「加密通道里跑满帧」已验**（没有平板也能验）：新增 [test_stream_probe.py](test_stream_probe.py)，冒充客户端按真实协议连 127.0.0.1:8767：
  - TLS 模式：**TLS1.3、握手 5~28ms、指纹与 32:A6…02:B4 逐字节一致、99.2~99.4 fps / 39.7Mbps / 3 秒 4 个 IDR**
  - `--plain` 模式（模拟旧版明文平板）：同样 99 fps；**注意它要等满 2 秒**——那是 _gate_connection 的 MSG_PEEK 探测窗口，旧平板什么都不先发
- **调试通道实测**（debugpy 1.8.22）：launch/attach、断点、continue/step、threads/stack/scopes/variables、evaluate 全通；这台机器只有 Python 能调，lldb-dap / gdb / dlv / node 都不在 PATH。
- **没做**：git 提交——这条受限 shell 里 **PATH 上没有 git**（node、rustc 也一样），改动只在工作区，回头在有 git 的终端里 `git add penpad_h264.py STATE.md test_stream_probe.py` 提交一下。

---

## 2026-11-19 更新

- **平板「↻ 刷新连接」按钮**：右上角第三个按钮（`buildRefreshButton` / `manualRefresh`）。点一下 = 关 socket + 立刻重连，**不重建 Surface**。真机实测：点击到重连日志相隔 **2ms**，画面 1~2 秒恢复；刷新后 2 秒内不弹「连不上电脑」清单
- **连接状态窗**：双击 `check-status.bat`（→ `status.ps1`）。四态：灰=服务没跑 / 黄=等待平板 / 橙=连上了但 0 帧 / 绿=正常推流，附带 fps + 最后延迟
- **开源骨架**：GPL-3.0 + `NOTICE.md`（商标声明）+ 新 README（`d04ef86`）
- **扫码一键绑定**：`pairing.py` + GUI「扫码绑定」+ `penpad://connect` intent（`c8d0724`）。本机验过 HTTP 200/403 与 QR 生成，**未真机扫码**
- **本地墨迹 InkOverlay 已恢复**（从 HEAD 取回，APK 重建通过），真机效果待验
- **抓屏调研结论**：抓屏层无延迟可回收（OBS 源码 + Magpie/Sunshine 文档），详见 `WORK-REPORT-2026-11-19.md`
- **AUD 10ms 未做**：需重建 ffmpeg（slim 无 nut muxer）+ 写 NUT 解复用，2~3 天
- **preslim 参数已在代码里（2026-11-19 19:30 核对，原警告作废）**：`-flush_packets 1 -avioflags direct` 在 `penpad_h264.py` 的 `Capture._spawn()`，`-tune ull` / `-surfaces 1` 在 `encoder.py` 的 `_nvenc_args()`。以后别再按「工作区回滚态」去补这几个参数
- **P0 收口（包体/开关/版本号）**：`penpad_h264.py` 改从 `pen_injector` 取 `PenInjector`（不再 import `server`）；`PenPad.spec` 的 hiddenimports 只留实际用到的模块、`excludes` 排掉 server/numpy/mss/websockets/PIL；APK 的 `PEN_ONLY` 改为 true（设备没有笔时自动退回手指，手机测试机不会黑屏）；`versionCode` 由 `android/build.ps1` 每次构建自动 +1（本版 **2 / 1.0.1**）。已入库：commit `P0 收口` + tag **v1.3.1**
- **帧堆积（延迟被焊死到 2.8 秒）已修**：发送端按 pts 卡节奏 + 回执积压哨兵 + 平板侧
  「帧到得太密」检测；`BACKLOG_MAX` 3 → 0。实测同样的全屏闪屏压力下延迟 21~36ms 不动
- `kill_penpad.ps1` 加了按端口兜底（CIM 被权限挡住时以前会「没有旧实例」却还占着 8767）
- **解码兜底（2026-11-19 20:28）**：APK 不再写死 `c2.qti.avc.decoder`，改为扫 `MediaCodecList` 挑厂商硬解（高通 `c2.qti`、麒麟 `OMX.hisi` 等），软件只做兜底。顺带发现 `KEY_LOW_LATENCY` 会让麒麟 OMX 解码器 configure 直接失败（0x80001001），已改成只对 `c2.qti` / `c2.android` 设置
- **新设备兼容性实测（华为 nova 7 Pro / JER-AN10 / 麒麟 985 / Android 12）**：硬解 `OMX.hisi.video.decoder.avc` 可用，1080p@60 稳定 60fps、队列 0~1 帧，端到端内部指标 `[lat]` 中位 **23.9ms**（p95 38.3ms）；屏幕只有 60Hz，跑 100fps 没意义；无手写笔（`PEN_ONLY` 自动退回手指）。APK versionCode 3
- **移动端内核级调研**（[MOBILE-LATENCY-KERNEL.md](MOBILE-LATENCY-KERNEL.md)）：解码线程已 `nice=-19`、合成已 `HWC DEVICE` 直出，**内核级没有余量**；真正没做的是 App 从没调 `surface.setFrameRate()`，系统 `DynFPS` + 内容检测可能把面板降到 90/60/30。不用 root，改一行
- **P1 收口（2026-11-19 晚）**：三件事，PC 证书按老大的意思跳过
  - **APK 正式签名**：`android/release.keystore`（RSA 4096，`OU=Release`，SHA-256 `6209b6a5…e6be520`），口令在本机 `android/keystore.properties`，两个都被 gitignore。`build.ps1` 检测到口令文件就自动走 release 签名，`-Debug` 可强制旧行为；每次构建顺手同步 `version.py` 的 APK 版本号。**平板上旧的 debug 签名版必须先卸载**，覆盖装会报 `INSTALL_FAILED_UPDATE_INCOMPATIBLE`
  - **安装包**：`installer/`（Inno Setup 7）。用户级装到 `%LOCALAPPDATA%\Programs\PenPad`，带 APK、放行 8767/8768/8769、可选开机自启、`first-run.ps1` 五项检查。产物 11.6MB，SHA-256 `7852FB06…3066C7`
  - **安装/卸载实测（2026-11-19 21:35~21:39，真机真权限）**：默认路径 `%LOCALAPPDATA%\Programs\PenPad`（用户名带空格）和 `PenPadTest2` 都 `exit=0`；主程序 / APK / 脚本 / 开始菜单 3 个快捷方式 / 桌面 / 卸载注册表键全部到位；首次引导在安装目录读到 APK / VDD / adb / GTX 1660 SUPER（4 就绪 1 注意）；**运行中直接卸载** → 程序被结束、目录内容 / 快捷方式 / 注册表全清；**运行中直接覆盖升级** → `exit=0`，旧进程被杀、新文件就位。防火墙规则的实际写入没验到（当前会话没有管理员令牌，`netsh` 直接报「requires elevation」）。**遗留**：`%LOCALAPPDATA%\Programs\PenPad` 剩一个空目录，被某个进程按着句柄删不掉（explorer 重启、WMI 都试过），重启后 `rd` 一下即可；不影响安装（Inno 能覆盖进去）
  - **顺带修掉的两个真问题**：① 程序没关就卸载会留下删不掉的 `PenPad.exe` + `_internal`（PyInstaller 不响应 Restart Manager）→ 安装/卸载前都先 `taskkill /IM PenPad.exe /F /T`；② `first-run.ps1` 加了 `-NoPause`，自动化跑法不再卡在 Read-Host
  - **测试环境注意**：从本工作区路径直接运行 Inno 安装器会 `exit=1` 且不写日志（连官方 Inno Setup 6 安装器也一样），**复制到 `%TEMP%` 再跑就正常**。以后自动化测安装包先复制出来，别以为是产物坏了
  - **版本检查**：`version.py`（唯一版本源）+ `update_check.py`；界面底部显示版本、新增「检查更新」按钮，有新版变黄不弹窗。默认 `UPDATE_FEED_URL` 为空 = 不联网，只提示 + 打开下载页，不做静默自替换
  - **更新检查实测（21:40）**：本地起 `127.0.0.1:18090` 的 feed（假版本 9.9.9），用 `PENPAD_UPDATE_FEED` 指过去启动打包版 exe，4 秒后底部按钮从「检查更新」变成黄色的「有新版 v9.9.9」，不弹窗、不卡界面。feed 不通/404/坏 JSON 一律静默（`test_update_check.py` 14 项覆盖）
  - **没做**：PC 代码签名（证书要钱，SmartScreen 仍会弹「未知发布者」）；静默自动更新
- **P2 进展（2026-11-19 晚）**：
  - **手填 IP（平板端）**：右上角第四个按钮「IP」。填 `192.168.1.5` 或 `192.168.1.5:8767`，存 SharedPreferences，重启 App 还生效；留空恢复自动发现。手填地址优先级高于 UDP 广播——广播被防火墙吃掉、公司 WiFi 开 AP 隔离时，这是唯一自救手段。连不上清单加第 4 条提示。APK versionCode **5**
  - **一键体检（PC 端）**：窗口左下角「体检」按钮，只读检查 9 项——ffmpeg、硬件编码（真跑 ffmpeg 探测，走缓存）、主屏、虚拟屏、adb 设备、8767/8769 端口、防火墙规则、APK、本机 IPv4。结果写日志 + 弹窗汇总。实测 9 项 0 缺失 2 注意（没插平板、防火墙没配）
  - **解码兜底**：已在 2026-11-19 20:28 完成（扫 MediaCodecList 挑厂商硬解，麒麟 `OMX.hisi` 真机验过），这次没动
  - **异常自恢复系统化（2026-11-19 22:00，P2 最后一项）**：以前 `onError` 只打一行日志，
    `MediaCodec` 一坏画面就冻在最后一帧、socket 还连着，用户只能点 ↻。现在按代价分三级：
    - **transient**（这一帧没解出来，解码器还活着）：继续喂，连续 3 次才升级处理
    - **recoverable**（解码器状态坏了）：**原地重建解码器**——同一个 socket、同一路码流，
      从下一个 IDR 接着解，界面只停几十毫秒 + 一句「正在自恢复 1/3」
    - **fatal**（既不可恢复也不 transient，通常是硬解被系统抢走）：给一次重建机会，
      再犯就断开重连，并给出对症提示（「可能被其他播放器占用」），不让用户去查数据线
    - 另加一条 MediaCodec 不会报错的判据：**连续 3 秒没有任何进展**（不发输入 buffer、
      也不吐帧）就认定卡死。空闲桌面根本没有帧进来，这条不会被误触发
    - 回调线程只记信号、不碰 codec（在自己的回调线程里 stop/configure 是未定义行为）；
      重建统一在读流线程做，并带**代际号**，旧解码器迟到的回调一律丢掉
    - 判断逻辑抽成不依赖 Android 的 `CodecRecoveryPolicy`，桌面单测
      [CodecRecoveryPolicyTest.java](android/test/CodecRecoveryPolicyTest.java) **16 项全过**
  - **APK versionCode 6**（release 签名，72.9KB）。**异常自恢复还没真机验证**：
    本次会话没有设备也没有模拟器，只有编译 + 策略单测两重证据
  - **兼容性矩阵**：还是只有高通 + 麒麟两台真机，扩不出来（硬约束，不是能加班解决的）
  - **PC 版本升到 1.5.0**（P1 的 1.4.0 从没发出去，避免同名包两个内容）
- **P3 安全 —— 传输加密第一刀（2026-11-19 22:30）**，设计见 [SECURITY.md](SECURITY.md)：
  - **PC 端 TLS 已完成**：`tls_stream.py` 首次启动生成 **EC P-256 自签证书**（10 年，存
    `%LOCALAPPDATA%\PenPad\tls`），TLS 1.2+，只留 ECDHE+AESGCM/CHACHA20（没有前向保密的
    套件一律不要）
  - **连接判定**：只看第一个字节（`MSG_PEEK`，不消费）。`0x16` = TLS；其余来自 USB 直连
    （RNDIS 网段 / 127.0.0.1）= 迁移期放行明文；来自其他来源 = **拒绝**并回 `PENTLS`
  - **认证边界收紧**：原来「探测不到 RNDIS 网段就全员免配对」的洞堵了，现在查不到就按网络处理
    （要配对码）。RNDIS 网段改成连接进来时按需刷新（10 秒缓存）——服务先起、后插线是常态
  - **测试**：`test_tls_stream.py` 22 项（证书复用/指纹格式/握手/错误指纹/四分支/吞吐）+
    `test_tls_gate.py` 7 项（真实 `_gate_connection` 四条路径）全过；环回吞吐明文 2468 MB/s、
    TLS 732 MB/s，码流只要 5MB/s
  - **平板端 TLS 也做完了**：`TlsClient.java`（信任所有 + 自己固定 SHA-256 指纹）、
    `openTransport()`（TCP → TLS → 指纹比对）、指纹变了弹窗确认（**默认拒绝**）、
    长按右上角「IP」清除信任。**TLS 握手失败只在回环（adb reverse，物理 USB）才退回明文**，
    WiFi 上不退回——那等于把加密关了换可用性
  - **跨语言验证**：`test_android_tls.py` 用桌面 JDK 跑真正的 `TlsClient`，对 Python 的
    TLS 服务端，6 项全过（**两边算出的指纹逐字节一致** 59:C2:68:20…，握手 183ms）
  - **APK versionCode 8**（76.9KB，release 签名）
  - **真机验证（2026-11-20 04:30~04:45，红米 25099RP13C / Android 16）**：
    - TLS1.3 握手 **20ms**，设备算出的指纹与 PC 端**逐字节一致**
    - 真机实测发现并修掉一个 bug：Android 首次建 `SSLContext` 要几百毫秒，超过
      电脑端 0.5 秒的「等首字节」窗口 → 冷启动第一次连接被误判成旧版明文、
      加密连接掉回明文。修法：App 启动时后台预热 SSLContext + 探测窗口放 2 秒
    - 换证书重连 → 弹「电脑的证书变了」并列出新旧指纹（已截图）；点「不连」
      后状态栏显示拒绝提示，**没有降级成明文**（这是安全上最关键的一条）
    - WiFi 侧连接先过 TLS 才要配对码（`[tls] 加密通道就绪` → `[auth] 要求配对码`）
    - **测试时重新生成了 PC 证书**：现在指纹是 `32:A6:14:5F…49:D2:02:B4`，
      旧的 `59:C2:68:20…` 作废（平板上的旧信任已清）
    - **没验到**（2026-11-20 更新：满帧那条已经验过了，见上面 2026-11-20 那节）：
      「信任新指纹」按钮路径；中间人模拟
  - **还没做**：重打 Inno 安装包（把 v7 APK 和 44MB 的新 exe 封进去）、界面显示指纹
  - **已知风险**：8769 配对页仍是 HTTP（里面带配对码），已在文档写明「扫码只在 USB 直连时做」；
    旧 APK（v6 及以前）在 WiFi 上会被新电脑端拒绝（USB 直连不受影响）

---

## 一句话

**「免驱动的安卓数位屏」已经能用了**：USB 直连出画面、压感笔能画、副屏能开、
延迟从 0.45 秒压到 80ms 量级、GUI 不再未响应。
**卡住的地方不是功能，是延迟数字的口径混乱和产物版本太多。**

---

## 一、现在真正能跑的东西

| 模块 | 文件 | 状态 |
|---|---|---|
| PC 端服务 | `penpad_h264.py`（源码直跑，或 `dist\PenPad\PenPad.exe`，唯一出货包） | ✅ 可用 |
| 编码 | `encoder.py` + `vendor/ffmpeg-slim`（自编 7.1.1，2.38MB） | ✅ nvenc 实测可用 |
| 笔注入 | `pen_injector.py`（Windows Ink `InjectSyntheticPointerInput`） | ✅ 压感/倾斜/擦除都通 |
| 平板端 | `android/PenPad.apk`（64.9KB，versionCode 2 / 1.0.1，2026-11-19 19:26 编译） | ✅ 可用；手机测试仍可用手指（无笔设备自动退回） |
| 启动器 | `PenPad.pyw`（Canvas 自绘 v2 界面） | ✅ 已修未响应 |
| 副屏 | `displays.py` + 第三方 VDD 驱动 | ✅ 真机验收过 |
| 开机自启 | `start_silent.vbs` → `run_penpad_hidden.ps1` | ✅ 不弹 UAC |

## 二、延迟：三套数字，别混着用

| 口径 | 值 | 从哪来 | 覆盖范围 |
|---|---|---|---|
| `[lat]` 日志 | **17~20ms** | `penpad.log` 23:58，4536 帧回执 | 只量 `sendall` → 平板 `releaseOutputBuffer` |
| 代码逐段估算 | **34~46ms** | `LATENCY.md` 1:30 那版 | 抓屏 5 + 编码 8 + AUD 11.4 + 传输 0.5 + 解码 8 + vsync 5 |
| 毫秒时钟实测 | **73~82ms** | `NEXT.md` 00:53（三处修复后） | 截屏开始时刻 → 平板玻璃上看到 |
| 修复前对照 | 451 / 464ms | 同上，更早 | 抓屏队列积压 bug 未修时 |

**结论：`17ms` 不是标称延迟，只是最后一段。真实体感在 34~82ms 之间，
两个数差 2 倍的原因是「抓屏相位 + DWM 合成 + AVIO/管道」这段没有监控点。**

**唯一能终结这件事的**：`latency/README.md` 那套四层方案（相机定标），
`g2g_probe.py` 已经自测过（假视频 15 帧 → 62.50ms，准）。还没在真机上跑。

### 抓屏源：主屏 180Hz ≫ 虚拟屏 100Hz（2026-11-18 01:58 实测）

| 抓屏源 | 刷新率 | 「抓屏出帧 → Python 收到」抖动范围 | p90 |
|---|---|---|---|
| 虚拟屏 DISPLAY5 | 100Hz（实际合成 ~60） | −34 … +36 ms（宽 70） | 20.5ms |
| **主屏 DISPLAY1** | **180Hz** | **−27 … +23 ms（宽 50）** | **−14.4ms** |

**刷新率设多少都没用（2026-11-18 02:04 实测）**：把虚拟屏从 100Hz 改成 90Hz
（Windows 认了，`current_mode` 返回 90），副屏上放持续动画，ddagrab 实测还是 **61fps**。
60 / 90 / 100 三个模式测下来全是 60~65。

> 结论：IddCx 虚拟屏的 Present 不是硬件 vsync 驱动的，DWM 对它固定按 ~60Hz 合成，
> 模式表里的刷新率只是「能接受这个信号」，不代表 DWM 会按它出帧。**副屏天花板就是 60fps。**

**结论：抓主屏比抓虚拟屏稳得多**，因为 DWM 按 180Hz 合成，抓屏相位只有 5.6ms（虚拟屏是 16.7ms）。

启动参数：`--display 0`（0 = 主屏 DISPLAY1）。默认 `auto` 会优先选虚拟屏，
**想要低延迟必须显式指定**。代价：平板显示的是主屏内容，不是扩展出来的副屏。

### 新增一条实测（2026-11-18 01:53，`latency/pipeline_probe.py`）

用 `showinfo` 的 ddagrab PTS 对 `iter_aus` 收帧时刻，量「抓屏出帧 → Python 拿到」：

| 场景 | ddagrab 真实出帧 | 编码输出 |
|---|---|---|
| 副屏静止 | **~43 fps** | 100 fps（补帧） |
| 副屏有动画 | **~65 fps** | 100 fps（补帧） |

**虚拟屏设的是 1920x1200@100，但 DWM 实际只合成 60~65 次/秒。**
编码器那 100fps 里约 35~40% 是补出来的重复帧。

含义：
- 「一顿一顿」有物理下限——画面本来就只有 60~65fps 在更新，编码到 100 改变不了它
- 补帧不占多少带宽（重复帧编码后很小），但**别指望调高 FPS 能变流畅**
- 这条要验证「@100 到底有没有生效」，值得单独查 VDD 的当前模式

> 工具限制记一下：`ffmpeg-slim` 没编 `showinfo` filter，`ffmpeg-lgpl` 又不认 `cbr_ld_hq`，
> 所以探针用 lgpl + `-rc cbr` 跑（rc 模式对编码延迟影响很小）。

## 三、已经解决的坑（别再当新问题查）

| 日期 | 问题 | 真因 / 修法 |
|---|---|---|
| 11-15 | 平板画面粉绿/花屏 | PC 端切流丢 NAL；不是平板/芯片问题 |
| 11-15 | 硬解一帧不输出 | 高通硬解不认 `ImageReader`，只认 SurfaceView |
| 11-16 | 笔 `err=5` | DSH 受限令牌 / 低完整性；**正常桌面进程不需要管理员** |
| 11-16 | 快速甩笔出「n 字」 | `dwTime` 毫秒撞车；节流只跳 move + APK 只丢 move |
| 11-17 | 重新排列显示器 → 平板冻帧 | DXGI Access Lost，ddagrab 不重建；已加看门狗 + 重解析 |
| 11-17 | GUI 未响应 | `setup_tunnel` 线程里直接写 Tk 控件；改 `_post()` 排队 |
| 11-18 | 延迟 0.45 秒 | 抓屏队列积压；`BACKLOG_MAX=3` 反压 + `releaseOutputBuffer(true)` |
| 11-18 | 「停一会儿再动，第一下特别拖」 | AVIO 攒 32KB 才写；`-flush_packets 1 -avioflags direct` |
| 11-19 | **帧堆积：延迟突然涨到 2.8 秒、重启 App 才回 21ms** | 出站方向（adb reverse + 手机 socket）是内核缓冲，**没有反压**；编码端一突发（实测 322fps）多出来的帧全塞进去。修法：发送端按 pts 卡节奏（`SEND_LAG_MAX_MS`）、回执连续 3 次超 600ms 就丢到下一个 IDR、平板侧按「帧到达间隔 < 标称 35% 连续 30 帧」判积压；`BACKLOG_MAX` 3→0 让反压落到 ddagrab 而不是本地队列 |
| 11-18 | **跑错包**：一直跑 `dist_new`（00:45 打包），缺 00:59 才加的 3 个参数 | 改用源码直跑 / `dist_v3`。判定方法：日志 `[ffmpeg]` 那行必须同时有 `-rc cbr_ld_hq`、`-flush_packets 1`、`-avioflags direct` |
| 11-18 | 从 DSH 受限 shell 起的进程笔注入 err=5 | 换 danger-full-access 后正常；日志出现 `[inject] PT_PEN 就绪` 即真可用 |

## 四、还没做的（按代价从低到高）

1. **相机定标测一次真延迟** —— 脚本已就位，需要人拍 240fps 视频。**先做这个，否则后面所有优化都是盲调。**
2. **NVIDIA Fast Sync** —— 0 行代码，可能一帧（120Hz 下 ~8ms）。
3. ~~抓屏帧率 100 → 120~~ —— **暂不做，且已与代码注释冲突**：`penpad_h264.py:29-33` 注释写明平板硬解 `c2.qti.avc.decoder` 上限约 112fps，120 会积压、要丢帧压回。要动先复测解码上限。
4. **`iter_aus` 的 AUD 等待** —— 固定 +10~11.4ms，砍它要改两端协议（块长度 + 直喂 MediaCodec）。
5. **`InkOverlay` 光圈 → 本地墨迹** —— 不砍延迟，但「飘」的体感立刻消失。纯 Java，最安全。
6. **副屏自动建/删** —— 驱动 DLL 里有 `\\.\pipe\MTTVirtualDisplayPipe`，脚本已下到 `vdd-setup/scripts/`。
7. 低延迟解码变体 / 分辨率降档 —— 各有 2~3ms，有绿屏风险。

## 五、产物版本现状（这是「统一不了」的核心原因之一）

```
dist/PenPad/               34M (du) / 30.8MiB (988 文件)   ← 唯一出货包，switch_dist.bat 指向它
android/PenPad.apk         64.9KB  versionCode 2 / versionName 1.0.1
versions/_legacy-dist/     dist_old 59M + dist_new 28M + dist_v3 27M（只作归档，别再跑）
versions/                  v1.0-h264-hw / v1.1-60fps / v1.2-pre-slim-223MB / v1.3-slim-24MB
```

**2026-11-19 19:30 收敛**：出货包只有一个，就是 `dist\PenPad\`，用的是新 spec
（numpy / PIL / mss / websockets 全部不进包，78MB → 30.8MiB）。启动冒烟：NVENC、
100fps、ddagrab 正常，日志里 `-tune ull` / `-surfaces 1` / `-flush_packets 1` /
`-avioflags direct` 四个参数齐全。旧包 `dist_old` / `dist_new` / `dist_v3` 已移到
`versions/_legacy-dist/`，`switch_v3.bat` / `switch_new.bat` 已删除，改用 `switch_dist.bat`。

**2026-11-18 01:40 已入库**：`git init` 完成，首个提交 `6444dcf`，tag `v1.3`。
125 个文件 / 2.8MB，只跟源码与文档。
`.gitignore` 排掉：`dist*` `versions` `build*` `tools` `vendor` `ffmpeg-lgpl` `psm/release`
所有图片/视频/`*.yuv`/`*.h264`、日志、`token.txt`、证书、APK。

> 规矩：以后改完先 `git status` 看一眼再提交。要回滚用 `git checkout <文件>`，别再拷目录。

## 六、文档分工（谁管什么，别再重复写）

| 文档 | 管什么 | 注意 |
|---|---|---|
| **STATE.md（本文件）** | 唯一状态口径 | 每次改完更新 |
| [DECISIONS.md](DECISIONS.md) | 已定/已否的架构决定 | 新会话先读，别重开已否方案 |
| [NEXT.md](NEXT.md) | 待办与踩坑记录（历史最全） | 长，按日期读 |
| [LATENCY.md](LATENCY.md) | 延迟逐段拆解 + 优化菜单 | 抬头「34~46ms」是逐段估算，不是实测 |
| [latency/README.md](latency/README.md) | 延迟怎么验（四层方案） | 真数靠这个 |
| [latency/QUICKSTART.md](latency/QUICKSTART.md) | **十分钟照做，相机定标出真数** | 起床先看这个 |
| [SECOND-SCREEN.md](SECOND-SCREEN.md) | 副屏（VDD）全套 | 已验收 |
| [STYLUS-RESEARCH.md](STYLUS-RESEARCH.md) | 笔输入调研 + n 字根因 | 动笔之前先看 |
| [MOBILE-LATENCY-KERNEL.md](MOBILE-LATENCY-KERNEL.md) | 移动端内核级能做什么 + 本机实测 | 别把「锁刷新率」当成内核活 |

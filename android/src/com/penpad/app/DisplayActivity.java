package com.penpad.app;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.Intent;
import android.media.MediaCodec;
import android.media.MediaCodecInfo;
import android.media.MediaCodecList;
import android.media.MediaFormat;
import android.os.Bundle;
import android.text.InputType;
import android.util.Log;
import android.util.TypedValue;
import android.view.Gravity;
import android.view.InputDevice;
import android.view.MotionEvent;
import android.view.Surface;
import android.view.SurfaceHolder;
import android.view.SurfaceView;
import android.view.View;
import android.view.WindowManager;
import android.widget.EditText;
import android.util.Log;
import android.widget.FrameLayout;
import android.widget.TextView;
import android.widget.Toast;

import java.io.BufferedInputStream;
import java.io.DataInputStream;
import java.io.DataOutputStream;
import java.io.IOException;
import java.net.DatagramPacket;
import java.net.DatagramSocket;
import java.net.Inet4Address;
import java.net.InetAddress;
import java.net.InetSocketAddress;
import java.net.InterfaceAddress;
import java.net.NetworkInterface;
import java.net.Socket;
import java.net.SocketTimeoutException;
import java.nio.ByteBuffer;
import java.util.Collections;
import java.util.HashSet;
import java.util.Set;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.LinkedBlockingQueue;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicInteger;
import javax.net.ssl.SSLSocket;

/**
 * H.264 版显示：MediaCodec 硬解直出 SurfaceView，GPU 内部做 YUV->RGB，零 CPU 拷贝。
 *
 * 协议（大端序）：
 *   StreamHeader 16B: magic "PENP" | ver u16 | w u16 | h u16 | fps u16 | codec u8 | rsv 3B
 *   FrameHeader  16B: len u32 | pts_ns u64 | flags u8 (bit0 keyframe) | rsv 3B
 *   Input 25B (设备->PC): type u8 | x f32 | y f32 | pressure f32 | tiltX f32 | tiltY f32 | buttons u32
 */
public class DisplayActivity extends Activity implements SurfaceHolder.Callback {

    private static final String TAG = "PenPad";
    private static final int PORT = 8767;
    private static final int DISCOVERY_PORT = 8768;
    private static final int MAX_OUTBOX = 256;

    // 自动发现的 PC 地址。null 表示还没听到广播，这时退回 127.0.0.1
    // （adb reverse 的老路径）。
    private volatile String discoveredHost = null;
    private volatile int discoveredPort = PORT;
    // 用户手填的电脑地址（右上角「IP」按钮）。非 null 时优先生效，
    // 广播发现不会把它改回去——填了就是填了，直到用户清空。
    // 为什么需要它：UDP 广播在跨网段、公司 WiFi 开 AP 隔离、或者
    // 电脑防火墙吃掉 8768 的时候都收不到，用户只能看到 127.0.0.1。
    private volatile String manualHost = null;
    private volatile int manualPort = PORT;
    // 连上之后就锁住发现结果，不让后续广播来回改。
    // 手机常常同时连着 WiFi 和 USB，PC 两张网卡都在广播，不锁的话
    // 地址会一秒一跳，重连时可能从 USB 切到 WiFi，画面就闪。
    private volatile boolean discoveryLocked = false;
    // 本机 USB 共享网络的网段前缀（如 "10.37.47."）。
    // 命中这个网段说明走的是 USB，优先选它——用户买的就是这条线的低延迟。
    private volatile Set<String> usbPrefixes = null;
    private int consecutiveFails = 0;

    // 只接受手写笔事件，手指/手掌一律丢弃。
    //
    // 小米这类设备即使有硬件掌拒，快速甩笔时手腕压到屏幕仍会产生手指事件，
    // 混进笔迹里就是断线和乱连线。发布版必须是 true（2026-11-17 的教训）。
    //
    // 但「改成 false 用手机测试」那条后门不能留——打包出去的 APK 谁也不会
    // 再改常量。所以这里按系统能力自动退化：设备声明有笔才 pen-only，
    // 手机（没有笔）上允许手指当笔，否则手机打开什么都画不出来。
    // 判定见 onCreate 里的 penOnly。
    private static final boolean PEN_ONLY = true;
    private boolean penOnly = PEN_ONLY;

    // MotionEvent.TOOL_TYPE_PALM 在公开 SDK 里取不到（AOSP 内部值是 5），
    // 这里自己定义一个。
    private static final int TOOL_TYPE_PALM = 5;

    private SurfaceView surfaceView;
    private InkOverlay inkOverlay;
    // 笔尖光圈是否显示（持久化在 SharedPreferences 里）
    private boolean inkOn = true;
    // 画面右上角那个小开关的图标，用来显示当前状态
    private TextView inkToggleView;
    // 连接状态提示。没有它的时候连不上就是纯黑屏，用户根本不知道该干什么。
    private TextView statusView;
    private volatile Surface surface;
    private volatile MediaCodec codec;
    /**
     * 解码器回调线程报上来的异常。回调线程里只做记录，不碰 codec——
     * MediaCodec 的 stop/configure/start 在它自己的回调线程里调用是未定义行为。
     * 真正处理在 runSession 的读流线程，那里有完整的 SPS/PPS/Surface 在手。
     */
    private volatile MediaCodec.CodecException codecError;
    /** 非 CodecException 的「解码器已死」信号（IllegalStateException 等）。 */
    private volatile String codecDeadReason;
    /** 每次 configureCodec 自增。旧解码器迟到的回调按代际丢掉，别污染新实例。 */
    private volatile long codecGeneration = 0L;
    /**
     * 解码器最近一次「有进展」（发来输入 buffer 或吐出一帧）的时刻。
     *
     * 画面卡死但连接还在时，MediaCodec 往往既不报错、也不给输入 buffer：
     * 从外面看就是「明明连着，就是不动」，用户只能点 ↻。用这个时刻算
     * 「多久没动静」是唯一不需要协议改动的判据。空闲桌面时根本没有帧进来，
     * 判据更不会被误触发。
     */
    private volatile long lastCodecProgressMs = 0L;
    /** transient 错误连续次数，有输出就清零。 */
    private final AtomicInteger transientStreak = new AtomicInteger(0);
    /** 正在自恢复：第一帧重新上屏后把提示收起来。 */
    private volatile boolean recovering = false;
    /** 解码器彻底失效（policy 判 FATAL）：让连接线程给用户看对症的提示。 */
    private volatile boolean codecFatal = false;
    /** P3：这次连接是不是走了 TLS（只用于日志/提示，不参与协议）。 */
    private volatile boolean lastWasTls = false;
    /**
     * 已经确认「TLS 走不通」的主机（目前只有 adb reverse 的 127.0.0.1）。
     * 旧版电脑端不认 TLS：握手会被它当成乱码，这条路只能退回明文。
     * 只对回环地址放行——回环在物理上就是那根 USB 线，不是网络。
     */
    private final Set<String> plainFallbackHosts =
            Collections.synchronizedSet(new HashSet<String>());

    private volatile Socket socket;
    private volatile DataOutputStream out;
    private volatile boolean running = false;
    // 「↻ 刷新」按钮按下的标记。设成 true 之后，连接线程下一次走异常
    // 分支时会把它当成「用户主动重置」，跳过 1 秒退避和排查清单，直接重连。
    private volatile boolean refreshRequested = false;
    // 最近一次按刷新的时刻。刷新后两秒内的任何失败都算「还在重置中」，
    // 不弹「连不上电脑」清单——否则用户刚点完就看到那段话，以为点坏了。
    private volatile long lastRefreshAt = 0L;

    // 渲染时间线：把服务端的固定步长 pts 锚到本机的 nanoTime 上。
    // SurfaceFlinger 会按这个时间戳 latch，网络到达的抖动就不会直接变成画面顿挫。
    private volatile boolean timelineAnchored = false;
    private volatile long timelineBaseNs = 0L;
    // 时间线最多只允许排到未来一帧（16ms）。实时流绝不排队：
    // 一旦解码比到达快，时间线就会跑到 now 前面，帧在 SurfaceFlinger 里
    // 干等——用户的感觉就是「刚连上/刚动笔那一下明显延迟，之后又好了」。
    // 超过一帧就重锚回 now，宁可这次显示不等，也不积累。
    private static final long TIMELINE_AHEAD_MAX_NS = 16_000_000L;
    private boolean penDown = false;
    // 最近一次拿到的视频尺寸：屏幕旋转/尺寸变化时要拿它重算黑边比例。
    // 不存的话，竖屏启动、横屏使用就会一直用竖屏那套矩形（触摸整体偏掉）。
    private volatile int videoW = 0;
    private volatile int videoH = 0;
    // 累计发出的笔事件数，用来跟 PC 端的「收到 / 成功 / 失败」对账。
    private int sentTotal = 0;
    // 端到端延迟回执：每 30 帧回一条「这一帧我显示了」给服务端。
    private int latReported = 0;
    // 上一个 move 的发送时刻（纳秒），用于在源头把 move 限速到 ~62.5Hz。
    private long lastMoveNanos = 0;

    // 是否补发 getHistoricalX/Y 里的历史采样点。
    //
    // 默认关。原因：Krita 给小米设备做过专门的 workaround，原话是
    //   "Ignore historic tablet motion events, because they are badly
    //    interpolated, jaggy garbage."
    // 也就是小米笔的历史点插值是坏的。我们原来一直把它们补发进来，
    // 等于把锯齿主动掺进笔迹 —— 快速甩笔时历史点最多（一条 MOVE 最多
    // 带 8 个），所以「甩两笔出 n 字」正好是它最明显的表现。
    //
    // 如果换到非小米的设备、确认历史点是好的，可以把这个打开换更密的笔迹。
    private static final boolean SEND_HISTORY = false;

    private Thread streamThread;
    private Thread writerThread;
    private final LinkedBlockingQueue<Integer> freeInputs = new LinkedBlockingQueue<>();
    private final LinkedBlockingQueue<byte[]> outbox = new LinkedBlockingQueue<>();

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        enterFullscreen();

        FrameLayout root = new FrameLayout(this);
        surfaceView = new SurfaceView(this);
        surfaceView.getHolder().addCallback(this);
        root.addView(surfaceView, new FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT,
                FrameLayout.LayoutParams.MATCH_PARENT));
        // 笔尖覆盖层：画在 SurfaceView 之上，不消费触摸，只负责跟手
        inkOverlay = new InkOverlay(this);
        root.addView(inkOverlay, new FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT,
                FrameLayout.LayoutParams.MATCH_PARENT));
        // 笔尖光圈默认开（它是 0 延迟的锚点），关过的人下次进来还是关的
        // 手填地址要在建按钮之前读出来——「IP」按钮的透明度按它决定
        try {
            manualHost = getSharedPreferences(PREFS, MODE_PRIVATE)
                    .getString(KEY_MANUAL_HOST, null);
            manualPort = getSharedPreferences(PREFS, MODE_PRIVATE)
                    .getInt(KEY_MANUAL_PORT, PORT);
        } catch (Exception ignored) { }
        inkOn = getSharedPreferences(PREFS, MODE_PRIVATE).getBoolean(KEY_INK, true);
        inkOverlay.setOverlayEnabled(inkOn);
        Log.i("PenPadInk", "onCreate inkOn=" + inkOn);
        buildInkToggle(root);
        buildHelpButton(root);
        buildRefreshButton(root);
        buildIpButton(root);
        // 状态提示放最上层，连不上时给用户一句人话
        buildStatusView(root);
        // 屏幕旋转后父容器尺寸会变，必须按新尺寸重算视频矩形；
        // 否则 surfaceView 还是旧的竖屏矩形，触摸坐标会整体偏（2026-11-19 手机实测）。
        root.addOnLayoutChangeListener((v, l, t, r, b, ol, ot, or, ob) -> {
            if (videoW > 0 && videoH > 0
                    && ((r - l) != (or - ol) || (b - t) != (ob - ot))) {
                applyVideoAspect(videoW, videoH);
            }
        });
        surfaceView.setFocusable(true);
        surfaceView.requestFocus();
        setContentView(root);

        // 有笔的设备只收笔；没有笔的手机允许手指当笔（不然屏幕全黑画不动）。
        // "android.hardware.stylus" 是系统声明的硬件能力（没有 PackageManager
        // 常量，SDK 里没这个字段，别去 import 它）。
        penOnly = PEN_ONLY
                && getPackageManager().hasSystemFeature("android.hardware.stylus");
        Log.i("PenPadInk", "penOnly=" + penOnly);

        setStatus(manualHost == null ? "正在寻找电脑…"
                : "正在连接手动地址 " + manualHost);
        running = true;
        // P3：提前把 TLS 上下文建好。第一次初始化要几百毫秒，等建连时才做的话
        // 电脑端「等 TLS 首字节」会超时，把加密连接误判成旧版明文。
        new Thread(new Runnable() {
            @Override
            public void run() {
                TlsClient.warmUp();
            }
        }, "penpad-tls-warmup").start();
        applyPairIntent(getIntent());
        startDiscovery();
        streamThread = new Thread(this::connectLoop, "penpad-stream");
        streamThread.start();
    }

    private void buildStatusView(FrameLayout root) {
        statusView = new TextView(this);
        statusView.setTextColor(0xCCFFFFFF);
        statusView.setTextSize(TypedValue.COMPLEX_UNIT_SP, 15);
        statusView.setGravity(Gravity.CENTER);
        statusView.setPadding(dpi(22), dpi(16), dpi(22), dpi(16));
        statusView.setBackgroundColor(0x99000000);
        // 绝不能消费触摸，否则笔事件会被它吃掉
        statusView.setClickable(false);
        statusView.setFocusable(false);
        statusView.setFocusableInTouchMode(false);
        FrameLayout.LayoutParams lp = new FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.WRAP_CONTENT,
                FrameLayout.LayoutParams.WRAP_CONTENT);
        lp.gravity = Gravity.CENTER;
        root.addView(statusView, lp);
    }

    /**
     * 画面右上角的小开关：点一下开/关笔尖光圈。
     *
     * 为什么做成小按钮而不是设置菜单：这个 App 平时全屏画图，本来没有任何
     * 设置界面；加长按手势又会和「慢慢起笔」撞上（笔按住了就是在画）。
     * 按钮只占右上角 40dp 一块，压在它上面的笔事件会落到按钮上，
     * 其余地方的笔事件照旧直通 SurfaceView。
     */
    private void buildInkToggle(FrameLayout root) {
        TextView b = new TextView(this);
        b.setText(inkOn ? ICON_INK_ON : ICON_INK_OFF);
        b.setTextSize(TypedValue.COMPLEX_UNIT_SP, 17);
        b.setTextColor(0xCCFFFFFF);
        b.setGravity(Gravity.CENTER);
        b.setAlpha(inkOn ? 0.45f : 0.25f);
        b.setBackgroundColor(0x55000000);
        b.setClickable(true);
        // 绝不抢焦点：抢了之后 SurfaceView 收不到笔事件
        b.setFocusable(false);
        b.setFocusableInTouchMode(false);
        b.setOnClickListener(v -> {
            inkOn = !inkOn;
            inkOverlay.setOverlayEnabled(inkOn);
            getSharedPreferences(PREFS, MODE_PRIVATE).edit()
                    .putBoolean(KEY_INK, inkOn).apply();
            ((TextView) v).setText(inkOn ? ICON_INK_ON : ICON_INK_OFF);
            v.setAlpha(inkOn ? 0.45f : 0.25f);
            Log.i("PenPadInk", "toggle -> " + inkOn);
            Toast.makeText(this, inkOn ? "笔尖光圈：开" : "笔尖光圈：关",
                    Toast.LENGTH_SHORT).show();
        });
        // 离边留够：贴边放会落在系统的「边缘手势」区里，点在边缘的
        // 那几下会被返回手势吃掉（实测 14px 离边点不动）。
        FrameLayout.LayoutParams lp = new FrameLayout.LayoutParams(
                dpi(48), dpi(48));
        lp.gravity = Gravity.TOP | Gravity.END;
        lp.topMargin = dpi(20);
        lp.rightMargin = dpi(20);
        root.addView(b, lp);
        inkToggleView = b;
    }

    /**
     * 光圈按钮左边的「?」：打开平板端使用说明。
     *
     * 为什么放在这：App 平时全屏，没有任何设置入口；说明书必须一眼能找到，
     * 又不能抢笔事件。和 ◎ 一样是 48dp 的小按钮，只吃掉它那一小块触摸。
     */
    private void buildHelpButton(FrameLayout root) {
        TextView b = new TextView(this);
        b.setText("?");
        b.setTextSize(TypedValue.COMPLEX_UNIT_SP, 17);
        b.setTextColor(0xCCFFFFFF);
        b.setGravity(Gravity.CENTER);
        b.setAlpha(0.35f);
        b.setBackgroundColor(0x55000000);
        b.setClickable(true);
        // 绝不抢焦点：抢了之后 SurfaceView 收不到笔事件
        b.setFocusable(false);
        b.setFocusableInTouchMode(false);
        b.setOnClickListener(v -> startActivity(
                new Intent(DisplayActivity.this, HelpActivity.class)));
        FrameLayout.LayoutParams lp = new FrameLayout.LayoutParams(
                dpi(48), dpi(48));
        lp.gravity = Gravity.TOP | Gravity.END;
        lp.topMargin = dpi(20);
        // 紧挨着右上角那个 ◎（它自己是 48dp + 20dp 边距）再留 8dp 空隙
        lp.rightMargin = dpi(76);
        root.addView(b, lp);
    }

    /**
     * 右上角第三个按钮：↻ 刷新连接。
     *
     * 为什么要它：画面卡住、或者 App 自己反复重连却回不来的时候，原来只有
     * 「杀进程重开」这一条路。而重开 App 会把 Surface 重建一遍，代价不小。
     * 这个按钮只重置网络会话（关 socket + 重新握手 + 重新要 SPS/PPS），
     * 不动 Activity、不动 Surface，一两秒就能回来。
     *
     * 位置排在「?」左边，同样 48dp，同样不抢焦点——抢了 SurfaceView
     * 就收不到笔事件了。
     */
    private void buildRefreshButton(FrameLayout root) {
        TextView b = new TextView(this);
        b.setText(ICON_REFRESH);
        b.setTextSize(TypedValue.COMPLEX_UNIT_SP, 18);
        b.setTextColor(0xCCFFFFFF);
        b.setGravity(Gravity.CENTER);
        b.setAlpha(0.35f);
        b.setBackgroundColor(0x55000000);
        b.setClickable(true);
        b.setFocusable(false);
        b.setFocusableInTouchMode(false);
        b.setOnClickListener(v -> manualRefresh());
        FrameLayout.LayoutParams lp = new FrameLayout.LayoutParams(
                dpi(48), dpi(48));
        lp.gravity = Gravity.TOP | Gravity.END;
        lp.topMargin = dpi(20);
        lp.rightMargin = dpi(132);
        root.addView(b, lp);
    }

    /**
     * 右上角第四个按钮：「IP」—— 手填电脑地址。
     *
     * 为什么需要：UDP 广播在三种情况下收不到——跨网段、公司/校园 WiFi
     * 开了 AP 隔离、电脑防火墙把 8768 吃了。那时候 App 永远退回
     * 127.0.0.1，用户看到的只是「连不上电脑」，没有任何自救手段。
     * 手填地址是最后一道后门：只要知道电脑 IP，就能连。
     *
     * 同样 48dp、同样不抢焦点（抢了 SurfaceView 收不到笔事件）。
     */
    private void buildIpButton(FrameLayout root) {
        TextView b = new TextView(this);
        b.setText(ICON_IP);
        b.setTextSize(TypedValue.COMPLEX_UNIT_SP, 13);
        b.setTextColor(0xCCFFFFFF);
        b.setGravity(Gravity.CENTER);
        b.setAlpha(manualHost == null ? 0.35f : 0.85f);
        b.setBackgroundColor(0x55000000);
        b.setClickable(true);
        b.setFocusable(false);
        b.setFocusableInTouchMode(false);
        b.setOnClickListener(v -> promptManualHost((TextView) v));
        // 长按：清掉记住的证书指纹。只在「重装电脑后指纹对不上」时用得上，
        // 放在这里是因为屏幕已经被画面占满，没有别的地方放这个低频动作。
        b.setOnLongClickListener(v -> {
            clearPins();
            return true;
        });
        FrameLayout.LayoutParams lp = new FrameLayout.LayoutParams(
                dpi(48), dpi(48));
        lp.gravity = Gravity.TOP | Gravity.END;
        lp.topMargin = dpi(20);
        lp.rightMargin = dpi(188);
        root.addView(b, lp);
    }

    /**
     * 手填地址对话框。
     *
     * 输入格式：_192.168.1.5_ 或 _192.168.1.5:8767_；留空表示恢复自动发现。
     * 存进 SharedPreferences，下次打开 App 还生效——用户手填过一次，
     * 就是这台机器的广播不好使，不该每次重开都让他再填一遍。
     */
    private void promptManualHost(TextView button) {
        final EditText input = new EditText(this);
        input.setHint("例如 192.168.1.5 或 192.168.1.5:8767");
        input.setText(manualHost == null ? "" : manualHost
                + (manualPort == PORT ? "" : ":" + manualPort));
        input.setInputType(InputType.TYPE_CLASS_TEXT);
        new AlertDialog.Builder(this)
                .setTitle("手动指定电脑地址")
                .setMessage("广播连不上时才需要填。\n"
                        + "电脑 IP 在 PenPad 窗口底栏看。\n"
                        + "留空 = 恢复自动发现。")
                .setView(input)
                .setPositiveButton("连接", (d, w) -> {
                    String raw = input.getText().toString().trim();
                    if (raw.isEmpty()) {
                        applyManualHost(null, PORT, button);
                        return;
                    }
                    String host = raw;
                    int port = PORT;
                    int colon = raw.lastIndexOf(':');
                    if (colon > 0) {
                        host = raw.substring(0, colon).trim();
                        try {
                            port = Integer.parseInt(raw.substring(colon + 1).trim());
                        } catch (NumberFormatException e) {
                            port = PORT;
                        }
                    }
                    if (!looksLikeIp(host)) {
                        Toast.makeText(this, "地址格式不对：" + raw,
                                Toast.LENGTH_LONG).show();
                        return;
                    }
                    applyManualHost(host, port, button);
                })
                .setNegativeButton("取消", null)
                .show();
    }

    /** 只认 IPv4 字面量。用正则而不是 InetAddress，避免一次可能的 DNS 查询。 */
    private static boolean looksLikeIp(String s) {
        return s != null && s.matches("^\\d{1,3}(\\.\\d{1,3}){3}$");
    }

    private void applyManualHost(String host, int port, TextView button) {
        manualHost = host;
        manualPort = port;
        try {
            android.content.SharedPreferences.Editor e =
                    getSharedPreferences(PREFS, MODE_PRIVATE).edit();
            if (host == null) {
                e.remove(KEY_MANUAL_HOST).remove(KEY_MANUAL_PORT);
            } else {
                e.putString(KEY_MANUAL_HOST, host);
                e.putInt(KEY_MANUAL_PORT, port);
            }
            e.apply();
        } catch (Exception ignored) { }
        if (button != null) {
            button.setAlpha(host == null ? 0.35f : 0.85f);
        }
        if (host == null) {
            // 清掉手填：回到自动发现，顺便解锁被锁住的地址
            discoveryLocked = false;
            consecutiveFails = 0;
            setStatus("已恢复自动发现，重新寻找电脑…");
        } else {
            discoveryLocked = true;
            setStatus("正在连接 " + host + (port == PORT ? "" : ":" + port) + "…");
        }
        // 立刻掐断当前连接，让 connectLoop 用新地址重来
        refreshRequested = true;
        closeSession();
        Toast.makeText(this, host == null ? "已清空手动地址" : "已设为 " + host,
                Toast.LENGTH_SHORT).show();
    }

    /**
     * 用户按了 ↻：立刻掐断当前会话并马上重连。
     *
     * 三段动作：
     *   1. 打标记，让连接线程知道这次断开是「人按的」，不是网络故障；
     *   2. closeSession() 关掉 socket —— 阻塞在 readFully 的线程会立刻
     *      抛异常醒过来；
     *   3. interrupt() 打断可能正在退避 sleep 的线程。
     *
     * 合并起来的效果：按下去到重新连上，正常在 1 秒以内，
     * 而且全程不会弹「连不上电脑」那一大段提示。
     */
    private void manualRefresh() {
        refreshRequested = true;
        lastRefreshAt = System.currentTimeMillis();
        consecutiveFails = 0;
        setStatus("正在刷新连接…");
        Toast.makeText(this, "刷新连接", Toast.LENGTH_SHORT).show();
        closeSession();
        Thread t = streamThread;
        if (t != null) {
            t.interrupt();
        }
    }

    private float dp(float v) {
        return v * getResources().getDisplayMetrics().density;
    }

    private int dpi(int v) {
        return Math.round(v * getResources().getDisplayMetrics().density);
    }

    private void setStatus(String text) {
        final TextView v = statusView;
        if (v == null) {
            return;
        }
        v.post(() -> {
            v.setText(text);
            v.setVisibility(View.VISIBLE);
        });
    }

    private void hideStatus() {
        final TextView v = statusView;
        if (v == null) {
            return;
        }
        v.post(() -> v.setVisibility(View.GONE));
    }

    /**
     * UDP 发现：PC 每秒往 8768 广播 {@code PENPAD 1 <ip> <port>}。
     *
     * 这条路不需要 adb、不需要开发者选项——插上线、手机上开「USB 共享网络」
     * 就行。听不到广播时（老用户走 adb reverse）退回 127.0.0.1。
     *
     * 为什么不用 Android 官方的 NsdManager：它在 API 34 已弃用，而且会被
     * Android 17 的 Local Network Protection 拦。手写 UDP 更可控。
     */
    private void startDiscovery() {
        Thread t = new Thread(() -> {
            byte[] buf = new byte[256];
            while (running) {
                DatagramSocket ds = null;
                try {
                    ds = new DatagramSocket(null);
                    ds.setReuseAddress(true);
                    ds.bind(new InetSocketAddress(DISCOVERY_PORT));
                    ds.setSoTimeout(3000);
                    while (running) {
                        DatagramPacket p = new DatagramPacket(buf, buf.length);
                        try {
                            ds.receive(p);
                        } catch (SocketTimeoutException te) {
                            continue;   // 3 秒没广播很正常，继续等
                        }
                        String[] got = parseAnnounce(p.getData(), p.getLength());
                        if (got == null) {
                            continue;
                        }
                        String host = got[0];
                        int port = Integer.parseInt(got[1]);
                        if (usbPrefixes == null) {
                            usbPrefixes = detectUsbPrefixes();
                        }
                        if (discoveryLocked) {
                            continue;   // 已经连上并锁定了，后续广播一律忽略
                        }
                        if (usbPrefixes.contains(prefixOf(host))) {
                            // USB 网段的广播直接采纳并锁死：这是我们要的那条路。
                            discoveredHost = host;
                            discoveredPort = port;
                            discoveryLocked = true;
                            Log.i(TAG, "discovered " + host + ":" + port + " (usb, locked)");
                        } else if (discoveredHost == null) {
                            // 还没听到 USB 的，先用别的网卡顶着，但不上锁，
                            // 等 USB 的广播来了会被替换掉。
                            discoveredHost = host;
                            discoveredPort = port;
                            Log.i(TAG, "discovered " + host + ":" + port + " (fallback)");
                        }
                    }
                } catch (Exception e) {
                    if (running) {
                        Log.w(TAG, "discovery: " + e.getMessage());
                        try { Thread.sleep(2000); } catch (InterruptedException ignored) { }
                    }
                } finally {
                    if (ds != null) {
                        ds.close();
                    }
                }
            }
        }, "penpad-discover");
        t.setDaemon(true);
        t.start();
    }

    /** 解析广播包，返回 {@code {ip, port}}，不是我们的包返回 null。 */
    private static String[] parseAnnounce(byte[] data, int len) {
        try {
            String s = new String(data, 0, len, "US-ASCII").trim();
            String[] parts = s.split("\\s+");
            if (parts.length != 4 || !"PENPAD".equals(parts[0])) {
                return null;
            }
            if (Integer.parseInt(parts[1]) != 1) {
                return null;    // 协议版本不对
            }
            int port = Integer.parseInt(parts[3]);
            if (port <= 0 || port > 65535) {
                return null;
            }
            return new String[] {parts[2], String.valueOf(port)};
        } catch (Exception e) {
            return null;
        }
    }

    /** "10.37.47.164" -> "10.37.47." */
    private static String prefixOf(String ip) {
        int i = ip.lastIndexOf('.');
        return i > 0 ? ip.substring(0, i + 1) : "";
    }

    // ---------------- 配对码 ----------------

    private static final String PREFS = "penpad";
    private static final String KEY_TOKEN = "pair_token";
    // 笔尖光圈（本机叠加层）的总开关，默认开。
    private static final String KEY_INK = "ink_overlay";
    // 开关按钮的两个图标。用文字符号，省得为两像素的图标带一套 drawable。
    private static final String ICON_INK_ON = "◎";
    private static final String ICON_INK_OFF = "○";
    // ↻ 刷新连接。用 U+21BB，系统字体一定有，不需要额外图标资源。
    private static final String ICON_REFRESH = "↻";
    // 手填电脑地址（广播不好使时的后门）
    private static final String KEY_MANUAL_HOST = "manual_host";
    private static final String KEY_MANUAL_PORT = "manual_port";
    private static final String ICON_IP = "IP";

    private static boolean isMagic(byte[] m, String s) {
        for (int i = 0; i < 4; i++) {
            if (m[i] != (byte) s.charAt(i)) {
                return false;
            }
        }
        return true;
    }

    /** 把 socket 上剩余的一行读掉（不含已经读走的前 4 字节）。 */
    private static String readAsciiLine(DataInputStream in) throws IOException {
        StringBuilder sb = new StringBuilder();
        while (sb.length() < 64) {
            int c = in.read();
            if (c < 0 || c == '\n') {
                break;
            }
            sb.append((char) c);
        }
        return sb.toString();
    }

    private String loadToken() {
        try {
            return getSharedPreferences(PREFS, MODE_PRIVATE).getString(KEY_TOKEN, null);
        } catch (Exception e) {
            return null;
        }
    }

    private void saveToken(String token) {
        try {
            getSharedPreferences(PREFS, MODE_PRIVATE).edit()
                    .putString(KEY_TOKEN, token).apply();
        } catch (Exception ignored) { }
    }

    private void clearToken() {
        try {
            getSharedPreferences(PREFS, MODE_PRIVATE).edit()
                    .remove(KEY_TOKEN).apply();
        } catch (Exception ignored) { }
    }

    /**
     * 弹框让用户输配对码。
     *
     * 只有 WiFi 连接才会走到这里——USB 直连服务端直接放行，这个框永远不出现。
     * 输入框跑在主线程，网络线程用 latch 等结果。
     */
    private String promptToken() {
        final CountDownLatch latch = new CountDownLatch(1);
        final String[] result = new String[1];
        runOnUiThread(() -> {
            final EditText input = new EditText(this);
            input.setHint("例如 ABCD-1234");
            input.setInputType(InputType.TYPE_CLASS_TEXT
                    | InputType.TYPE_TEXT_FLAG_CAP_CHARACTERS);
            new AlertDialog.Builder(this)
                    .setTitle("需要配对码")
                    .setMessage("配对码显示在电脑上的 PenPad 窗口里。\n"
                            + "（USB 连线不需要，只有 WiFi 连接才要）")
                    .setView(input)
                    .setCancelable(false)
                    .setPositiveButton("连接", (d, w) -> {
                        result[0] = input.getText().toString().trim().toUpperCase();
                        latch.countDown();
                    })
                    .setNegativeButton("取消", (d, w) -> {
                        result[0] = null;
                        latch.countDown();
                    })
                    .show();
        });
        try {
            latch.await(120, TimeUnit.SECONDS);
        } catch (InterruptedException ignored) { }
        String token = result[0];
        if (token != null && !token.isEmpty()) {
            saveToken(token);   // 存下来，下次自动用
        }
        return token;
    }

    /**
     * 找出本机 USB 共享网络的网段前缀。
     *
     * 手机同时连着 WiFi 和 USB 时，PC 两张网卡都会发广播，两边都能收到。
     * 靠接口名（rndis0 / usb0）认出来哪条是 USB，优先用它——USB 的
     * 延迟是亚毫秒级，WiFi 是几十毫秒，用户买的就是这个差别。
     */
    private static Set<String> detectUsbPrefixes() {
        Set<String> out = new HashSet<>();
        try {
            for (NetworkInterface ni : Collections.list(NetworkInterface.getNetworkInterfaces())) {
                if (!ni.isUp()) {
                    continue;
                }
                String name = ni.getName();
                if (!name.startsWith("rndis") && !name.startsWith("usb")) {
                    continue;
                }
                for (InterfaceAddress ia : ni.getInterfaceAddresses()) {
                    InetAddress a = ia.getAddress();
                    if (a instanceof Inet4Address && ia.getNetworkPrefixLength() > 0) {
                        out.add(prefixOf(a.getHostAddress()));
                    }
                }
            }
        } catch (Exception ignored) {
        }
        return out;
    }

    private void enterFullscreen() {
        getWindow().getDecorView().setSystemUiVisibility(
                View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY
                        | View.SYSTEM_UI_FLAG_FULLSCREEN
                        | View.SYSTEM_UI_FLAG_HIDE_NAVIGATION
                        | View.SYSTEM_UI_FLAG_LAYOUT_STABLE
                        | View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN
                        | View.SYSTEM_UI_FLAG_LAYOUT_HIDE_NAVIGATION);
    }

    @Override
    public void onWindowFocusChanged(boolean hasFocus) {
        super.onWindowFocusChanged(hasFocus);
        if (hasFocus) {
            enterFullscreen();
            requestUnbufferedEarly();
        }
    }

    /**
     * 趁还没落笔就把「别合并触摸事件」打开。
     *
     * 原来只在 ACTION_DOWN 里调 requestUnbufferedDispatch —— 但那一笔的
     * DOWN 已经在系统的缓冲里了，改不了；要等下一笔才生效。
     * 表现就是「刚开始输入明显延迟，之后还好」。
     * 所以拿到焦点、拿到 Surface 的时候就先按 source 打开。
     */
    private void requestUnbufferedEarly() {
        try {
            surfaceView.requestUnbufferedDispatch(InputDevice.SOURCE_TOUCHSCREEN);
        } catch (Throwable ignored) { }
    }

    // ---------------- Surface ----------------

    @Override
    public void surfaceCreated(SurfaceHolder holder) {
        setSurface(holder.getSurface());
        requestUnbufferedEarly();
    }

    @Override
    public void surfaceChanged(SurfaceHolder holder, int format, int w, int h) {
        setSurface(holder.getSurface());
    }

    @Override
    public void surfaceDestroyed(SurfaceHolder holder) { setSurface(null); }

    private void setSurface(Surface s) {
        Surface old = this.surface;
        this.surface = s;
        if (s == null || !s.isValid()) {
            return;
        }
        // surfaceCreated 和 surfaceChanged 连续触发时传的是同一个 Surface。
        // 重复调 setOutputSurface 会让解码器重配输出 buffer，格式可能丢失。
        if (old == s) {
            return;
        }
        MediaCodec c = this.codec;
        if (c != null) {
            try {
                c.setOutputSurface(s);
            } catch (Exception e) {
                Log.w(TAG, "setOutputSurface failed: " + e.getMessage());
            }
        }
    }

    /**
     * 把画面塞进一个保持视频比例的框里（letterbox），而不是拉伸铺满。
     *
     * 视频是 16:9，手机屏幕可能是 2.2:1，直接铺满就会横向拉宽——人脸变胖、
     * 圆形变椭圆。用户第一眼就看出来「比例不对」。
     *
     * 这里把 SurfaceView 和笔尖覆盖层同时收成同一个框、居中显示，剩下的
     * 地方留黑边。触摸坐标那边会减掉这个框的偏移，所以笔依然是对齐的。
     */
    private void applyVideoAspect(final int w, final int h) {
        if (w <= 0 || h <= 0) {
            return;
        }
        videoW = w;
        videoH = h;
        surfaceView.post(() -> {
            View parent = (View) surfaceView.getParent();
            if (parent == null) {
                return;
            }
            int pw = parent.getWidth();
            int ph = parent.getHeight();
            if (pw <= 0 || ph <= 0) {
                return;
            }
            float videoRatio = (float) w / h;
            float parentRatio = (float) pw / ph;
            int nw;
            int nh;
            if (videoRatio > parentRatio) {
                // 视频比屏幕更宽：贴满宽度，上下留黑边
                nw = pw;
                nh = Math.max(1, Math.round(pw / videoRatio));
            } else {
                // 视频比屏幕更窄：贴满高度，左右留黑边
                nh = ph;
                nw = Math.max(1, Math.round(ph * videoRatio));
            }
            for (View v : new View[] {surfaceView, inkOverlay}) {
                if (v == null) {
                    continue;
                }
                FrameLayout.LayoutParams lp = (FrameLayout.LayoutParams) v.getLayoutParams();
                if (lp.width == nw && lp.height == nh) {
                    continue;
                }
                lp.width = nw;
                lp.height = nh;
                lp.gravity = Gravity.CENTER;
                v.setLayoutParams(lp);
            }
            Log.i(TAG, "aspect " + w + "x" + h + " -> " + nw + "x" + nh
                    + " (parent " + pw + "x" + ph + ")");
        });
    }

    private static float clamp01(float v) {
        return v < 0f ? 0f : (v > 1f ? 1f : v);
    }

    // ---------------- 连接与解码 ----------------

    /**
     * 扫码绑定：penpad://connect?host=1.2.3.4&port=8767&token=ABCD-EFGH
     *
     * 拿到地址就直接钉住，跳过 UDP 发现——防火墙拦广播时这是唯一能进去的路。
     */
    private void applyPairIntent(Intent it) {
        if (it == null || it.getData() == null) {
            return;
        }
        android.net.Uri u = it.getData();
        if (!"penpad".equals(u.getScheme())) {
            return;
        }
        String host = u.getQueryParameter("host");
        if (host == null || host.isEmpty()) {
            return;
        }
        int port = PORT;
        try {
            String ps = u.getQueryParameter("port");
            if (ps != null && !ps.isEmpty()) {
                port = Integer.parseInt(ps);
            }
        } catch (Exception ignored) { }
        String token = u.getQueryParameter("token");
        if (token != null && !token.isEmpty()) {
            saveToken(token.trim().toUpperCase());
        }
        discoveredHost = host;
        discoveredPort = port;
        discoveryLocked = true;
        Log.i(TAG, "paired via QR: " + host + ":" + port);
        setStatus("已扫码绑定 " + host);
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        setIntent(intent);
        String before = discoveredHost;
        applyPairIntent(intent);
        // 换了另一台电脑：掐断现有连接，让循环立刻用新地址重连
        if (discoveredHost != null && !discoveredHost.equals(before)) {
            try {
                Socket s = socket;
                if (s != null) {
                    s.close();
                }
            } catch (Exception ignored) { }
        }
    }

    /**
     * 一条明文 TCP 连接（TLS 就包在它上面）。
     *
     * 抽出来是为了「TLS 失败后换一条新连接重试」——TLS 握手失败时那条
     * socket 里已经掺进了 ClientHello 和对端的明文回应，没法回退成明文用，
     * 只能关掉重连。
     */
    private Socket plainConnect(String host, int port) throws IOException {
        Socket s = new Socket();
        try {
            s.connect(new InetSocketAddress(host, port), 2000);
            s.setTcpNoDelay(true);
            s.setSoTimeout(0);
            return s;
        } catch (IOException e) {
            try { s.close(); } catch (Exception ignored) { }
            throw e;
        }
    }

    /**
     * P3：建连 = TCP + TLS + 指纹校验。
     *
     * 三条规矩：
     *   1. 指纹没见过 → 记住（TOFU）。第一次连接本来就没有可比的东西。
     *   2. 指纹和记住的不一样 → 弹窗问用户，**默认拒绝**，而且绝不悄悄降级成明文。
     *   3. TLS 握手失败 → 只有回环（adb reverse，物理 USB）允许退回明文。
     *      走 WiFi 的时候不退回——那是把加密关掉换可用性，等于没有 P3。
     */
    private Socket openTransport(String host, int port) throws IOException {
        if (plainFallbackHosts.contains(host)) {
            lastWasTls = false;
            return plainConnect(host, port);
        }
        Socket raw = plainConnect(host, port);
        SSLSocket tls;
        try {
            tls = TlsClient.wrap(raw, host, port);
        } catch (IOException handshakeFailed) {
            try { raw.close(); } catch (Exception ignored) { }
            if (isUsbLoopback(host)) {
                Log.w(TAG, "TLS 握手失败（" + handshakeFailed.getMessage()
                        + "），回环连接退回明文");
                plainFallbackHosts.add(host);
                lastWasTls = false;
                return plainConnect(host, port);
            }
            throw handshakeFailed;
        }

        String fp = TlsClient.peerFingerprint(tls);
        String saved = pinFor(host);
        if (saved == null) {
            savePin(host, fp);
            Log.i(TAG, "第一次连 " + host + "，记住证书指纹 " + fp);
        } else if (!saved.equalsIgnoreCase(fp)) {
            Log.w(TAG, "证书指纹变了：" + saved + " -> " + fp);
            if (!confirmNewPin(host, saved, fp)) {
                try { tls.close(); } catch (Exception ignored) { }
                throw new IOException("证书指纹不被信任");
            }
            savePin(host, fp);
        }
        lastWasTls = true;
        return tls;
    }

    private static boolean isUsbLoopback(String host) {
        return "127.0.0.1".equals(host) || "localhost".equals(host);
    }

    private static final String KEY_TLS_PIN = "tls_pin_";

    private android.content.SharedPreferences prefs() {
        return getSharedPreferences(PREFS, MODE_PRIVATE);
    }

    private String pinFor(String host) {
        String v = prefs().getString(KEY_TLS_PIN + host, null);
        return (v == null || v.isEmpty()) ? null : v;
    }

    private void savePin(String host, String fp) {
        prefs().edit().putString(KEY_TLS_PIN + host, fp).apply();
    }

    /** 长按「IP」按钮用：把记住的指纹全清掉（重装电脑之后的自救）。 */
    private void clearPins() {
        int n = 0;
        for (String k : prefs().getAll().keySet()) {
            if (k.startsWith(KEY_TLS_PIN)) {
                prefs().edit().remove(k).apply();
                n++;
            }
        }
        Toast.makeText(this, n > 0 ? "已清除 " + n + " 个证书信任" : "没有记住的证书",
                Toast.LENGTH_SHORT).show();
    }

    /**
     * 指纹变了：问用户。
     *
     * 必须问，而且不能默认信任——「电脑重装了」和「有人在中间」在协议层
     * 长得一模一样。默认拒绝 + 明确给出两个指纹，用户自己判断。
     */
    private boolean confirmNewPin(final String host, final String oldFp, final String newFp) {
        final boolean[] trust = new boolean[1];
        final CountDownLatch latch = new CountDownLatch(1);
        runOnUiThread(() -> {
            new AlertDialog.Builder(this)
                    .setTitle("电脑的证书变了")
                    .setMessage("这台电脑（" + host + "）的证书指纹和上次不一样。\n\n"
                            + "重装 PenPad、换电脑都会这样——那是正常的，点信任。\n"
                            + "如果你没动过电脑，那可能是有人在中间冒充它，别信。\n\n"
                            + "上次：" + TlsClient.shorten(oldFp) + "\n"
                            + "这次：" + TlsClient.shorten(newFp))
                    .setCancelable(false)
                    .setPositiveButton("是我自己重装的，信任", (d, w) -> {
                        trust[0] = true;
                        latch.countDown();
                    })
                    .setNegativeButton("不连", (d, w) -> {
                        trust[0] = false;
                        latch.countDown();
                    })
                    .show();
        });
        try {
            latch.await(120, TimeUnit.SECONDS);
        } catch (InterruptedException ignored) { }
        return trust[0];
    }

    private void connectLoop() {
        while (running) {
            try {
                // 优先级：手填 > 广播发现 > localhost（兼容 adb reverse）。
                // 手填排第一是有意的——用户手填就是广播不好使的时候。
                String host = manualHost;
                int port = manualPort;
                if (host == null) {
                    host = discoveredHost;
                    port = discoveredPort;
                }
                if (host == null) {
                    host = "127.0.0.1";
                    port = PORT;
                }
                Socket s = openTransport(host, port);
                socket = s;
                out = new DataOutputStream(s.getOutputStream());
                Log.i(TAG, "connected to " + host + ":" + port
                        + (lastWasTls ? " (TLS)" : " (明文)"));
                consecutiveFails = 0;
                discoveryLocked = true;
                setStatus("握手中…");

                DataInputStream in = new DataInputStream(
                        new BufferedInputStream(s.getInputStream(), 256 * 1024));
                runSession(in);
            } catch (Exception e) {
                // 用户按 ↻ 掐断的，和网络自己断的，必须分开处理：
                // 前者是「我要求重来」，不该弹排查清单、也不该退避等待。
                final boolean requested = refreshRequested;
                refreshRequested = false;
                // 刷新后 2 秒内算同一个「重置动作」的延续，别把它拆成
                // 一次刷新 + 一次「网络故障」。
                final boolean manual = requested
                        || (System.currentTimeMillis() - lastRefreshAt < 2000L);
                if (running) {
                    if (codecFatal) {
                        // 解码器坏了不是网络问题，别让用户去查数据线、查 USB 共享。
                        codecFatal = false;
                        setStatus("解码器异常（可能被其他播放器占用），正在重连…");
                        Log.w(TAG, "codec fatal, reconnect whole session");
                    } else if (manual) {
                        Log.i(TAG, "manual refresh -> reconnect now");
                        consecutiveFails = 0;
                        setStatus("正在重新连接…");
                    } else {
                        Log.w(TAG, "stream error: " + e.getMessage());
                        int fails = ++consecutiveFails;
                        // 连续失败几次才解锁重新发现：一次网络抖动不该把
                        // 已经锁定的 USB 地址丢掉。
                        if (fails >= 3) {
                            discoveryLocked = false;
                            consecutiveFails = 0;
                            Log.i(TAG, "discovery unlocked, will re-scan");
                        }
                        showConnectHint(fails, e);
                        // 原来是一整段 sleep(1000)，按刷新键得等满一秒。
                        // 切成 10 片，每片看一眼有没有新的刷新请求。
                        for (int i = 0; i < 10 && !refreshRequested; i++) {
                            try { Thread.sleep(100); }
                            catch (InterruptedException ignored) { break; }
                        }
                    }
                }
            } finally {
                closeSession();
            }
        }
    }

    /**
     * 连不上时给用户看的人话。
     *
     * 第一次失败只说「重试中」，连试两次才把排查清单摊出来——否则网线
     * 抖一下屏幕上就糊一大段字，反而吓人。
     */
    private void showConnectHint(int fails, Exception cause) {
        String msg = cause == null ? "" : String.valueOf(cause.getMessage());
        if (msg.contains("证书指纹不被信任")) {
            // 别让用户去查数据线——问题在信任，不在网络。
            setStatus("电脑的证书和上次不一样，已拒绝连接。\n\n"
                    + "如果是你自己重装的 PenPad，长按右上角「IP」清掉旧信任再连。");
            return;
        }
        if (msg.contains("加密")) {
            setStatus("电脑要求加密连接，但握手没成功。\n\n"
                    + "确认电脑和平板上的 PenPad 都是最新版本。");
            return;
        }
        if (fails >= 2) {
            setStatus("连不上电脑\n\n"
                    + "1. 数据线是能传数据的那种吗（不是纯充电线）\n"
                    + "2. 手机上开了「USB 共享网络」吗\n"
                    + "3. 电脑上的 PenPad 在运行吗\n"
                    + "4. 还不行就点右上角的 IP，手动填电脑地址");
        } else {
            setStatus("连接断开，重试中…");
        }
    }

    private void runSession(DataInputStream in) throws Exception {
        byte[] magic = new byte[4];
        in.readFully(magic);

        // 服务端要求配对码时先发 "PENAUTH\n"（只对非 USB 网段）。
        // USB 直连是物理线，服务端直接给 "PENP"，这里一眼就跳过了。
        if (isMagic(magic, "PENA")) {
            readAsciiLine(in);          // 吃掉 "UTH\n"
            String token = loadToken();
            if (token == null) {
                setStatus("需要配对码，请在电脑的 PenPad 窗口查看");
                token = promptToken();
                if (token == null || token.isEmpty()) {
                    throw new IOException("配对取消");
                }
            }
            out.write(("PENAUTH " + token + "\n").getBytes("US-ASCII"));
            out.flush();
            in.readFully(magic);
            if (isMagic(magic, "PENF")) {
                readAsciiLine(in);      // 吃掉 "AIL\n"
                clearToken();
                Log.w(TAG, "配对码不对，已清掉本地保存的");
                throw new IOException("配对失败");
            }
        }

        if (isMagic(magic, "PENT")) {
            readAsciiLine(in);   // 吃掉行尾的 "LS"，剩下的交给提示
            throw new IOException("电脑要求加密连接（PENTLS）");
        }
        if (!isMagic(magic, "PENP")) {
            throw new IOException("bad magic");
        }
        int version = in.readUnsignedShort();
        int width = in.readUnsignedShort();
        int height = in.readUnsignedShort();
        int fps = in.readUnsignedShort();
        in.readUnsignedByte();
        in.skipBytes(3);
        Log.i(TAG, "stream " + width + "x" + height + "@" + fps + " v" + version);
        applyVideoAspect(width, height);
        hideStatus();

        // SPS/PPS：单独读出来，configure 时作为 csd-0 / csd-1 传给解码器。
        int spsLen = in.readInt();
        byte[] sps = new byte[spsLen];
        in.readFully(sps);
        int ppsLen = in.readInt();
        byte[] pps = new byte[ppsLen];
        in.readFully(pps);
        Log.i(TAG, "SPS=" + spsLen + " PPS=" + ppsLen);

        Surface target = awaitSurface();
        // 上一会话的解码器可能还有迟到回调：先换代，再清队列。
        codecGeneration++;
        freeInputs.clear();
        outbox.clear();
        timelineAnchored = false;   // 新会话的 pts 从 0 重来，时间线要重锚
        // 失败信号一律不带进新会话：否则上一次的残留会让刚建好的解码器
        // 立刻被判「又坏了」，一路重建到上限，画面反而永远起不来。
        codecError = null;
        codecDeadReason = null;
        lastCodecProgressMs = System.currentTimeMillis();
        transientStreak.set(0);
        recovering = false;
        codecFatal = false;
        // 本会话已经重建过几次解码器（异常自恢复的预算）
        int rebuilds = 0;

        MediaCodec mc = configureCodec(width, height, fps, target, sps, pps);
        codec = mc;
        startWriter();

        byte[] scratch = new byte[256 * 1024];
        // 正在「丢到下一个关键帧」的追赶状态
        boolean waitingKey = false;
        // 帧到达节奏检测：上一帧到达时刻（微秒）+ 连续「到得太密」的帧数
        long lastArriveUs = 0;
        int denseCount = 0;
        try {
            while (running) {
                int len = in.readInt();
                long ptsNs = in.readLong();
                int flags = in.readUnsignedByte();
                in.skipBytes(3);
                if (len <= 0 || len > 16 * 1024 * 1024) {
                    throw new IOException("bad frame length " + len);
                }
                if (len > scratch.length) scratch = new byte[len];
                in.readFully(scratch, 0, len);

                boolean isKey = (flags & 1) != 0;

                // ---------------- 解码器异常自恢复 ----------------
                // 三类信号统一在这里判：CodecException（fatal/recoverable/
                // transient）、IllegalStateException（解码器已死）、以及
                // 「连着 3 秒没有一点动静」（画面卡死但 socket 还活着）。
                //
                // 这个检查必须放在「读下一帧之后、喂帧之前」：读帧是阻塞的，
                // 放在前面的话解码器坏了也没人发现；放在后面喂帧时才发现，
                // 这一帧就白丢一个输入 buffer（异步模式吞 buffer = 后面花屏）。
                if (codecFailurePending()) {
                    MediaCodec.CodecException err = codecError;
                    boolean hasErr = (err != null) || (codecDeadReason != null);
                    CodecRecoveryPolicy.Action action = CodecRecoveryPolicy.decide(
                            hasErr,
                            err != null && err.isRecoverable(),
                            err != null && err.isTransient(),
                            // MediaCodec 没有 isFatal()：既不可恢复也不 transient
                            // 就是文档定义的 fatal。
                            err != null && !err.isRecoverable() && !err.isTransient(),
                            transientStreak.get(),
                            rebuilds,
                            codecNoProgressMs());
                    if (action == CodecRecoveryPolicy.Action.NONE) {
                        // 偶发 transient：记一次，继续喂，不惊动用户。
                        transientStreak.incrementAndGet();
                        codecError = null;
                        codecDeadReason = null;
                    } else if (action == CodecRecoveryPolicy.Action.FATAL) {
                        String why = takeCodecFailureReason();
                        codecFatal = true;
                        throw new IOException("解码器无法自恢复: " + why);
                    } else {
                        String why = takeCodecFailureReason();
                        rebuilds++;
                        Log.w(TAG, "codec 自恢复 #" + rebuilds + "：" + why);
                        setStatus("解码器异常，正在自恢复 " + rebuilds + "/"
                                + CodecRecoveryPolicy.MAX_REBUILDS + "…");
                        mc = rebuildCodec(mc, width, height, fps, target, sps, pps);
                        // 新解码器没有参考帧，必须从下一个 IDR 起解，否则
                        // 直接把 P 帧喂进去只会得到一屏马赛克。
                        waitingKey = true;
                        recovering = true;
                        lastArriveUs = 0;
                        denseCount = 0;
                        continue;   // 当前这一帧丢掉，从下一个关键帧重来
                    }
                }

                // 第二道积压检测：看「帧到得多密」。
                //
                // 第一道（喂不进解码器）只抓得到解码器自己在排队。可积压最常
                // 待的地方更靠上游——adb / 手机 socket 的接收缓冲。那是内核缓冲，
                // 没有反压：服务端一突发（实测编码端吐过 322fps），或者 App 被
                // 切到后台几秒，多出来的帧就躺在那儿。之后 App 解多快、它就按
                // 多快补，永远补不回来——实测焊死在 2.8 秒，重启 App 才回 22ms。
                // 这种时候解码器一点都不忙，freeInputs 永远有货，第一道不会响。
                //
                // 但「在排空缓冲」有个骗不了人的特征：帧会**成串**到达。
                // 直播中帧间隔 ≈ 1/FPS（本机 10ms），排空时只有 0.1~2ms。
                // 连续 30 帧都不到标称间隔的 35%（≈100ms 的连珠帧），就认定在排空，
                // 直接跳到下一个 IDR 把这条队清掉（跳非关键帧不会花屏，只停一下）。
                // 门槛压这么低是为了不冤枉「编码端就是快」的情况：只有连续成串
                // 才是缓冲的特征，偶尔两三帧挨在一起不算。
                long arriveUs = System.nanoTime() / 1000L;
                long nominalUs = Math.max(1L, 1_000_000L / Math.max(1, fps));
                if (lastArriveUs != 0 && !waitingKey) {
                    long gapUs = arriveUs - lastArriveUs;
                    if (gapUs < nominalUs * 35 / 100) {
                        if (++denseCount >= 30) {
                            denseCount = 0;
                            waitingKey = true;
                            Log.w(TAG, "socket backlog: 帧间隔只剩 " + gapUs
                                    + "us（标称 " + nominalUs
                                    + "us），丢到下一个关键帧");
                        }
                    } else {
                        denseCount = 0;
                    }
                }
                lastArriveUs = arriveUs;

                // 积压检测（2026-11-19 手机实测）：喂不进去就说明解码器在排队。
                // 服务端发 100fps、手机解码上限也就 100fps 上下——只要积压过一次
                // （桌面剧变时编码端会瞬间吐 160~300fps），多出来的帧就永远排在
                // 前面，延迟像被焊住一样停在某个数上（实测 3.6 秒，重启 App 才回
                // 22ms）。所以要有「喂不进去就丢到下一个 IDR」的追赶。
                //
                // 阈值必须给够：20ms 太敏感——解码一帧本来就要 9~13ms，加上
                // SurfaceFlinger 排队，偶尔一次就超 20ms。误判的代价是丢掉后面
                // 所有帧、等到 1.2 秒后的 IDR，用户看到的就是「有概率卡一下」。
                // 实测 17:25:20 触发过一次，前后帧间隔 990ms。改成 100ms：
                // 只有真的排起队（>100ms）才丢，正常抖动就正常喂。
                Integer index = freeInputs.poll(waitingKey ? 0 : 100,
                        TimeUnit.MILLISECONDS);
                if (index == null) {
                    if (!waitingKey) {
                        waitingKey = true;
                        Log.w(TAG, "decoder backlog: dropping to next keyframe");
                    }
                    continue;
                }
                if (waitingKey && !isKey) {
                    freeInputs.offer(index);
                    continue;
                }
                waitingKey = false;
                // 关键：任何失败路径都必须把 index 还回 freeInputs。
                // 吞掉一个输入 buffer，解码器跑一会儿就没有可用 buffer 了，
                // 输出就会变成绿条/花屏（异步模式的经典坑）。
                boolean queued = false;
                try {
                    ByteBuffer buf = mc.getInputBuffer(index);
                    if (buf == null) {
                        Log.w(TAG, "getInputBuffer null, returning index " + index);
                    } else if (len > buf.capacity()) {
                        Log.w(TAG, "frame too large " + len + " > " + buf.capacity());
                    } else {
                        buf.clear();
                        buf.put(scratch, 0, len);
                        int mfFlags = ((flags & 1) != 0)
                                ? MediaCodec.BUFFER_FLAG_KEY_FRAME : 0;
                        mc.queueInputBuffer(index, 0, len, ptsNs / 1000, mfFlags);
                        queued = true;
                    }
                } catch (MediaCodec.CodecException e) {
                    // 解码器在 queueInputBuffer 这一侧报错：交给主循环按
                    // fatal / recoverable / transient 分类处理。
                    Log.w(TAG, "queueInputBuffer CodecException: " + e.getMessage());
                    codecError = e;
                } catch (IllegalStateException e) {
                    // 「codec not in Executing state」：解码器已经废了，
                    // 之前只打日志，结果是画面冻住、连接还在、用户只能点 ↻。
                    Log.w(TAG, "queueInputBuffer IllegalState: " + e.getMessage());
                    reportCodecDead("queueInputBuffer: " + e.getMessage());
                } catch (Exception e) {
                    Log.w(TAG, "queueInputBuffer failed: " + e.getMessage());
                }
                if (!queued) {
                    freeInputs.offer(index);
                }
            }
        } finally {
            codec = null;
            codecError = null;
            codecDeadReason = null;
            recovering = false;
            try { mc.stop(); } catch (Exception ignored) { }
            try { mc.release(); } catch (Exception ignored) { }
            stopWriter();
        }
    }

    private Surface awaitSurface() throws IOException {
        long deadline = System.currentTimeMillis() + 5000;
        while (System.currentTimeMillis() < deadline) {
            Surface s = surface;
            if (s != null && s.isValid()) return s;
            try { Thread.sleep(50); } catch (InterruptedException ignored) { }
        }
        throw new IOException("no valid surface");
    }

    /** 这一轮有没有解码器失败信号（怎么处理由 CodecRecoveryPolicy 决定）。 */
    private boolean codecFailurePending() {
        return codecError != null
                || codecDeadReason != null
                || codecNoProgressMs() >= CodecRecoveryPolicy.STALL_MS;
    }

    /** 解码器已经多少毫秒没动静了（还没起来的时候返回 0，别一上来就判死）。 */
    private int codecNoProgressMs() {
        long last = lastCodecProgressMs;
        if (last == 0L) {
            return 0;
        }
        long d = System.currentTimeMillis() - last;
        return d > Integer.MAX_VALUE ? Integer.MAX_VALUE : (int) d;
    }

    /** 解码器有进展就盖个时间戳（只在回调线程和读流线程里调）。 */
    private void markCodecProgress() {
        lastCodecProgressMs = System.currentTimeMillis();
    }

    /** 非 CodecException 的死亡信号（IllegalStateException 等），保留第一条。 */
    private void reportCodecDead(String reason) {
        if (codecDeadReason == null) {
            codecDeadReason = reason;
        }
    }

    /** 取走失败原因（并清掉信号），只用于日志和提示。 */
    private String takeCodecFailureReason() {
        MediaCodec.CodecException e = codecError;
        codecError = null;
        if (e != null) {
            return "CodecException(code=" + e.getErrorCode() + "): " + e.getMessage();
        }
        String dead = codecDeadReason;
        codecDeadReason = null;
        if (dead != null) {
            return dead;
        }
        return "解码器 " + codecNoProgressMs() + "ms 无任何动静";
    }

    /**
     * 原地换一个解码器：同一个 socket、同一路码流，从下一个 IDR 接着解。
     *
     * 为什么不直接断连接重来：重连要走「关 socket → 重新 accept → 重新发
     * 参数集 → 编码端重开」整条路，用户看到的是画面黑一两秒；而换解码器
     * 只需要几十毫秒，画面只是停在最后一帧（本来也冻住了）。
     */
    private MediaCodec rebuildCodec(MediaCodec old, int width, int height, int fps,
                                    Surface target, byte[] sps, byte[] pps) throws IOException {
        // 先把代际号作废，再动旧实例：释放的瞬间它可能还会吐出最后一两个
        // 回调，那时代际号还没变，会让旧的输入 buffer index 混进新实例。
        codecGeneration++;
        // 输入 buffer 队列属于旧实例，必须清空——新实例的 index 是另一套，
        // 混着用会直接死锁在「等一个永远不会返回的输入 buffer」上。
        freeInputs.clear();
        markCodecProgress();
        transientStreak.set(0);
        codec = null;
        if (old != null) {
            try { old.stop(); } catch (Exception ignored) { }
            try { old.release(); } catch (Exception ignored) { }
        }
        MediaCodec mc = configureCodec(width, height, fps, target, sps, pps);
        codec = mc;
        return mc;
    }

    private MediaCodec configureCodec(int width, int height, int fps, Surface target,
                                      byte[] sps, byte[] pps) throws IOException {
        // 硬解直出 SurfaceView：YUV 直接进 Surface，GPU 内部转 RGB，零 CPU 拷贝。
        // 这是 Moonlight 的做法，也是延迟最低的路径。
        //
        // 解码器不能写死："c2.qti.avc.decoder" 是高通的代号，麒麟（OMX.hisi.*）、
        // 联发科、三星上都不存在。写死的结果是悄悄掉进 c2.android 软件解码——
        // 1080p@100 软解一定跟不上，用户看到的就是幻灯片。
        // 所以这里扫一遍系统里的 H.264 解码器，挑厂商硬件，软件只做兜底。
        MediaCodec mc = createBestAvcDecoder();
        String codecName = mc.getName();

        MediaFormat format = MediaFormat.createVideoFormat("video/avc", width, height);

        // 显式给参数集。只靠码流里的 SPS/PPS，部分高通硬解器会解出色度错乱（整屏绿）。
        try {
            format.setByteBuffer("csd-0", ByteBuffer.wrap(sps));
            format.setByteBuffer("csd-1", ByteBuffer.wrap(pps));
        } catch (Exception e) {
            Log.w(TAG, "set csd failed: " + e.getMessage());
        }

        // KEY_LOW_LATENCY 不是所有解码器都认：华为麒麟的 OMX 解码器收到这个键
        // 直接在 configure 阶段返回 0x80001001（OMX_ErrorUndefined），整条流起不来。
        // 只对已知支持它的解码器（高通 c2 / AOSP 软解）开，别拿厂商解码器赌。
        boolean supportsLowLatency = codecName.startsWith("c2.qti")
                || codecName.startsWith("c2.android");
        if (supportsLowLatency
                && android.os.Build.VERSION.SDK_INT >= android.os.Build.VERSION_CODES.R) {
            try {
                format.setInteger(MediaFormat.KEY_LOW_LATENCY, 1);
                Log.i(TAG, "KEY_LOW_LATENCY enabled");
            } catch (Exception e) {
                Log.w(TAG, "low latency not supported: " + e.getMessage());
            }
        } else {
            Log.i(TAG, "skip KEY_LOW_LATENCY for " + codecName);
        }
        // 告诉解码器目标帧率，它按这个节奏工作，少缓冲。
        trySet(format, MediaFormat.KEY_OPERATING_RATE, fps);
        trySet(format, MediaFormat.KEY_PRIORITY, 0);

        // 代际：重建解码器之后，旧实例可能还有一两个排队中的回调迟到。
        // 不认代际的话，旧解码器的一条错误/输入 buffer 会把刚建好的新实例
        // 一起带坏（输入 buffer index 还是旧实例的，喂进去就是死锁）。
        final long gen = ++codecGeneration;
        mc.setCallback(new MediaCodec.Callback() {
            @Override
            public void onInputBufferAvailable(MediaCodec c, int index) {
                if (gen != codecGeneration) return;
                markCodecProgress();
                freeInputs.offer(index);
            }

            @Override
            public void onOutputBufferAvailable(MediaCodec c, int index,
                                                MediaCodec.BufferInfo info) {
                if (gen != codecGeneration) {
                    try { c.releaseOutputBuffer(index, false); } catch (Exception ignored) { }
                    return;
                }
                // 有输出了：卡死计时和 transient 连击都清零。
                markCodecProgress();
                transientStreak.set(0);
                if (recovering) {
                    recovering = false;
                    hideStatus();   // 自恢复成功，不用再留着那句提示
                }
                // 直出 Surface：render=true 把帧直接推给 SurfaceView 显示。
                boolean render = DisplayActivity.this.surface != null
                        && DisplayActivity.this.surface.isValid();
                if (!render) {
                    try { c.releaseOutputBuffer(index, false); } catch (Exception ignored) { }
                    return;
                }
                try {
                    // 立即上屏（render=true），不再按时间戳排队。
                    //
                    // 之前用的是 releaseOutputBuffer(index, targetNs)，把服务端
                    // 那根 pts 时间线交给 SurfaceFlinger，由它按「该显示的钟点」
                    // latch。理论上能吃掉网络抖动，实测却把延迟攒到了 0.45 秒
                    // （平板上显示的时钟比电脑慢半秒）。
                    //
                    // 原因：时间线假设「帧按 10ms 一帧均匀到达」。实际编码端
                    // 在 57~134fps 之间抖，帧是成串到的；成串的帧一起投进
                    // SurfaceFlinger，它每个 vsync 只消化一帧，队列只进不出。
                    // MediaCodec 那边 ack 还是 20ms（release 立刻返回），
                    // 所以日志上看着一切正常，延迟却全藏在显示队列里。
                    //
                    // 画画的跟手性 > 节奏完美。宁可偶尔丢一帧，也不能攒延迟。
                    c.releaseOutputBuffer(index, true);
                } catch (MediaCodec.CodecException e) {
                    Log.w(TAG, "releaseOutputBuffer CodecException: " + e.getMessage());
                    codecError = e;
                } catch (IllegalStateException e) {
                    Log.w(TAG, "releaseOutputBuffer IllegalState: " + e.getMessage());
                    reportCodecDead("releaseOutputBuffer: " + e.getMessage());
                } catch (Exception ignored) { }

                // 回执：把刚上屏那一帧的 pts（毫秒）发回服务端。
                // 用 pts 而不是本地时间戳——pts 是服务端自己编的号，
                // 回传它就不需要两台机器对表（对表还要一次往返，反而更不准）。
                // 30 帧一条（100fps 下 0.3 秒一条），对带宽和输入通道都无感。
                if ((++latReported % 30) == 0) {
                    sendLatencyReport(info.presentationTimeUs / 1000L);
                }
            }

            @Override
            public void onError(MediaCodec c, MediaCodec.CodecException e) {
                if (gen != codecGeneration) {
                    Log.w(TAG, "stale codec error ignored: " + e.getMessage());
                    return;
                }
                // 这里不在回调线程里动 codec：只把异常交给读流线程，
                // 由它按 fatal / recoverable / transient 决定重建还是断开。
                Log.e(TAG, "codec error: recoverable=" + e.isRecoverable()
                        + " transient=" + e.isTransient()
                        + " msg=" + e.getMessage());
                codecError = e;
            }

            @Override
            public void onOutputFormatChanged(MediaCodec c, MediaFormat f) {
                Log.i(TAG, "output format: " + f);
            }
        });

        try {
            mc.configure(format, target, null, 0);
            mc.start();
        } catch (Exception e) {
            try { mc.release(); } catch (Exception ignored) { }
            throw new RuntimeException("codec start failed: " + e.getMessage(), e);
        }
        Log.i(TAG, "decoder: " + mc.getName());
        return mc;
    }

    /**
     * 扫一遍系统的 H.264 解码器，厂商硬件优先，软件兜底。
     *
     * 判定「软件」只看名字前缀（c2.android. / OMX.google.），因为
     * 厂商的 OMX 解码器（如 OMX.hisi.video.decoder.avc）在华为、联发科上
     * 都是这个名字规律；用 isHardwareAccelerated() 反而在旧 OMX 组件上
     * 常报 false，会把真硬解漏掉。
     */
    private MediaCodec createBestAvcDecoder() throws IOException {
        MediaCodecInfo software = null;
        try {
            MediaCodecList list = new MediaCodecList(MediaCodecList.REGULAR_CODECS);
            for (MediaCodecInfo ci : list.getCodecInfos()) {
                if (ci.isEncoder()) continue;
                boolean avc = false;
                for (String t : ci.getSupportedTypes()) {
                    if ("video/avc".equalsIgnoreCase(t)) { avc = true; break; }
                }
                if (!avc) continue;
                String name = ci.getName();
                boolean sw = name.startsWith("c2.android.")
                        || name.startsWith("OMX.google.")
                        || name.startsWith("c2.android");
                if (!sw) {
                    Log.i(TAG, "pick hardware decoder: " + name);
                    return MediaCodec.createByCodecName(name);
                }
                if (software == null) software = ci;
            }
        } catch (Exception e) {
            Log.w(TAG, "codec scan failed: " + e.getMessage());
        }
        if (software != null) {
            Log.i(TAG, "no vendor h264 decoder, fallback to software: " + software.getName());
            return MediaCodec.createByCodecName(software.getName());
        }
        Log.i(TAG, "fallback to createDecoderByType(video/avc)");
        return MediaCodec.createDecoderByType("video/avc");
    }

    private void trySet(MediaFormat f, String key, int value) {
        try { f.setInteger(key, value); } catch (Exception ignored) { }
    }

    // ---------------- 输出（笔事件） ----------------

    private void startWriter() {
        writerThread = new Thread(() -> {
            try {
                while (running) {
                    byte[] first = outbox.poll(500, TimeUnit.MILLISECONDS);
                    if (first == null) continue;
                    DataOutputStream o = out;
                    if (o == null) continue;
                    o.write(first);
                    // 一次把排队的都写掉，只在最后 flush 一次。
                    // 原来每条单独 flush，快速甩笔时是上千次系统调用/秒，
                    // 队列一满就把关键事件挤掉了。
                    int n = 1;
                    byte[] more;
                    while (n < 64 && (more = outbox.poll()) != null) {
                        o.write(more);
                        n++;
                    }
                    o.flush();
                }
            } catch (Exception e) {
                // 写线程死了 = 笔事件和延迟回执同时静默失效（画面还正常，
                // 所以看起来「一切正常」）。这里必须把异常类型打出来，
                // 否则下次又只能靠猜。
                Log.w(TAG, "writer stopped: " + e.getClass().getSimpleName()
                        + ": " + e.getMessage());
            }
        }, "penpad-writer");
        writerThread.start();
        Log.i(TAG, "writer started");
    }

    private void stopWriter() {
        if (writerThread != null) {
            writerThread.interrupt();
            writerThread = null;
        }
    }

    private int sentCount = 0;

    /**
     * 写线程的存活检查。
     *
     * 为什么非要有：写线程一死，笔事件和延迟回执会同时静默失效——画面照常在跑，
     * 用户和日志都看不出问题，只有「笔没反应、延迟数字不动」。上一次就是这么
     * 丢了一段会话（回执停在 84 帧）。死了就当场重启一个，别等用户重启 App。
     */
    private void ensureWriter() {
        Thread t = writerThread;
        if (t != null && t.isAlive()) return;
        Log.w(TAG, "writer not alive, restarting");
        try { startWriter(); } catch (Exception e) {
            Log.w(TAG, "writer restart failed: " + e.getMessage());
        }
    }

    private void sendInput(int type, float x, float y, float p,
                           float tx, float ty, int buttons) {
        ensureWriter();
        if (out == null) {
            Log.w(TAG, "sendInput dropped: out==null");
            return;
        }
        if ((++sentCount % 200) == 0) {
            Log.i(TAG, "sendInput n=" + sentCount);
        }

        // move 在源头限速到 ~62.5Hz（16ms 一个）。
        //
        // Windows 的 InjectSyntheticPointerInput 两次调用间隔小于约 16ms 就
        // 直接返回 ERROR_INVALID_PARAMETER(87)（实测临界点），而笔的采样率
        // 是 240Hz、屏幕是 100fps，事件密度远超这个上限。
        //
        // 必须在这里限，不能在 PC 端限：PC 端要是 sleep 等够间隔，输入线程
        // 就被阻塞，平板这边 outbox 很快积压满，然后按「保 down/up、丢 move」
        // 的规则把笔迹抽干 —— 最后只剩两个端点，一笔都画不出来。
        //
        // 跳过多余的 move 不会断线：下一个 move 会带上更新的位置，
        // 62.5Hz 对 60fps 的画面完全够用。
        if (type == 2) {
            long now = System.nanoTime();
            if (now - lastMoveNanos < 15_500_000L) {
                return;
            }
            lastMoveNanos = now;
        } else {
            // down/up/cancel 立即发，并重置计时（它们后面紧跟的 move 得再等一拍）
            lastMoveNanos = System.nanoTime();
        }

        // 发送计数：和 PC 端日志里的「收到 / 成功 / 失败」三个数对比，
        // 就能看出事件丢在哪一环。每 200 个打一行，免得刷屏。
        sentTotal++;
        if ((sentTotal % 200) == 0) {
            Log.i(TAG, "sent " + sentTotal + " pen events");
        }
        byte[] b = new byte[25];
        b[0] = (byte) type;
        putFloat(b, 1, x);
        putFloat(b, 5, y);
        putFloat(b, 9, p);
        putFloat(b, 13, tx);
        putFloat(b, 17, ty);
        putInt(b, 21, buttons);

        // 抬笔/落笔/取消是「状态事件」：丢一个 up，Windows 会以为笔还按着，
        // 下一笔就从上一笔的终点拉一条直线过去——画面上那个「n」字就是它。
        // 所以 move 可以丢，down/up/cancel 一个都不能丢。
        if (type == 2) {
            // move：队列满就直接丢，下一个 move 会带上更新的位置
            if (outbox.size() > MAX_OUTBOX) return;
        } else {
            // down/up/cancel：一个都不能丢。队列满时要腾位置就丢最旧的 move，
            // 不能无脑 poll 队头——队头很可能就是这一笔的 down，丢了它
            // Windows 就收不到落笔，后面整笔都画不出来。
            while (outbox.size() > MAX_OUTBOX) {
                byte[] old = outbox.poll();
                if (old == null) break;
                if (old[0] == 2) continue;   // 丢掉的确实是 move，继续腾
                outbox.offer(old);           // 状态事件，放回去
                break;                       // 队列里全是状态事件，认了
            }
        }
        outbox.offer(b);
    }

    /**
     * 延迟回执：type 10，buttons 里放刚上屏那一帧的 pts（毫秒）。
     *
     * 回执走的是和笔事件同一条 outbox，但优先级最低：队列满了直接丢，
     * 绝不为了报延迟挤掉一个 down/up —— 数字是给别人看的，笔迹是给用户用的。
     */
    private void sendLatencyReport(long ptsMs) {
        ensureWriter();
        if (out == null) {
            Log.w(TAG, "lat report dropped: out==null");
            return;
        }
        if (outbox.size() > MAX_OUTBOX) {
            Log.w(TAG, "lat report dropped: outbox=" + outbox.size());
            return;
        }

        byte[] b = new byte[25];
        b[0] = (byte) 10;
        putInt(b, 21, (int) ptsMs);
        outbox.offer(b);
    }

    private static void putFloat(byte[] b, int off, float v) {
        int bits = Float.floatToIntBits(v);
        b[off] = (byte) (bits >>> 24);
        b[off + 1] = (byte) (bits >>> 16);
        b[off + 2] = (byte) (bits >>> 8);
        b[off + 3] = (byte) bits;
    }

    private static void putInt(byte[] b, int off, int v) {
        b[off] = (byte) (v >>> 24);
        b[off + 1] = (byte) (v >>> 16);
        b[off + 2] = (byte) (v >>> 8);
        b[off + 3] = (byte) v;
    }

    // ---------------- 笔事件 ----------------

    @Override
    public boolean onTouchEvent(MotionEvent e) {
        if (surfaceView == null) return super.onTouchEvent(e);

        int action = e.getActionMasked();

        // 1) 系统已经判定这是意外触摸（手掌）。Android 13+ 会在
        //    ACTION_CANCEL / ACTION_POINTER_UP 上置 FLAG_CANCELED。
        //    官方文档《拒绝触控笔手掌轻触》要求直接忽略这些事件。
        if ((e.getFlags() & MotionEvent.FLAG_CANCELED) != 0) {
            return true;
        }

        // 2) 找笔所在的 pointer。不能只看 index 0 —— 手掌先落到屏幕上时，
        //    笔是 index 1，只看 0 就会把真笔当成手指整个丢掉。
        //
        //    这里原来有一条「任何一个 pointer 是 PALM 就 return true 丢整条」。
        //    那是错的：笔和手掌同时压在屏幕上时，MOVE 事件里两个 pointer 都在，
        //    一条含手掌的 MOVE 就把真笔的整段轨迹吞掉了 —— 快速甩笔手掌容易
        //    压到屏幕，表现就是笔迹只剩落点和抬点，中间被拉成一条直线。
        //    官方掌拒文档要求忽略的是**手掌那个 pointer / 被 CANCEL 的事件**，
        //    不是「含手掌的整个事件」。
        //    现在只挑笔，手掌的 pointer 不参与；真正由手掌触发的
        //    POINTER_DOWN/UP 由下面的 actionIndex 检查挡掉。
        int penIndex = -1;
        int count = e.getPointerCount();
        for (int i = 0; i < count; i++) {
            int t = e.getToolType(i);
            if (penIndex < 0 && (t == MotionEvent.TOOL_TYPE_STYLUS
                    || t == MotionEvent.TOOL_TYPE_ERASER)) {
                penIndex = i;
            }
        }

        // 3) 动作映射。笔在手掌之后落下 / 之前抬起时，系统发的是
        //    ACTION_POINTER_DOWN / ACTION_POINTER_UP，不是 ACTION_DOWN / UP。
        //    原来只认 DOWN/UP，这类事件直接被 default 丢掉 —— 笔的落笔和
        //    抬笔就少了一半。
        int type;
        switch (action) {
            case MotionEvent.ACTION_DOWN:
            case MotionEvent.ACTION_POINTER_DOWN:
                type = 1;
                break;
            case MotionEvent.ACTION_MOVE:
                type = 2;
                break;
            case MotionEvent.ACTION_UP:
            case MotionEvent.ACTION_POINTER_UP:
                type = 3;
                break;
            case MotionEvent.ACTION_CANCEL:
                type = 4;
                break;
            default:
                return true;
        }

        // 4) 多指事件里是哪个 pointer 触发的，必须看 actionIndex。
        //    手指的按下/抬起跟我们没关系。
        if (action == MotionEvent.ACTION_POINTER_DOWN
                || action == MotionEvent.ACTION_POINTER_UP) {
            int idx = e.getActionIndex();
            int t = e.getToolType(idx);
            boolean penAction = t == MotionEvent.TOOL_TYPE_STYLUS
                    || t == MotionEvent.TOOL_TYPE_ERASER;
            if (!penAction) {
                return true;
            }
            penIndex = idx;
        }

        if (penIndex < 0) {
            if (penOnly) {
                return true;        // 整个事件里没有笔
            }
            penIndex = 0;
        }

        float pressure = e.getPressure(penIndex);
        int tool = e.getToolType(penIndex);
        boolean isPen = tool == MotionEvent.TOOL_TYPE_STYLUS
                || tool == MotionEvent.TOOL_TYPE_ERASER;
        if (penOnly && !isPen) {
            return true;
        }

        // 落笔时告诉系统：这个手势别为了省电合并/延迟派发。
        if (type == 1) {
            try {
                surfaceView.requestUnbufferedDispatch(e);
            } catch (Throwable ignored) { }
        }

        int vw = Math.max(1, surfaceView.getWidth());
        int vh = Math.max(1, surfaceView.getHeight());
        int[] loc = new int[2];
        surfaceView.getLocationOnScreen(loc);

        // 用「相对 pointer 0 的偏移」把笔的坐标换算到屏幕绝对坐标。
        // getRawX() 只返回 pointer 0 的位置，多指时直接用它会把笔算到手指上。
        float dx = e.getX(penIndex) - e.getX();
        float dy = e.getY(penIndex) - e.getY();
        float baseX = e.getRawX() + dx - loc[0];
        float baseY = e.getRawY() + dy - loc[1];
        float x = clamp01(baseX / vw);
        float y = clamp01(baseY / vh);

        float tiltX = 0f, tiltY = 0f;
        try {
            float tilt = e.getAxisValue(MotionEvent.AXIS_TILT, penIndex);
            float azimuth = e.getAxisValue(MotionEvent.AXIS_ORIENTATION, penIndex);
            float deg = (float) Math.toDegrees(Math.min(tilt, (float) (Math.PI / 2)));
            tiltX = (float) (Math.sin(azimuth) * deg);
            tiltY = (float) (Math.cos(azimuth) * deg);
        } catch (Exception ignored) { }

        sendInput(type, x, y, pressure, tiltX, tiltY, e.getButtonState());

        // 本地笔尖：0 延迟的视觉锚点
        if (inkOverlay != null) {
            if (type == 4) {
                inkOverlay.hide();
            } else {
                boolean touching = (type == 1) || (type == 2 && penDown);
                inkOverlay.update(x, y, touching, pressure);
            }
        }
        if (type == 1) penDown = true;
        if (type == 3 || type == 4) penDown = false;

        return true;
    }

    // ---------------- 生命周期 ----------------

    private void closeSession() {
        codec = null;
        try { if (socket != null) socket.close(); } catch (Exception ignored) { }
        socket = null;
        out = null;
    }

    @Override
    protected void onResume() {
        super.onResume();
        enterFullscreen();
    }

    @Override
    protected void onDestroy() {
        running = false;
        closeSession();
        if (streamThread != null) streamThread.interrupt();
        stopWriter();
        super.onDestroy();
    }

    @Override
    public void onBackPressed() {
        moveTaskToBack(true);
    }
}

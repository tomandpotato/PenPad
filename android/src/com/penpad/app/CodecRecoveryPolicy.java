package com.penpad.app;

/**
 * 解码器自恢复策略。
 *
 * 为什么单独拎一个类：判断「这类异常能不能自己修」全是布尔逻辑，一旦埋进
 * MediaCodec.Callback 就只能靠真机复现来验证。抽成不依赖 Android 的纯函数
 * 之后，桌面上 javac + java 就能把每条分支跑一遍（见 android/test/）。
 *
 * 三层失败信号，代价从小到大：
 *   1. transient  —— 这一帧没解出来，解码器还活着，继续喂（连续出现才升级）
 *   2. recoverable — 解码器状态坏了，stop/configure/start 或者换个实例能救，
 *                    正在跑的会话可以接着用（从下一个 IDR 起解）
 *   3. fatal      —— 硬解彻底没了（被别的 App 抢占、驱动崩了），重建也没用，
 *                    只能断开这条连接，整个会话重来
 *
 * 另外还有一个 MediaCodec 不会主动告诉你的状态：**它有输入没输出**。
 * 画面卡死但 socket 还活着，用户看到的就是「明明连着，就是不动」。
 * 所以用「连续喂进 N 帧没有一帧输出」当卡死判据——空闲桌面时不发帧，
 * 这个计数不动，不会误判。
 */
final class CodecRecoveryPolicy {

    /** 一次会话里最多重建几次。超过 3 次就不是偶发，是该换会话了。 */
    static final int MAX_REBUILDS = 3;

    /** 解码器超过这么久没有一点动静（收输入或吐输出）= 卡死。
     *  3 秒：正常 GOP 1.2 秒、解码一帧十几毫秒，留足抖动余量；
     *  空闲桌面时根本没有帧进来，这条判据不会被触发。 */
    static final int STALL_MS = 3000;

    /** transient 连续出现这么多次，就别再当偶发了，直接重建。 */
    static final int MAX_TRANSIENT_STREAK = 3;

    enum Action { NONE, REBUILD, FATAL }

    private CodecRecoveryPolicy() { }

    /**
     * @param hasError            这一轮有没有拿到失败信号（异常或「已死」标记）
     * @param recoverable         CodecException.isRecoverable()
     * @param transientError      CodecException.isTransient()
     * @param fatal               CodecException.isFatal()
     * @param transientStreak     连续 transient 次数（有输出会清零）
     * @param rebuilds            本会话已经重建过几次
     * @param noProgressMs        解码器多久没动静了（毫秒）
     */
    static Action decide(boolean hasError,
                         boolean recoverable,
                         boolean transientError,
                         boolean fatal,
                         int transientStreak,
                         int rebuilds,
                         int noProgressMs) {
        if (hasError) {
            if (fatal) {
                // 文档意义上的 fatal（既不可恢复也不 transient）通常是硬解被
                // 系统回收/抢占。给它一次重建的机会——抢回来的情况很常见，
                // 但只给一次：每次重建都要等下一个 IDR（最长 1.2 秒），
                // 连着等三次就是四秒黑屏，不如早点断开重连。
                return rebuilds == 0 ? Action.REBUILD : Action.FATAL;
            }
            if (recoverable) {
                return rebuilds < MAX_REBUILDS ? Action.REBUILD : Action.FATAL;
            }
            if (transientError) {
                if (transientStreak + 1 >= MAX_TRANSIENT_STREAK) {
                    return rebuilds < MAX_REBUILDS ? Action.REBUILD : Action.FATAL;
                }
                return Action.NONE;
            }
            // 既不是 fatal 也不是 recoverable/transient：厂商解码器常抛
            // 这种「不知道哪一类」的错。重建成一次的成本只有几十毫秒，
            // 比让它带着坏状态继续跑、画面卡死要好。
            return rebuilds < MAX_REBUILDS ? Action.REBUILD : Action.FATAL;
        }

        if (noProgressMs >= STALL_MS) {
            return rebuilds < MAX_REBUILDS ? Action.REBUILD : Action.FATAL;
        }
        return Action.NONE;
    }
}

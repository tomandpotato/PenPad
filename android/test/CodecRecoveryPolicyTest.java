package com.penpad.app;

/**
 * CodecRecoveryPolicy 的桌面单测（不需要 Android 设备、不需要 Gradle）。
 *
 * 跑法：
 *   javac -encoding UTF-8 -d out \
 *       android/src/com/penpad/app/CodecRecoveryPolicy.java \
 *       android/test/CodecRecoveryPolicyTest.java
 *   java -cp out com.penpad.app.CodecRecoveryPolicyTest
 */
public final class CodecRecoveryPolicyTest {

    private static int passed = 0;
    private static int failed = 0;

    public static void main(String[] args) {
        // ---- 健康状态 ----
        expect("健康：无错误无卡顿", CodecRecoveryPolicy.Action.NONE,
                decide(false, false, false, false, 0, 0, 0));
        expect("健康：2999ms 没动静，还没到卡死线", CodecRecoveryPolicy.Action.NONE,
                decide(false, false, false, false, 0, 0, CodecRecoveryPolicy.STALL_MS - 1));

        // ---- fatal：给一次重建机会，再犯就放弃 ----
        expect("fatal：第一次先重建（可能只是被系统暂时抢走）", CodecRecoveryPolicy.Action.REBUILD,
                decide(true, false, false, true, 0, 0, 0));
        expect("fatal：第二次就不等了，直接重连", CodecRecoveryPolicy.Action.FATAL,
                decide(true, false, false, true, 0, 1, 0));
        expect("fatal：重建过两次更是直接放弃", CodecRecoveryPolicy.Action.FATAL,
                decide(true, false, false, true, 0, 2, 0));

        // ---- recoverable：重建 ----
        expect("recoverable：重建", CodecRecoveryPolicy.Action.REBUILD,
                decide(true, true, false, false, 0, 0, 0));
        expect("recoverable：重建到上限就放弃", CodecRecoveryPolicy.Action.FATAL,
                decide(true, true, false, false, 0, CodecRecoveryPolicy.MAX_REBUILDS, 0));

        // ---- transient：先忍着，连续出现才重建 ----
        expect("transient 第 1 次：继续", CodecRecoveryPolicy.Action.NONE,
                decide(true, false, true, false, 0, 0, 0));
        expect("transient 第 2 次：继续", CodecRecoveryPolicy.Action.NONE,
                decide(true, false, true, false, 1, 0, 0));
        expect("transient 第 3 次：重建", CodecRecoveryPolicy.Action.REBUILD,
                decide(true, false, true, false, 2, 0, 0));
        expect("transient 到上限：放弃", CodecRecoveryPolicy.Action.FATAL,
                decide(true, false, true, false, 2, CodecRecoveryPolicy.MAX_REBUILDS, 0));

        // ---- 分不清类型的厂商异常：保守重建 ----
        expect("未知错误：重建", CodecRecoveryPolicy.Action.REBUILD,
                decide(true, false, false, false, 0, 0, 0));
        expect("未知错误到上限：放弃", CodecRecoveryPolicy.Action.FATAL,
                decide(true, false, false, false, 0, CodecRecoveryPolicy.MAX_REBUILDS, 0));

        // ---- 有输入没输出（画面卡死但连接还在）----
        expect("卡死：3 秒没动静就重建", CodecRecoveryPolicy.Action.REBUILD,
                decide(false, false, false, false, 0, 0, CodecRecoveryPolicy.STALL_MS));
        expect("卡死到上限：放弃", CodecRecoveryPolicy.Action.FATAL,
                decide(false, false, false, false, 0, CodecRecoveryPolicy.MAX_REBUILDS,
                        CodecRecoveryPolicy.STALL_MS));

        // ---- 每次重建后计数归零，可以再战 ----
        expect("重建过一次，之后 recoverable 还能再重建", CodecRecoveryPolicy.Action.REBUILD,
                decide(true, true, false, false, 0, 1, 0));

        System.out.println();
        System.out.println("通过 " + passed + " / " + (passed + failed)
                + (failed == 0 ? "  ✅" : "  ❌ 失败 " + failed));
        if (failed != 0) {
            System.exit(1);
        }
    }

    private static CodecRecoveryPolicy.Action decide(boolean hasError, boolean recoverable,
                                                     boolean transientError, boolean fatal,
                                                     int transientStreak, int rebuilds,
                                                     int noProgressMs) {
        return CodecRecoveryPolicy.decide(hasError, recoverable, transientError, fatal,
                transientStreak, rebuilds, noProgressMs);
    }

    private static void expect(String name, CodecRecoveryPolicy.Action want,
                               CodecRecoveryPolicy.Action got) {
        if (want == got) {
            passed++;
            System.out.println("  ok   " + name);
        } else {
            failed++;
            System.out.println("  FAIL " + name + "：期望 " + want + "，实际 " + got);
        }
    }
}

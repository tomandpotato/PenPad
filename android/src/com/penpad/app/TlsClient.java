package com.penpad.app;

import java.io.IOException;
import java.net.Socket;
import java.security.MessageDigest;
import java.security.SecureRandom;
import java.security.cert.Certificate;
import java.security.cert.X509Certificate;
import javax.net.ssl.SSLContext;
import javax.net.ssl.SSLSocket;
import javax.net.ssl.TrustManager;
import javax.net.ssl.X509TrustManager;

/**
 * P3 的平板端：连电脑时包一层 TLS，并校验「这台电脑的证书指纹」。
 *
 * 为什么信任所有证书、再自己做固定：
 *   Android 默认的 TrustManager 只信任系统 CA，而 PenPad 用的是自签证书，
 *   装不进系统信任库。常见的「信任所有」是直接把校验关掉——那不叫加密，
 *   叫「愿意被中间人」。所以这里分两步：
 *     1. 信任所有：只为了把证书拿下来（这一步不提供任何安全保证）
 *     2. 把证书的 SHA-256 和上次记住的比：第一次记住（TOFU），之后必须一致
 *   第二步才是真正的信任根，指纹变了要用户确认——攻击者没法假装成
 *   「同一个证书」，除非改掉用户手机里的记录。
 *
 * 和 PC 端的关系：PC 日志里打的那串指纹、平板弹窗里显示的，是同一个
 * 字符串（AA:BB:…），出问题时可以人眼对。
 */
final class TlsClient {

    private TlsClient() {
    }

    /**
     * 在已经连好的 TCP socket 上完成 TLS 握手。
     *
     * 用 {@code createSocket(raw, host, port, true)}：让 SSL 层接管这条
     * 已经连上的连接，而不是自己再连一次（Android 上两种写法都有人用，
     * 这个不会多一次 DNS 和建连）。
     */
    static SSLSocket wrap(Socket raw, String host, int port) throws IOException {
        try {
            SSLContext ctx = context();
            SSLSocket s = (SSLSocket) ctx.getSocketFactory()
                    .createSocket(raw, host, port, true);
            // 握手的超时：网线拔了/对端不是 TLS 服务端的时候，不能把
            // 连接线程永远挂在这里——那会让「连不上」变成「一直转圈」。
            s.setSoTimeout(4000);
            s.startHandshake();
            s.setSoTimeout(0);
            return s;
        } catch (IOException e) {
            throw e;
        } catch (Exception e) {
            throw new IOException("TLS 握手失败: " + e.getMessage(), e);
        }
    }

    /**
     * SSLContext 缓存。
     *
     * 第一次 SSLContext.getInstance + init 在 Android 上要几百毫秒（provider
     * 初始化 + SecureRandom 播种）。放到建连那一刻做，电脑端「等第一个字节」
     * 的超时就会误判成「这是明文」——实测就是这样掉进明文迁移分支的。
     * 所以 App 启动时先 warmUp() 一次，建连时直接用。
     */
    private static volatile SSLContext CACHED;

    private static SSLContext context() throws Exception {
        SSLContext ctx = CACHED;
        if (ctx == null) {
            synchronized (TlsClient.class) {
                ctx = CACHED;
                if (ctx == null) {
                    ctx = SSLContext.getInstance("TLS");
                    ctx.init(null, new TrustManager[]{TRUST_ALL}, new SecureRandom());
                    CACHED = ctx;
                }
            }
        }
        return ctx;
    }

    /** App 启动时在后台调一次，把 SSLContext 初始化成本挪到用户看不见的时候。 */
    static void warmUp() {
        try {
            context();
        } catch (Exception ignored) {
        }
    }

    /** 对端证书的 SHA-256 指纹，写成 AA:BB:… 的形式（和 PC 端日志一致）。 */
    static String peerFingerprint(SSLSocket s) throws IOException {
        Certificate[] chain;
        try {
            chain = s.getSession().getPeerCertificates();
        } catch (Exception e) {
            throw new IOException("读不到对端证书: " + e.getMessage(), e);
        }
        if (chain == null || chain.length == 0) {
            throw new IOException("对端没给证书");
        }
        try {
            byte[] der = chain[0].getEncoded();
            byte[] d = MessageDigest.getInstance("SHA-256").digest(der);
            StringBuilder sb = new StringBuilder(d.length * 3);
            for (int i = 0; i < d.length; i++) {
                if (i > 0) {
                    sb.append(':');
                }
                sb.append(String.format("%02X", d[i]));
            }
            return sb.toString();
        } catch (Exception e) {
            throw new IOException("算指纹失败: " + e.getMessage(), e);
        }
    }

    /** 只取指纹的前后几组，弹窗里够人眼比对，又不会占满屏幕。 */
    static String shorten(String fp) {
        if (fp == null || fp.length() <= 23) {
            return fp;
        }
        return fp.substring(0, 11) + "…" + fp.substring(fp.length() - 11);
    }

    /**
     * 信任所有证书——**只在第一步用**。
     *
     * 真正决定「这是不是那台电脑」的是上面那个指纹比对，不是这里。
     * 这里要是拒绝了自签证书，连接根本到不了指纹比对那一步。
     */
    private static final X509TrustManager TRUST_ALL = new X509TrustManager() {
        @Override
        public void checkClientTrusted(X509Certificate[] chain, String authType) {
        }

        @Override
        public void checkServerTrusted(X509Certificate[] chain, String authType) {
        }

        @Override
        public X509Certificate[] getAcceptedIssuers() {
            return new X509Certificate[0];
        }
    };
}

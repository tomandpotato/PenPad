package com.penpad.app;

import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.io.OutputStream;
import java.net.InetSocketAddress;
import java.net.Socket;
import javax.net.ssl.SSLSocket;

/**
 * TlsClient 的桌面测试客户端（跑在普通 JDK 上，不需要 Android）。
 *
 * TlsClient 只用了 java.* + javax.net.ssl，所以能在桌面上和 PC 端真正的
 * TLS 服务端对打——这比「编译通过」有用得多：指纹格式两边必须逐字节一致，
 * 否则平板上「指纹变了」的弹窗会永远误报。
 */
public final class TlsClientTest {

    public static void main(String[] args) throws Exception {
        String host = args[0];
        int port = Integer.parseInt(args[1]);
        Socket raw = new Socket();
        raw.connect(new InetSocketAddress(host, port), 3000);
        raw.setTcpNoDelay(true);

        long t0 = System.nanoTime();
        SSLSocket s = TlsClient.wrap(raw, host, port);
        long handshakeMs = (System.nanoTime() - t0) / 1_000_000L;

        String fp = TlsClient.peerFingerprint(s);
        System.out.println("FP=" + fp);
        System.out.println("SHORT=" + TlsClient.shorten(fp));
        System.out.println("MS=" + handshakeMs);

        OutputStream o = s.getOutputStream();
        o.write("PING\n".getBytes("US-ASCII"));
        o.flush();
        BufferedReader r = new BufferedReader(
                new InputStreamReader(s.getInputStream(), "US-ASCII"));
        String line = r.readLine();
        System.out.println("LINE=" + line);
        s.close();
        if (!"PONG".equals(line)) {
            System.err.println("往返失败：收到 " + line);
            System.exit(3);
        }
    }
}

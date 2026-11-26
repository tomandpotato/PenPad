package com.penpad.app;

import java.io.BufferedReader;
import java.io.FileOutputStream;
import java.io.InputStreamReader;
import java.io.OutputStream;
import java.io.PrintStream;
import java.net.InetSocketAddress;
import java.net.Socket;
import javax.net.ssl.SSLSocket;

/**
 * 真机上的 TlsClient 测试（app_process 跑，不需要装 APK）。
 * 结果同时写 /data/local/tmp/tls_result.txt —— app_process 的 stdout
 * 在部分机型上收不到，落文件最稳。
 */
public final class DeviceTlsTest {
    public static void main(String[] args) throws Exception {
        PrintStream out;
        try {
            out = new PrintStream(new FileOutputStream("/data/local/tmp/tls_result.txt"), true, "UTF-8");
        } catch (Exception e) {
            out = System.out;
        }
        try {
            run(args, out);
            out.println("DONE");
        } catch (Throwable t) {
            out.println("ERR=" + t.getClass().getSimpleName() + ": " + t.getMessage());
            t.printStackTrace(out);
        } finally {
            out.flush();
        }
    }

    private static void run(String[] args, PrintStream out) throws Exception {
        String host = args[0];
        int port = Integer.parseInt(args[1]);
        Socket raw = new Socket();
        raw.connect(new InetSocketAddress(host, port), 3000);
        raw.setTcpNoDelay(true);
        long t0 = System.nanoTime();
        SSLSocket s = TlsClient.wrap(raw, host, port);
        long ms = (System.nanoTime() - t0) / 1_000_000L;
        String fp = TlsClient.peerFingerprint(s);
        out.println("FP=" + fp);
        out.println("SHORT=" + TlsClient.shorten(fp));
        out.println("MS=" + ms);
        out.println("PROTO=" + s.getSession().getProtocol());
        out.println("CIPHER=" + s.getSession().getCipherSuite());
        OutputStream o = s.getOutputStream();
        o.write("PING\n".getBytes("US-ASCII"));
        o.flush();
        BufferedReader r = new BufferedReader(new InputStreamReader(s.getInputStream(), "US-ASCII"));
        out.println("LINE=" + r.readLine());
        s.close();
    }
}

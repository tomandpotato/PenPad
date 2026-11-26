#include <jni.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <netinet/in.h>
#include <netinet/tcp.h>
#include <arpa/inet.h>
#include <unistd.h>
#include <errno.h>
#include <string.h>
#include <android/log.h>

#define TAG "PenPadJNI"
#define LOGE(...) __android_log_print(ANDROID_LOG_ERROR, TAG, __VA_ARGS__)

/**
 * 直接从 socket 读满 len 字节，写进 Java 传进来的 DirectByteBuffer。
 *
 * 为什么用 native：Java 的 InputStream.readFully 在 adb reverse 上
 * 一帧 3.11MB 只能跑 45MB/s（实测），native recv 才能接近 nc 的 317MB/s。
 *
 * 返回：
 *   正数 = 读到的字节数（等于 len）
 *   -1   = recv 出错
 *   -2   = DirectByteBuffer 拿不到地址
 *   -3   = 对端关闭
 */
JNIEXPORT jint JNICALL
Java_com_penpad_app_DisplayActivity_nativeReadFrame(
        JNIEnv *env, jclass cls, jint fd, jobject directBuf, jint len) {
    void *p = (*env)->GetDirectBufferAddress(env, directBuf);
    if (p == NULL) {
        LOGE("GetDirectBufferAddress returned NULL");
        return -2;
    }

    int total = 0;
    while (total < len) {
        ssize_t n = recv(fd, (char *) p + total, (size_t) (len - total), 0);
        if (n < 0) {
            if (errno == EINTR) {
                continue;
            }
            return -1;
        }
        if (n == 0) {
            return -3;
        }
        total += (int) n;
    }
    return total;
}

/**
 * 备用：native 自己建 TCP 连接，完全绕开 Java 的 Socket。
 *
 * 只有在 Java 反射拿 fd 被 hidden API 策略拦住时才用得上。
 * 建立成功返回 fd，失败返回 -1。
 */
JNIEXPORT jint JNICALL
Java_com_penpad_app_DisplayActivity_nativeConnect(
        JNIEnv *env, jclass cls, jstring host, jint port) {
    const char *h = (*env)->GetStringUTFChars(env, host, NULL);
    if (h == NULL) {
        return -1;
    }

    int fd = socket(AF_INET, SOCK_STREAM, 0);
    if (fd < 0) {
        (*env)->ReleaseStringUTFChars(env, host, h);
        return -1;
    }

    struct sockaddr_in addr;
    memset(&addr, 0, sizeof(addr));
    addr.sin_family = AF_INET;
    addr.sin_port = htons((uint16_t) port);
    if (inet_pton(AF_INET, h, &addr.sin_addr) != 1) {
        (*env)->ReleaseStringUTFChars(env, host, h);
        close(fd);
        return -1;
    }
    (*env)->ReleaseStringUTFChars(env, host, h);

    if (connect(fd, (struct sockaddr *) &addr, sizeof(addr)) < 0) {
        close(fd);
        return -1;
    }

    int one = 1;
    setsockopt(fd, IPPROTO_TCP, TCP_NODELAY, &one, sizeof(one));
    int rcv = 8 * 1024 * 1024;
    setsockopt(fd, SOL_SOCKET, SO_RCVBUF, &rcv, sizeof(rcv));
    return fd;
}

/** 关闭 native 建的 socket。 */
JNIEXPORT void JNICALL
Java_com_penpad_app_DisplayActivity_nativeClose(JNIEnv *env, jclass cls, jint fd) {
    if (fd >= 0) {
        close(fd);
    }
}

/** 笔事件走 native send（当 socket 也是 native 建的时候）。 */
JNIEXPORT jint JNICALL
Java_com_penpad_app_DisplayActivity_nativeSend(
        JNIEnv *env, jclass cls, jint fd, jbyteArray data, jint off, jint len) {
    jbyte *b = (*env)->GetByteArrayElements(env, data, NULL);
    if (b == NULL) {
        return -1;
    }
    int total = 0;
    while (total < len) {
        ssize_t n = send(fd, (char *) b + off + total, (size_t) (len - total), MSG_NOSIGNAL);
        if (n < 0) {
            if (errno == EINTR) continue;
            (*env)->ReleaseByteArrayElements(env, data, b, JNI_ABORT);
            return -1;
        }
        total += (int) n;
    }
    (*env)->ReleaseByteArrayElements(env, data, b, JNI_ABORT);
    return total;
}

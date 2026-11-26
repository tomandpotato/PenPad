/*
 * penpad_relay — 跑在 Android shell 进程里的中转程序。
 *
 * 背景：
 *   实测同一个 adb reverse 通道，shell 进程（nc）能收 362MB/s，
 *   而应用进程（App）只有 33MB/s。这是 Android 对应用进程的网络限制。
 *
 * 做法：
 *   这个程序由 adb shell 启动（uid 2000，不受应用限速），
 *   从 TCP 127.0.0.1:8767 收数据，原样写进 Unix Domain Socket。
 *   App 从 Unix socket 读——本地 IPC 不走网络栈，希望绕开限速。
 *
 * 用法：
 *   penpad_relay [tcp_port] [unix_path]
 *   默认: penpad_relay 8767 /data/local/tmp/penpad.sock
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <errno.h>
#include <signal.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/un.h>
#include <netinet/in.h>
#include <netinet/tcp.h>
#include <arpa/inet.h>

#define BUF_SIZE (1 << 20)
#define DEFAULT_PORT 8767
#define DEFAULT_SOCK "/data/local/tmp/penpad.sock"

static volatile sig_atomic_t g_stop = 0;

static void on_signal(int sig) {
    (void) sig;
    g_stop = 1;
}

static int make_unix_listener(const char *path) {
    int fd = socket(AF_UNIX, SOCK_STREAM, 0);
    if (fd < 0) {
        perror("socket(AF_UNIX)");
        return -1;
    }
    struct sockaddr_un addr;
    memset(&addr, 0, sizeof(addr));
    addr.sun_family = AF_UNIX;
    int is_abstract = 0;
    if (path[0] == '@') {
        /* abstract namespace: 不落文件系统，SELinux 下往往比文件 socket 宽松 */
        is_abstract = 1;
        addr.sun_path[0] = '\0';
        strncpy(addr.sun_path + 1, path + 1, sizeof(addr.sun_path) - 2);
    } else {
        unlink(path);
        strncpy(addr.sun_path, path, sizeof(addr.sun_path) - 1);
    }
    if (bind(fd, (struct sockaddr *) &addr, sizeof(addr)) < 0) {
        perror("bind(unix)");
        close(fd);
        return -1;
    }
    if (!is_abstract) {
        chmod(path, 0666);
    }
    if (listen(fd, 1) < 0) {
        perror("listen(unix)");
        close(fd);
        return -1;
    }
    return fd;
}

static int connect_tcp(int port) {
    int fd = socket(AF_INET, SOCK_STREAM, 0);
    if (fd < 0) {
        perror("socket(AF_INET)");
        return -1;
    }
    struct sockaddr_in addr;
    memset(&addr, 0, sizeof(addr));
    addr.sin_family = AF_INET;
    addr.sin_port = htons((uint16_t) port);
    inet_pton(AF_INET, "127.0.0.1", &addr.sin_addr);
    if (connect(fd, (struct sockaddr *) &addr, sizeof(addr)) < 0) {
        perror("connect(tcp)");
        close(fd);
        return -1;
    }
    int one = 1;
    setsockopt(fd, IPPROTO_TCP, TCP_NODELAY, &one, sizeof(one));
    int rcv = 8 * 1024 * 1024;
    setsockopt(fd, SOL_SOCKET, SO_RCVBUF, &rcv, sizeof(rcv));
    return fd;
}

int main(int argc, char **argv) {
    int port = (argc > 1) ? atoi(argv[1]) : DEFAULT_PORT;
    const char *sock_path = (argc > 2) ? argv[2] : DEFAULT_SOCK;

    signal(SIGINT, on_signal);
    signal(SIGTERM, on_signal);
    signal(SIGPIPE, SIG_IGN);

    int lfd = make_unix_listener(sock_path);
    if (lfd < 0) {
        return 1;
    }
    printf("[relay] unix listening at %s\n", sock_path);
    fflush(stdout);

    static char buf[BUF_SIZE];

    while (!g_stop) {
        printf("[relay] waiting for app on %s ...\n", sock_path);
        fflush(stdout);

        int ufd = accept(lfd, NULL, NULL);
        if (ufd < 0) {
            if (errno == EINTR) continue;
            perror("accept");
            break;
        }
        printf("[relay] app connected, connecting tcp 127.0.0.1:%d\n", port);
        fflush(stdout);

        int tfd = connect_tcp(port);
        if (tfd < 0) {
            close(ufd);
            continue;
        }
        printf("[relay] piping\n");
        fflush(stdout);

        long long total = 0;
        while (!g_stop) {
            ssize_t n = recv(tfd, buf, BUF_SIZE, 0);
            if (n <= 0) {
                if (n < 0 && errno == EINTR) continue;
                printf("[relay] tcp closed after %lld bytes\n", total);
                fflush(stdout);
                break;
            }
            ssize_t off = 0;
            while (off < n) {
                ssize_t w = send(ufd, buf + off, (size_t) (n - off), MSG_NOSIGNAL);
                if (w < 0) {
                    if (errno == EINTR) continue;
                    printf("[relay] unix send failed: %s\n", strerror(errno));
                    fflush(stdout);
                    goto pipe_done;
                }
                off += w;
            }
            total += n;
        }
pipe_done:
        close(tfd);
        close(ufd);
        printf("[relay] session done\n");
        fflush(stdout);
    }

    close(lfd);
    if (sock_path[0] != '@') {
        unlink(sock_path);
    }
    return 0;
}

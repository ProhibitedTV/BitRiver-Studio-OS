/* Experimental single-output libavformat publisher; not activated by Studio OS.
 * No credential values are accepted on argv or logged.
 * SPDX-License-Identifier: MIT
 */
#define _POSIX_C_SOURCE 200809L
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <signal.h>
#include <stdint.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/resource.h>
#include <sys/prctl.h>
#include <unistd.h>
#include <libavformat/avformat.h>
#include <libavutil/avutil.h>
#include <libavutil/time.h>

/* Deadline is per blocking media operation, not a maximum show length.
 * Network implementations must honor libavformat's interrupt callback. */
#define IO_TIMEOUT_US INT64_C(10000000)
#define CLOSE_TIMEOUT_US INT64_C(2000000)
static volatile sig_atomic_t stop_requested;
struct io_state { int64_t deadline; };

static void request_stop(int signo) {
    (void)signo;
    stop_requested = 1;
}

static void arm(struct io_state *state, int64_t interval) {
    state->deadline = av_gettime_relative() + interval;
}

static int interrupt_io(void *opaque) {
    const struct io_state *state = opaque;
    return stop_requested || av_gettime_relative() >= state->deadline;
}

static int read_key(const char *path, char key[51]) {
    struct stat st;
    int fd = open(path, O_RDONLY | O_NOFOLLOW | O_NONBLOCK | O_CLOEXEC);
    if (fd < 0) return -1;
    int ok = fstat(fd, &st) == 0 && S_ISREG(st.st_mode)
        && (st.st_mode & 0777) == 0600 && st.st_uid == geteuid()
        && st.st_size >= 48 && st.st_size <= 49;
    size_t n = 0;
    while (ok && n < 50) {
        ssize_t r = read(fd, key + n, 50 - n);
        if (r < 0 && errno == EINTR) continue;
        if (r < 0) { ok = 0; break; }
        if (r == 0) break;
        n += (size_t)r;
    }
    close(fd);
    if (!ok || !(n == 48 || (n == 49 && key[48] == '\n'))) return -1;
    for (size_t i = 0; i < 48; i++)
        if (!strchr("0123456789abcdefABCDEF", key[i]) || !key[i]) return -1;
    key[48] = '\0';
    return 0;
}

static void wipe(char *p, size_t n) {
    volatile char *v = p;
    while (n--) *v++ = 0;
}

int main(int argc, char **argv) {
    if (argc != 4) {
        fputs("usage: publisher INPUT RTMP_SERVER KEY_FILE\n", stderr);
        return 2;
    }
    /* Until certificate chain AND hostname checks are proven on the exact
     * appliance TLS backend, refuse RTMPS rather than risk sending a key
     * to an unauthenticated peer. Never fall back to plaintext. */
    const char *target = argv[2];
    if (strncmp(target, "rtmps://", 8) == 0) {
        fputs("RTMPS disabled pending verified TLS peer identity\n", stderr);
        return 2;
    }
    /* Plain RTMP is suitable only for the current isolated test path. */
    if (strncmp(target, "rtmp://", 7) != 0 ||
        strpbrk(target, "@?#|[]\\ \r\n\t")) {
        fputs("invalid publisher target\n", stderr);
        return 2;
    }
    char key[51] = {0};
    AVFormatContext *in = NULL, *out = NULL;
    AVPacket *pkt = NULL;
    AVDictionary *options = NULL;
    struct io_state io = {0};
    AVIOInterruptCB interrupt = {interrupt_io, &io};
    int result = 1;
    const char *stage = "credential validation";
    /* Suppress library diagnostics: URLs and protocol errors may contain
     * credentials. Only fixed stage names are reported by this prototype. */
    av_log_set_level(AV_LOG_QUIET);
    /* Prevent core dumps and ordinary same-UID ptrace/proc memory reads.
     * Privileged administrators and the kernel are still trusted. */
    stage = "process hardening";
    const struct rlimit core_limit = {0, 0};
    if (setrlimit(RLIMIT_CORE, &core_limit) != 0 ||
        prctl(PR_SET_DUMPABLE, 0L, 0L, 0L, 0L) != 0) goto done;
    struct sigaction action = {0};
    action.sa_handler = request_stop;
    if (sigemptyset(&action.sa_mask) != 0 ||
        sigaction(SIGTERM, &action, NULL) != 0 ||
        sigaction(SIGINT, &action, NULL) != 0) goto done;
    stage = "credential validation";
    if (read_key(argv[3], key) < 0) goto done;

    stage = "input";
    in = avformat_alloc_context();
    if (!in) goto done;
    in->interrupt_callback = interrupt;
    arm(&io, IO_TIMEOUT_US);
    /* Local MediaMTX ingest uses TCP interleaving to avoid UDP port
     * negotiation and accidental transport fallback. */
    if (strncmp(argv[1], "rtsp://", 7) == 0 &&
        av_dict_set(&options, "rtsp_transport", "tcp", 0) < 0) goto done;
    if (avformat_open_input(&in, argv[1], NULL, &options) < 0) goto done;
    if (av_dict_get(options, "rtsp_transport", NULL, 0)) goto done;
    av_dict_free(&options);
    arm(&io, IO_TIMEOUT_US);
    if (avformat_find_stream_info(in, NULL) < 0) goto done;
    stage = "output setup";
    if (avformat_alloc_output_context2(&out, NULL, "flv", target) < 0 || !out)
        goto done;
    out->interrupt_callback = interrupt;
    /* Preserve stream indices in this narrow A/V-only proof. Reject other
     * types instead of accidentally remuxing metadata or unsupported streams. */
    for (unsigned i = 0; i < in->nb_streams; i++) {
        AVStream *src = in->streams[i];
        if (src->codecpar->codec_type != AVMEDIA_TYPE_AUDIO &&
            src->codecpar->codec_type != AVMEDIA_TYPE_VIDEO) goto done;
        AVStream *dst = avformat_new_stream(out, NULL);
        if (!dst || avcodec_parameters_copy(dst->codecpar, src->codecpar) < 0)
            goto done;
        dst->codecpar->codec_tag = 0;
        dst->time_base = src->time_base;
    }
    if (!in->nb_streams) goto done;

    stage = "remote open";
    if (av_dict_set(&options, "rtmp_playpath", key, 0) < 0) goto done;
    wipe(key, sizeof key);
    arm(&io, IO_TIMEOUT_US);
    if (avio_open2(&out->pb, target, AVIO_FLAG_WRITE, &interrupt, &options) < 0)
        goto done;
    /* An ignored protocol option is a failure, not a credential-less publish. */
    if (av_dict_get(options, "rtmp_playpath", NULL, 0)) goto done;
    av_dict_free(&options);
    stage = "header";
    arm(&io, IO_TIMEOUT_US);
    if (avformat_write_header(out, NULL) < 0) goto done;
    stage = "remux";
    pkt = av_packet_alloc();
    if (!pkt) goto done;
    int read_result;
    for (;;) {
        arm(&io, IO_TIMEOUT_US);
        if (stop_requested) goto done;
        read_result = av_read_frame(in, pkt);
        if (read_result < 0) break;
        int i = pkt->stream_index;
        av_packet_rescale_ts(pkt, in->streams[i]->time_base,
                             out->streams[i]->time_base);
        pkt->pos = -1;
        arm(&io, IO_TIMEOUT_US);
        if (av_interleaved_write_frame(out, pkt) < 0) goto done;
        av_packet_unref(pkt);
    }
    arm(&io, IO_TIMEOUT_US);
    if (stop_requested || read_result != AVERROR_EOF || av_write_trailer(out) < 0) goto done;
    result = 0;
done:
    wipe(key, sizeof key);
    av_dict_free(&options);
    av_packet_free(&pkt);
    if (out) {
        arm(&io, CLOSE_TIMEOUT_US);
        if (out->pb && avio_closep(&out->pb) < 0) result = 1;
        avformat_free_context(out);
    }
    arm(&io, CLOSE_TIMEOUT_US);
    avformat_close_input(&in);
    if (result) fprintf(stderr, "publisher failed: %s\n", stage);
    return result;
}

/* Experimental single-output libavformat publisher. Not installed or used
 * by Studio OS. No credential values are accepted on argv or logged.
 * SPDX-License-Identifier: MIT
 */
#define _POSIX_C_SOURCE 200809L
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/resource.h>
#include <sys/prctl.h>
#include <unistd.h>
#include <libavformat/avformat.h>
#include <libavutil/avutil.h>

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
    /* This proof intentionally supports one RTMP(S) output, not tee. */
    const char *target = argv[2];
    if (!(strncmp(target, "rtmp://", 7) == 0 ||
          strncmp(target, "rtmps://", 8) == 0) ||
        strpbrk(target, "@?#|[]\\ \r\n\t")) {
        fputs("invalid publisher target\n", stderr);
        return 2;
    }
    char key[51] = {0};
    AVFormatContext *in = NULL, *out = NULL;
    AVPacket *pkt = NULL;
    AVDictionary *options = NULL;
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
    stage = "credential validation";
    if (read_key(argv[3], key) < 0) goto done;

    stage = "input";
    if (avformat_open_input(&in, argv[1], NULL, NULL) < 0 ||
        avformat_find_stream_info(in, NULL) < 0) goto done;
    stage = "output setup";
    if (avformat_alloc_output_context2(&out, NULL, "flv", target) < 0 || !out)
        goto done;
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
    if (avio_open2(&out->pb, target, AVIO_FLAG_WRITE, NULL, &options) < 0)
        goto done;
    /* An ignored protocol option is a failure, not a credential-less publish. */
    if (av_dict_get(options, "rtmp_playpath", NULL, 0)) goto done;
    av_dict_free(&options);
    stage = "header";
    if (avformat_write_header(out, NULL) < 0) goto done;
    stage = "remux";
    pkt = av_packet_alloc();
    if (!pkt) goto done;
    int read_result;
    while ((read_result = av_read_frame(in, pkt)) >= 0) {
        int i = pkt->stream_index;
        av_packet_rescale_ts(pkt, in->streams[i]->time_base,
                             out->streams[i]->time_base);
        pkt->pos = -1;
        if (av_interleaved_write_frame(out, pkt) < 0) goto done;
        av_packet_unref(pkt);
    }
    if (read_result != AVERROR_EOF || av_write_trailer(out) < 0) goto done;
    result = 0;
done:
    wipe(key, sizeof key);
    av_dict_free(&options);
    av_packet_free(&pkt);
    if (out) {
        if (out->pb) avio_closep(&out->pb);
        avformat_free_context(out);
    }
    avformat_close_input(&in);
    if (result) fprintf(stderr, "publisher failed: %s\n", stage);
    return result;
}

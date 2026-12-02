/* Freestanding ARM Linux EABI syscall & minimal stdio shim for mlv2_guard on Windows arm-none-eabi-gcc. */
#ifndef MLV2_GUARD_FREESTANDING_H
#define MLV2_GUARD_FREESTANDING_H

#include <stdarg.h>
#include <stddef.h>
#include <stdint.h>

typedef int pid_t;
typedef int ssize_t;
typedef long off_t;

#define EOF (-1)
#define O_RDONLY 0
#define EAGAIN 11
#define __WALL 0x40000000
#define WNOHANG 1
#define WIFSTOPPED(s) (((s) & 0xff) == 0x7f)
#define WIFEXITED(s)  (((s) & 0x7f) == 0)
#define WIFSIGNALED(s) (((signed char)(((s) & 0x7f) + 1) >> 1) > 0)

#define PTRACE_PEEKTEXT 1
#define PTRACE_POKETEXT 4
#define PTRACE_GETREGS  12
#define PTRACE_ATTACH   16
#define PTRACE_DETACH   17

static int errno = 0;

static inline int _sc1(int nr, int a0) {
    register int r0 __asm__("r0") = a0;
    register int r7 __asm__("r7") = nr;
    __asm__ volatile("svc #0" : "+r"(r0) : "r"(r7) : "memory");
    return r0;
}
static inline int _sc3(int nr, int a0, int a1, int a2) {
    register int r0 __asm__("r0") = a0, r1 __asm__("r1") = a1, r2 __asm__("r2") = a2;
    register int r7 __asm__("r7") = nr;
    __asm__ volatile("svc #0" : "+r"(r0) : "r"(r1), "r"(r2), "r"(r7) : "memory");
    return r0;
}
static inline int _sc4(int nr, int a0, int a1, int a2, int a3) {
    register int r0 __asm__("r0") = a0, r1 __asm__("r1") = a1, r2 __asm__("r2") = a2, r3 __asm__("r3") = a3;
    register int r7 __asm__("r7") = nr;
    __asm__ volatile("svc #0" : "+r"(r0) : "r"(r1), "r"(r2), "r"(r3), "r"(r7) : "memory");
    return r0;
}
static inline int _sc6(int nr, int a0, int a1, int a2, int a3, int a4, int a5) {
    register int r0 __asm__("r0") = a0, r1 __asm__("r1") = a1, r2 __asm__("r2") = a2, r3 __asm__("r3") = a3;
    register int r4 __asm__("r4") = a4, r5 __asm__("r5") = a5;
    register int r7 __asm__("r7") = nr;
    __asm__ volatile("svc #0" : "+r"(r0) : "r"(r1), "r"(r2), "r"(r3), "r"(r4), "r"(r5), "r"(r7) : "memory");
    return r0;
}

static int _set_err(int r) {
    if (r < 0 && r >= -4095) { errno = -r; return -1; }
    return r;
}

static int open(const char *p, int flags, ...) { return _set_err(_sc3(5, (int)p, flags, 0)); }
static int close(int fd) { return _set_err(_sc1(6, fd)); }
static ssize_t read(int fd, void *buf, size_t n) { return _set_err(_sc3(3, fd, (int)buf, (int)n)); }
static ssize_t write(int fd, const void *buf, size_t n) { return _set_err(_sc3(4, fd, (int)buf, (int)n)); }
static ssize_t pread(int fd, void *buf, size_t n, off_t off) {
    uint64_t uoff = (uint64_t)(uint32_t)off;
    /* ARM EABI 64-bit arg on even register pair (r4, r5) for SYS_pread64 (180) */
    return _set_err(_sc6(180, fd, (int)buf, (int)n, 0, (int)(uoff & 0xffffffffu), (int)(uoff >> 32)));
}
static pid_t waitpid(pid_t pid, int *status, int opts) {
    return _set_err(_sc4(114, pid, (int)status, opts, 0));
}
static long ptrace(int req, pid_t pid, void *addr, void *data) {
    if (req == PTRACE_PEEKTEXT) {
        long word = 0;
        int r = _sc4(26, req, pid, (int)addr, (int)&word);
        if (r < 0 && r >= -4095) { errno = -r; return -1; }
        return word;
    }
    return _set_err(_sc4(26, req, pid, (int)addr, (int)data));
}

void *memset(void *dst, int c, size_t n) {
    unsigned char *d = (unsigned char *)dst;
    while (n--) *d++ = (unsigned char)c;
    return dst;
}
void *memcpy(void *dst, const void *src, size_t n) {
    unsigned char *d = (unsigned char *)dst;
    const unsigned char *s = (const unsigned char *)src;
    while (n--) *d++ = *s++;
    return dst;
}
int memcmp(const void *a, const void *b, size_t n) {
    const unsigned char *pa = (const unsigned char *)a, *pb = (const unsigned char *)b;
    while (n--) { if (*pa != *pb) return (int)*pa - (int)*pb; pa++; pb++; }
    return 0;
}
size_t strlen(const char *s) { const char *p = s; while (*p) p++; return (size_t)(p - s); }
int strcmp(const char *a, const char *b) {
    while (*a && *a == *b) { a++; b++; }
    return (int)(unsigned char)*a - (int)(unsigned char)*b;
}
size_t strcspn(const char *s, const char *rej) {
    size_t i = 0;
    for (; s[i]; i++) {
        for (const char *r = rej; *r; r++) if (s[i] == *r) return i;
    }
    return i;
}
char *strstr(const char *h, const char *n) {
    if (!*n) return (char *)h;
    size_t nl = strlen(n);
    for (; *h; h++) if (!memcmp(h, n, nl)) return (char *)h;
    return NULL;
}
long strtol(const char *s, char **endptr, int base) {
    const char *p = s;
    while (*p == ' ' || *p == '\t') p++;
    int neg = 0;
    if (*p == '-') { neg = 1; p++; } else if (*p == '+') p++;
    if (!base) {
        if (p[0] == '0' && (p[1] == 'x' || p[1] == 'X')) { base = 16; p += 2; }
        else base = 10;
    }
    unsigned long v = 0;
    const char *start = p;
    while (*p) {
        int d = (*p >= '0' && *p <= '9') ? (*p - '0')
              : (*p >= 'a' && *p <= 'f') ? (*p - 'a' + 10)
              : (*p >= 'A' && *p <= 'F') ? (*p - 'A' + 10) : -1;
        if (d < 0 || d >= base) break;
        v = v * (unsigned)base + (unsigned)d;
        p++;
    }
    if (endptr) *endptr = (char *)(p == start ? s : p);
    return neg ? -(long)v : (long)v;
}

/* Minimal buffered FILE (read-only) */
typedef struct {
    int fd;
    int pos, len, eof;
    unsigned char buf[1024];
} FILE;
static FILE _files[4];
static FILE _stderr_obj = {2, 0, 0, 0, {0}};
#define stderr (&_stderr_obj)
#define stdout ((FILE *)0)
#define _IONBF 0
static void setvbuf(FILE *f, char *b, int m, size_t s) { (void)f; (void)b; (void)m; (void)s; }

static FILE *fopen(const char *path, const char *mode) {
    (void)mode;
    int fd = open(path, O_RDONLY);
    if (fd < 0) return NULL;
    for (int i = 0; i < 4; i++) {
        if (_files[i].fd == 0) {
            _files[i].fd = fd;
            _files[i].pos = _files[i].len = _files[i].eof = 0;
            return &_files[i];
        }
    }
    close(fd);
    return NULL;
}
static int fclose(FILE *f) {
    if (!f) return 0;
    int r = close(f->fd);
    f->fd = 0;
    return r;
}
static int _fill(FILE *f) {
    if (f->pos < f->len) return 1;
    if (f->eof) return 0;
    ssize_t n = read(f->fd, f->buf, sizeof(f->buf));
    if (n <= 0) { f->eof = 1; return 0; }
    f->pos = 0;
    f->len = (int)n;
    return 1;
}
static int fgetc(FILE *f) {
    if (!_fill(f)) return EOF;
    return f->buf[f->pos++];
}
static size_t fread(void *ptr, size_t sz, size_t cnt, FILE *f) {
    size_t want = sz * cnt, done = 0;
    unsigned char *out = (unsigned char *)ptr;
    while (done < want && _fill(f)) {
        size_t avail = (size_t)(f->len - f->pos);
        size_t take = want - done < avail ? want - done : avail;
        memcpy(out + done, f->buf + f->pos, take);
        f->pos += (int)take;
        done += take;
    }
    return sz ? done / sz : 0;
}
static char *fgets(char *s, int size, FILE *f) {
    int i = 0;
    while (i + 1 < size) {
        int c = fgetc(f);
        if (c == EOF) break;
        s[i++] = (char)c;
        if (c == '\n') break;
    }
    if (!i) return NULL;
    s[i] = 0;
    return s;
}

/* Minimal DIR over getdents64 (217) */
struct dirent { char d_name[256]; };
typedef struct {
    int fd;
    int pos, len;
    unsigned char buf[1024];
    struct dirent ent;
} DIR;
static DIR _dirs[2];
static DIR *opendir(const char *path) {
    int fd = open(path, O_RDONLY | 040000);
    if (fd < 0) return NULL;
    for (int i = 0; i < 2; i++) {
        if (_dirs[i].fd == 0) {
            _dirs[i].fd = fd;
            _dirs[i].pos = _dirs[i].len = 0;
            return &_dirs[i];
        }
    }
    close(fd);
    return NULL;
}
static int closedir(DIR *d) {
    if (!d) return 0;
    int r = close(d->fd);
    d->fd = 0;
    return r;
}
struct _linux_dirent64 {
    uint64_t d_ino;
    int64_t  d_off;
    uint16_t d_reclen;
    uint8_t  d_type;
    char     d_name[1];
};
static struct dirent *readdir(DIR *d) {
    if (d->pos >= d->len) {
        int n = _sc3(217, d->fd, (int)d->buf, sizeof(d->buf));
        if (n <= 0) return NULL;
        d->pos = 0;
        d->len = n;
    }
    struct _linux_dirent64 *de = (struct _linux_dirent64 *)(d->buf + d->pos);
    d->pos += de->d_reclen;
    size_t i = 0;
    while (i + 1 < sizeof(d->ent.d_name) && de->d_name[i]) { d->ent.d_name[i] = de->d_name[i]; i++; }
    d->ent.d_name[i] = 0;
    return &d->ent;
}

/* Minimal vsnprintf / printf / fprintf / sscanf */
static int _vsnprintf(char *out, size_t cap, const char *fmt, va_list ap) {
    size_t pos = 0;
    #define _PUTC(ch) do { if (pos + 1 < cap) out[pos] = (ch); pos++; } while (0)
    while (*fmt) {
        if (*fmt != '%') { _PUTC(*fmt++); continue; }
        fmt++;
        int zero = 0, width = 0, is_long = 0;
        if (*fmt == '0') { zero = 1; fmt++; }
        while (*fmt >= '0' && *fmt <= '9') { width = width * 10 + (*fmt++ - '0'); }
        if (*fmt == 'l') { is_long = 1; fmt++; }
        char spec = *fmt ? *fmt++ : '\0';
        if (spec == 's') {
            const char *s = va_arg(ap, const char *);
            if (!s) s = "(null)";
            while (*s) _PUTC(*s++);
        } else if (spec == 'd' || spec == 'u' || spec == 'x') {
            char tmp[32];
            int neg = 0, n = 0;
            unsigned long uv;
            if (spec == 'd') {
                long sv = is_long ? va_arg(ap, long) : (long)va_arg(ap, int);
                if (sv < 0) { neg = 1; uv = (unsigned long)(-sv); }
                else uv = (unsigned long)sv;
            } else {
                uv = is_long ? va_arg(ap, unsigned long) : (unsigned long)va_arg(ap, unsigned int);
            }
            unsigned base = (spec == 'x') ? 16u : 10u;
            do {
                unsigned d = (unsigned)(uv % base);
                tmp[n++] = (char)(d < 10 ? ('0' + d) : ('a' + d - 10));
                uv /= base;
            } while (uv);
            int pad = width - n - neg;
            if (neg && !zero) _PUTC('-');
            while (pad-- > 0) _PUTC(zero ? '0' : ' ');
            if (neg && zero) _PUTC('-');
            while (n--) _PUTC(tmp[n]);
        } else if (spec) {
            _PUTC('%'); _PUTC(spec);
        }
    }
    if (cap) out[pos < cap ? pos : cap - 1] = 0;
    return (int)pos;
}
static int snprintf(char *out, size_t cap, const char *fmt, ...) {
    va_list ap; va_start(ap, fmt); int r = _vsnprintf(out, cap, fmt, ap); va_end(ap); return r;
}
static int fprintf(FILE *f, const char *fmt, ...) {
    char buf[256];
    va_list ap; va_start(ap, fmt); int n = _vsnprintf(buf, sizeof(buf), fmt, ap); va_end(ap);
    size_t w = (size_t)(n < (int)sizeof(buf) ? n : (int)sizeof(buf) - 1);
    write(f == stderr ? 2 : 1, buf, w);
    return (int)w;
}
static int printf(const char *fmt, ...) {
    char buf[256];
    va_list ap; va_start(ap, fmt); int n = _vsnprintf(buf, sizeof(buf), fmt, ap); va_end(ap);
    size_t w = (size_t)(n < (int)sizeof(buf) ? n : (int)sizeof(buf) - 1);
    write(1, buf, w);
    return (int)w;
}

static int _hex_word(const char **pp, unsigned *out) {
    const char *p = *pp;
    unsigned v = 0;
    int got = 0;
    while (*p) {
        int d = (*p >= '0' && *p <= '9') ? (*p - '0')
              : (*p >= 'a' && *p <= 'f') ? (*p - 'a' + 10)
              : (*p >= 'A' && *p <= 'F') ? (*p - 'A' + 10) : -1;
        if (d < 0) break;
        v = (v << 4) | (unsigned)d;
        p++; got = 1;
    }
    if (!got) return 0;
    *pp = p; *out = v; return 1;
}
/* Supports "%x-%x %*4s %x" and "%x-%x %4s" for /proc/pid/maps parsing */
static int sscanf(const char *s, const char *fmt, ...) {
    va_list ap; va_start(ap, fmt);
    const char *p = s;
    int matched = 0;
    if (*fmt == '%' && fmt[1] == 'x' && fmt[2] == '-' && fmt[3] == '%' && fmt[4] == 'x') {
        unsigned *lo = va_arg(ap, unsigned *), *hi = va_arg(ap, unsigned *);
        if (!_hex_word(&p, lo) || *p != '-') goto out;
        p++;
        if (!_hex_word(&p, hi)) goto out;
        matched = 2;
        while (*p == ' ') p++;
        if (strstr(fmt, "%*4s")) {
            int k = 0;
            while (*p && *p != ' ' && k < 4) { p++; k++; }
            if (!k) goto out;
            while (*p == ' ') p++;
            unsigned *off = va_arg(ap, unsigned *);
            if (!_hex_word(&p, off)) goto out;
            matched = 3;
        } else if (strstr(fmt, "%4s")) {
            char *perms = va_arg(ap, char *);
            int k = 0;
            while (*p && *p != ' ' && k < 4) { perms[k++] = *p++; }
            if (!k) goto out;
            perms[k] = 0;
            matched = 3;
        }
    }
out:
    va_end(ap);
    return matched;
}

int main(int argc, char **argv);
__attribute__((naked, used)) void _start(void) {
    __asm__ volatile(
        "ldr r0, [sp]\n"
        "add r1, sp, #4\n"
        "bl main\n"
        "mov r7, #1\n"
        "svc #0\n"
    );
}

#endif

/* Returning user-space payload for the Version-screen GUI RAM loader.
 * Launches Mod Loader v2 + staged mods from /log/mlv2/ via a detached double-fork.
 */
#include "payload.h"

static long sc1(long n, long a) {
    register long r0 __asm__("r0") = a, r7 __asm__("r7") = n;
    __asm__ volatile("svc #0" : "+r"(r0) : "r"(r7) : "memory", "cc");
    return r0;
}

static long sc3(long n, long a, long b, long c) {
    register long r0 __asm__("r0") = a, r1 __asm__("r1") = b, r2 __asm__("r2") = c;
    register long r7 __asm__("r7") = n;
    __asm__ volatile("svc #0" : "+r"(r0) : "r"(r1), "r"(r2), "r"(r7) : "memory", "cc");
    return r0;
}

static long sc4(long n, long a, long b, long c, long d) {
    register long r0 __asm__("r0") = a, r1 __asm__("r1") = b, r2 __asm__("r2") = c, r3 __asm__("r3") = d;
    register long r7 __asm__("r7") = n;
    __asm__ volatile("svc #0" : "+r"(r0) : "r"(r1), "r"(r2), "r"(r3), "r"(r7) : "memory", "cc");
    return r0;
}

static unsigned result(struct ram_api *api, const char *text) {
    unsigned i;
    if (!api || api->version != RAM_ABI || api->size != sizeof(*api) || api->capacity < 9u) {
        return 0u;
    }
    for (i = 0u; i < 8u && text[i]; ++i) {
        api->text[i] = text[i];
    }
    api->text[i] = '\0';
    return RAM_RETURN;
}

unsigned payload_entry(struct ram_api *api) {
    static const char scr[] = "/log/mlv2/load_mods.sh";
    static const char sh[]  = "/bin/sh";
    static const char ok[]  = "MODS ON";
    static const char noscr[] = "NO SCR";
    static const char fer[] = "FORK ER";

    long fd = sc3(5 /* SYS_open */, (long)scr, 0 /* O_RDONLY */, 0);
    if (fd < 0) {
        return result(api, noscr);
    }
    sc1(6 /* SYS_close */, fd);

    long p1 = sc1(2 /* SYS_fork */, 0);
    if (p1 < 0) {
        return result(api, fer);
    }
    if (p1 > 0) {
        int st = 0;
        sc4(114 /* SYS_wait4 */, p1, (long)&st, 0, 0);
        return result(api, ok);
    }

    sc1(66 /* SYS_setsid */, 0);
    long p2 = sc1(2 /* SYS_fork */, 0);
    if (p2 != 0) {
        sc1(1 /* SYS_exit */, 0);
    }

    const char *argv[3];
    const char *envp[1];
    argv[0] = sh;
    argv[1] = scr;
    argv[2] = 0;
    envp[0] = 0;
    sc3(11 /* SYS_execve */, (long)sh, (long)argv, (long)envp);
    sc1(1 /* SYS_exit */, 127);
    return 0u;
}

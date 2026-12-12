/* LiveAfTap (SMOD v2) -- Sony ZV-E10 FW 2.02/2.03
 *
 * Hooks MrpwGetObject::{CommandFunction,DataFunction} in libInfraRemote.so:
 *   - 0xAF000000: safe 64B echo + max_len/txid
 *   - 0xAF000001: VPH YUV0/YUV1 MMIO (0xf3441200..0xf34412fc)
 *   - 0xAF000002: full-res 1024x348 8-bit luma frame from VPH YUV0 DRAM (356352 B)
 */
#include <stdint.h>

#define LAT_MAGIC           0x5441464Cu /* "LAFT" */
#define VPH_PAGE_PA         0xF3440000u
#define VPH_AIF_PA          0xF3441000u
#define FRAME_W             1024u
#define FRAME_H             348u
#define FRAME_BYTES         (FRAME_W * FRAME_H)

#define AVCAM_PHYS_BASE     0x035C6000u
#define AVCAM_CTRL_PA       0x04565C00u
#define AVCAM_CTRL_VA       0x64565C00u
#define AVCAM_DBG_FN_PA     0x037806B8u
#define PUBLISH_ENTRY_PA    0x037FF11Cu
#define FACEINFO_SING_PA    0x0427E028u

#define ORIL_MAGIC_0        0xEA00000Au
#define ORIL_MAGIC_1        0x4C49524Fu /* "ORIL" */
#define ORIL_VERSION        0x00000004u
#define ORIL_DATA_VA_EXP    0x64560700u
#define ORIL_DATA_SZ_EXP    0x000D7A20u

#define O_RDWR_SYNC         0x00101002

struct st {
    uint32_t magic;
    uint32_t active;
    uint32_t last_handle;
    uint32_t frame_seq;
    uint32_t avcam_patched;
    uint32_t pending_x1_q16;
    uint32_t pending_y1_q16;
    uint32_t det_active;
    uint32_t hook_err;
    uint32_t oril_0;
    uint32_t oril_b8;
    uint32_t box_seq;
    uint32_t geometry;
    uint32_t armed;
    uint32_t pending;
};
_Static_assert(sizeof(struct st) <= 64, "LiveAfTap BSS overflow");

#define DBG_STATUS   0xAF000020u
#define DBG_PAUSE    0xAF000021u
#define DBG_RESUME   0xAF000022u
#define DBG_SNAPSHOT 0xAF000023u
#define DBG_SLOT_BASE 0xAF000030u

static int is_slot_read(uint32_t handle) {
    return handle - DBG_SLOT_BASE < 8u;
}

extern uint8_t __smod_bss[] __attribute__((visibility("hidden")));
#define ST ((struct st *)__smod_bss)

extern uint32_t lat_orig_cmd(void *self, const uint32_t *op_info, uint32_t a2)
    __attribute__((visibility("hidden")));
extern uint32_t lat_orig_data(void *self, const uint32_t *op_info, uint8_t *buf,
                              int max_len, int *out_bytes, int arg5)
    __attribute__((visibility("hidden")));

static long sc3(long n, long a, long b, long c) {
    register long r0 __asm__("r0") = a, r1 __asm__("r1") = b, r2 __asm__("r2") = c;
    register long r7 __asm__("r7") = n;
    __asm__ volatile("svc #0" : "+r"(r0) : "r"(r1), "r"(r2), "r"(r7) : "memory");
    return r0;
}

static long sc6(long n, long a, long b, long c, long d, long e, long f) {
    register long r0 __asm__("r0") = a, r1 __asm__("r1") = b, r2 __asm__("r2") = c,
                  r3 __asm__("r3") = d, r4 __asm__("r4") = e, r5 __asm__("r5") = f;
    register long r7 __asm__("r7") = n;
    __asm__ volatile("svc #0" : "+r"(r0) : "r"(r1), "r"(r2), "r"(r3), "r"(r4), "r"(r5), "r"(r7) : "memory");
    return r0;
}

static volatile uint8_t *map_region(long fd, uint32_t pa, uint32_t size, int prot) {
    uint32_t off = pa & 0xfffu;
    uint32_t map_sz = (size + off + 0xfffu) & ~0xfffu;
    long r = sc6(192 /* mmap2 */, 0, (long)map_sz, prot, 1 /* MAP_SHARED */, fd, (long)(pa >> 12));
    if (r < 0 && r >= -4095) return (volatile uint8_t *)0;
    return (volatile uint8_t *)(r + off);
}

static void unmap_region(volatile uint8_t *ptr, uint32_t pa, uint32_t size) {
    uint32_t off = pa & 0xfffu;
    uint32_t map_sz = (size + off + 0xfffu) & ~0xfffu;
    sc3(91 /* munmap */, (long)(ptr - off), (long)map_sz, 0);
}

static void wr_u32(uint8_t *p, uint32_t v) {
    p[0] = (uint8_t)(v & 0xffu);
    p[1] = (uint8_t)((v >> 8) & 0xffu);
    p[2] = (uint8_t)((v >> 16) & 0xffu);
    p[3] = (uint8_t)((v >> 24) & 0xffu);
}

static void wr_u16(uint8_t *p, uint16_t v) {
    p[0] = (uint8_t)(v & 0xffu);
    p[1] = (uint8_t)((v >> 8) & 0xffu);
}

extern const uint32_t lat_publish_stub[21] __attribute__((visibility("hidden")));

static long open_dev_mem(int flags) {
    char dev[16];
    const char *d = "/dev/mem";
    uint32_t i = 0;
    while (d[i]) { dev[i] = d[i]; i++; }
    dev[i] = '\0';
    return sc3(5 /* open */, (long)dev, flags, 0);
}

static int avcam_verify_oril(long fd) {
    volatile uint8_t *hdr = map_region(fd, AVCAM_PHYS_BASE, 0x100u, 1 /* PROT_READ */);
    if (!hdr) {
        ST->hook_err = 21u;
        return 0;
    }
    volatile const uint32_t *w = (volatile const uint32_t *)hdr;
    ST->oril_0 = w[0];
    ST->oril_b8 = w[0xB8u >> 2];
    int ok = (w[0] == ORIL_MAGIC_0 && w[1] == ORIL_MAGIC_1 && w[2] == ORIL_VERSION &&
              w[0xB8u >> 2] == ORIL_DATA_VA_EXP && w[0xBCu >> 2] == ORIL_DATA_SZ_EXP);
    unmap_region(hdr, AVCAM_PHYS_BASE, 0x100u);
    if (!ok) ST->hook_err = 22u;
    return ok;
}

/* Original 88-byte span at 0x637806b8 in the verified AV-CAM image. */
static const uint32_t avcam_stock_words[22] = {
    0x2181b40eu, 0xb0a2b530u, 0x4605ab25u, 0x4c1a4668u,
    0x2b04f853u, 0x9321447cu, 0xfab2f36eu, 0xdb261e02u,
    0x2a814b16u, 0x2281bf28u, 0x785b58e3u, 0x0301f1d3u,
    0x2300bf38u, 0xd10c2d01u, 0x4b11b1cbu, 0x6819447bu,
    0x18503110u, 0x7f00f5b0u, 0xeb01d811u, 0x601a0242u,
    0xb143e00du, 0x447b4b0bu
};
#define STUB_HEAD  0xBF004770u
#define PUBLISH_OLD 0xB921B100u
#define PUBLISH_NEW 0xBACEF781u

static uint32_t patched_word(uint32_t i) {
    return i == 0u ? STUB_HEAD : lat_publish_stub[i - 1u];
}

static int avcam_install_hook(int enable) {
    long fd = open_dev_mem(O_RDWR_SYNC);
    if (fd < 0) {
        ST->hook_err = (uint32_t)(-fd) | 0x1000u;
        return 0;
    }
    if (!avcam_verify_oril(fd)) {
        sc3(6 /* close */, fd, 0, 0);
        return 0;
    }
    volatile uint8_t *pg_ctrl = map_region(fd, AVCAM_CTRL_PA, 32u, 3);
    volatile uint8_t *pg_stub = map_region(fd, AVCAM_DBG_FN_PA, sizeof(avcam_stock_words), 3);
    volatile uint8_t *pg_pub = map_region(fd, PUBLISH_ENTRY_PA, 4u, 3);
    int ok = 0;
    ST->hook_err = 23u;
    if (!pg_ctrl || !pg_stub || !pg_pub) goto out;

    volatile uint32_t *ctrl = (volatile uint32_t *)pg_ctrl;
    volatile uint32_t *dw = (volatile uint32_t *)pg_stub;
    volatile uint32_t *pub = (volatile uint32_t *)pg_pub;
    ST->hook_err = 24u;
    if (*pub != (enable ? PUBLISH_OLD : PUBLISH_NEW)) goto out;
    for (uint32_t i = 0; i < 22u; i++) {
        if (dw[i] != (enable ? avcam_stock_words[i] : patched_word(i))) goto out;
    }

    if (enable) {
        for (uint32_t i = 1u; i < 8u; i++) ctrl[i] = 0u;
        ctrl[0] = LAT_MAGIC;
        dw[0] = STUB_HEAD;
        __asm__ volatile("dsb sy" ::: "memory");
        for (uint32_t i = 1u; i < 22u; i++) dw[i] = patched_word(i);
        __asm__ volatile("dsb sy" ::: "memory");
        *pub = PUBLISH_NEW;
    } else {
        ctrl[1] = 0u;
        ctrl[0] = 0u;
        *pub = PUBLISH_OLD;
        __asm__ volatile("dsb sy" ::: "memory");
        for (uint32_t i = 1u; i < 22u; i++) dw[i] = avcam_stock_words[i];
        __asm__ volatile("dsb sy" ::: "memory");
        dw[0] = avcam_stock_words[0];
        ST->det_active = 0u;
    }
    __asm__ volatile("dsb sy" ::: "memory");
    ST->avcam_patched = enable ? 1u : 0u;
    ST->hook_err = 0u;
    ok = 1;
out:
    if (pg_pub) unmap_region(pg_pub, PUBLISH_ENTRY_PA, 4u);
    if (pg_stub) unmap_region(pg_stub, AVCAM_DBG_FN_PA, sizeof(avcam_stock_words));
    if (pg_ctrl) unmap_region(pg_ctrl, AVCAM_CTRL_PA, 32u);
    sc3(6 /* close */, fd, 0, 0);
    return ok;
}

static int avcam_set_box(uint32_t active, uint32_t x1, uint32_t y1, uint32_t x2, uint32_t y2) {
    long fd = open_dev_mem(O_RDWR_SYNC);
    if (fd < 0) return 0;
    volatile uint8_t *pg = map_region(fd, AVCAM_CTRL_PA, 32u, 3);
    int ok = 0;
    if (pg) {
        volatile uint32_t *ctrl = (volatile uint32_t *)pg;
        if (ctrl[0] == LAT_MAGIC) {
            if (active) {
                uint32_t w = ST->geometry >> 16, h = ST->geometry & 0xffffu;
                uint32_t px1 = (x1 * w) >> 16, py1 = (y1 * h) >> 16;
                uint32_t px2 = (x2 * w) >> 16, py2 = (y2 * h) >> 16;
                if (px2 > px1 && py2 > py1) {
                    uint32_t seq = ST->box_seq + 2u;
                    if (!seq) seq = 2u;
                    ST->box_seq = seq;
                    ctrl[1] = seq - 1u;
                    __asm__ volatile("dmb sy" ::: "memory");
                    ctrl[2] = px1; ctrl[3] = py1;
                    ctrl[4] = px2; ctrl[5] = py2;
                    __asm__ volatile("dmb sy" ::: "memory");
                    ctrl[1] = seq;
                    ok = 1;
                }
            } else {
                ctrl[1] = 0u;
                ok = 1;
            }
            __asm__ volatile("dsb sy" ::: "memory");
        }
        unmap_region(pg, AVCAM_CTRL_PA, 32u);
    }
    if (ok) ST->det_active = active;
    sc3(6 /* close */, fd, 0, 0);
    return ok;
}

__attribute__((visibility("default"))) void lat_on(int reason) {
    (void)reason;
    ST->magic = LAT_MAGIC;
    ST->geometry = (640u << 16) | 480u;
    ST->armed = 1u;
    ST->pending = 0u;
    ST->active = 1u;
}

__attribute__((visibility("default"))) void lat_off(int reason) {
    (void)reason;
    if (ST->avcam_patched) avcam_install_hook(0);
    ST->active = 0u;
}

typedef void (*set_lv_fn_t)(uint8_t status);
typedef uint32_t (*exec_auth_fn_t)(const uint32_t *op_info, const uint8_t *buf, uint32_t len);
#define FN_SET_LV_STATUS ((set_lv_fn_t)0x2037CDC5u)   /* libInfraRemote.so + 0x00694dc4 | 1 */
#define FN_EXEC_AUTH     ((exec_auth_fn_t)0x203801BDu) /* libInfraRemote.so + 0x006981bc | 1 */

__attribute__((visibility("default")))
uint32_t lat_hook_cmd(void *self, const uint32_t *op_info, uint32_t a2) {
    uint32_t handle = op_info ? op_info[3] : 0u;
    if (ST->active && (handle & 0xFF000000u) == 0xAF000000u) {
        if (handle == 0xAF000003u) {
            uint32_t fake_op[8];
            for (uint32_t i = 0; i < 8u; i++) fake_op[i] = op_info ? op_info[i] : 0u;
            fake_op[1] = (fake_op[1] & 0xffff0000u) | 0x9201u;
            fake_op[3] = 1u; fake_op[4] = 0u; fake_op[5] = 0u;
            (void)FN_EXEC_AUTH(fake_op, (const uint8_t *)0, 0u);
            fake_op[3] = 2u;
            (void)FN_EXEC_AUTH(fake_op, (const uint8_t *)0, 0u);
            fake_op[1] = (fake_op[1] & 0xffff0000u) | 0x9202u;
            fake_op[3] = 0x12cu;
            (void)FN_EXEC_AUTH(fake_op, (const uint8_t *)0, 0u);
            (void)FN_EXEC_AUTH(fake_op, (const uint8_t *)0, 0u);
            fake_op[1] = (fake_op[1] & 0xffff0000u) | 0x9201u;
            fake_op[3] = 3u;
            (void)FN_EXEC_AUTH(fake_op, (const uint8_t *)0, 0u);
            FN_SET_LV_STATUS(1u);
        } else if (handle == 0xAF000011u) {
            if (!ST->avcam_patched && !avcam_install_hook(1)) return 0x2002u;
        } else if (handle == DBG_PAUSE || handle == 0xAF000005u || handle == 0xAF000004u) {
            ST->pending = 0u;
            if (ST->avcam_patched && !avcam_set_box(0u, 0u, 0u, 0u, 0u)) return 0x2002u;
            if (handle == DBG_PAUSE) ST->armed = 0u;
            if (handle == 0xAF000004u) FN_SET_LV_STATUS(0u);
        } else if (handle == DBG_RESUME) {
            ST->pending = 0u;
            ST->armed = 1u;
        } else if ((handle & 0xFFF00000u) == 0xAF300000u) {
            uint32_t w = (handle >> 10) & 0x3ffu, h = handle & 0x3ffu;
            if (ST->armed || w < 16u || h < 16u) return 0x2002u;
            ST->geometry = (w << 16) | h;
        } else if ((handle & 0xFFF00000u) == 0xAF100000u) {
            if (!ST->armed) return 0x2002u;
            ST->pending = 1u;
            uint32_t x1_10 = (handle >> 10) & 0x3FFu;
            uint32_t y1_10 = handle & 0x3FFu;
            ST->pending_x1_q16 = x1_10 << 6;
            ST->pending_y1_q16 = y1_10 << 6;
        } else if ((handle & 0xFFF00000u) == 0xAF200000u) {
            if (!ST->armed || !ST->pending) return 0x2002u;
            ST->pending = 0u;
            uint32_t x2_10 = (handle >> 10) & 0x3FFu;
            uint32_t y2_10 = handle & 0x3FFu;
            if (!ST->avcam_patched && !avcam_install_hook(1)) return 0x2002u;
            if (!avcam_set_box(1u, ST->pending_x1_q16, ST->pending_y1_q16, x2_10 << 6, y2_10 << 6))
                return 0x2002u;
        } else if (handle != DBG_STATUS && handle != DBG_SNAPSHOT && !is_slot_read(handle) &&
                   handle != 0xAF000000u && handle != 0xAF000001u &&
                   handle != 0xAF000002u && handle != 0xAF000010u) {
            return 0x2002u;
        }
        uint8_t *s = (uint8_t *)self;
        s[0x14] = 1u;
        *(uint32_t *)(s + 0x18) = 0u;
        *(uint32_t *)(s + 0x20) = 0u;
        *(uint32_t *)(s + 0x24) = 0u;
        ST->last_handle = handle;
        return 0x2001u; /* PTP_RC_OK */
    }
    return lat_orig_cmd(self, op_info, a2);
}

static void debug_slot(uint8_t *p, uint32_t index) {
    wr_u32(p + 20, index);
    long fd = open_dev_mem(0);
    if (fd < 0) return;
    volatile uint8_t *m = map_region(fd, FACEINFO_SING_PA, 0x600u, 1);
    if (m) {
        volatile const uint32_t *ring = (volatile const uint32_t *)m;
        volatile const uint32_t *slot = ring + 1u + index * 47u;
        uint32_t active = ring[0x5e4u / 4u], tag = slot[45];
        __asm__ volatile("dmb sy" ::: "memory");
        uint32_t wh = slot[3], count = slot[4];
        uint32_t x1 = slot[7], y1 = slot[8], x2 = slot[9], y2 = slot[10];
        __asm__ volatile("dmb sy" ::: "memory");
        wr_u32(p + 16, 1u);
        wr_u32(p + 24, active);
        if (active < 8u && active == ring[0x5e4u / 4u] && tag == slot[45]) {
            wr_u32(p + 16, 3u);
            wr_u32(p + 28, wh); wr_u32(p + 32, count & 0xffffu);
            wr_u32(p + 36, tag);
            wr_u32(p + 40, x1); wr_u32(p + 44, y1);
            wr_u32(p + 48, x2); wr_u32(p + 52, y2);
        }
        unmap_region(m, FACEINFO_SING_PA, 0x600u);
    }
    sc3(6, fd, 0, 0);
}

static void debug_snapshot(uint8_t *p) {
    long fd = open_dev_mem(0);
    if (fd < 0) return;
    uint32_t flags = 0u;
    volatile uint8_t *m = map_region(fd, AVCAM_CTRL_PA, 32u, 1);
    if (m) {
        volatile const uint32_t *c = (volatile const uint32_t *)m;
        flags |= 1u;
        wr_u32(p + 56, c[1]);
        wr_u32(p + 60, c[6]);
        unmap_region(m, AVCAM_CTRL_PA, 32u);
    }
    m = map_region(fd, FACEINFO_SING_PA, 0x600u, 1);
    if (m) {
        volatile const uint32_t *ring = (volatile const uint32_t *)m;
        flags |= 2u;
        uint32_t idx = ring[0x5e4u / 4u];
        wr_u32(p + 20, idx);
        if (idx < 8u) {
            __asm__ volatile("dmb sy" ::: "memory");
            volatile const uint32_t *slot = ring + 1u + idx * 47u;
            uint32_t wh = slot[3], count = slot[4], tag = slot[45];
            uint32_t x1 = slot[7], y1 = slot[8], x2 = slot[9], y2 = slot[10];
            __asm__ volatile("dmb sy" ::: "memory");
            if (idx == ring[0x5e4u / 4u] && tag == slot[45]) {
                flags |= 4u;
                wr_u32(p + 24, wh); wr_u32(p + 28, count & 0xffffu);
                wr_u32(p + 32, tag);
                wr_u32(p + 36, x1); wr_u32(p + 40, y1);
                wr_u32(p + 44, x2); wr_u32(p + 48, y2);
            }
        }
        unmap_region(m, FACEINFO_SING_PA, 0x600u);
    }
    m = map_region(fd, PUBLISH_ENTRY_PA, 4u, 1);
    if (m) {
        uint32_t branch = *(volatile const uint32_t *)m;
        wr_u32(p + 52, branch);
        if (branch == PUBLISH_NEW) flags |= 8u;
        unmap_region(m, PUBLISH_ENTRY_PA, 4u);
    }
    m = map_region(fd, AVCAM_DBG_FN_PA, 88u, 1);
    if (m) {
        volatile const uint32_t *stub = (volatile const uint32_t *)m;
        uint32_t i = 0;
        while (i < 22u && stub[i] == patched_word(i)) ++i;
        if (i == 22u) flags |= 16u;
        unmap_region(m, AVCAM_DBG_FN_PA, 88u);
    }
    wr_u32(p + 16, flags);
    sc3(6, fd, 0, 0);
}

__attribute__((visibility("default")))
uint32_t lat_hook_data(void *self, const uint32_t *op_info, uint8_t *buf,
                       int max_len, int *out_bytes, int arg5) {
    uint32_t handle = op_info ? op_info[3] : 0u;
    if (!ST->active || (handle & 0xFF000000u) != 0xAF000000u) {
        return lat_orig_data(self, op_info, buf, max_len, out_bytes, arg5);
    }

    uint8_t *s = (uint8_t *)self;
    if (s[0x14] == 0u) {
        if (out_bytes) *out_bytes = 0;
        return 0u;
    }
    s[0x14] = 0u;

    uint32_t payload_sz = 64u;
    if (handle == 0xAF000001u) payload_sz = 272u;
    else if (handle == 0xAF000002u) payload_sz = 16u + FRAME_BYTES;

    if (max_len < (int)(12u + payload_sz)) {
        if (out_bytes) *out_bytes = 0;
        return 0x2002u;
    }

    uint32_t txid = op_info[2];
    uint16_t opcode = (uint16_t)(op_info[1] & 0xffffu);
    wr_u32(buf + 0, 12u + payload_sz);
    wr_u16(buf + 4, 2u);
    wr_u16(buf + 6, opcode);
    wr_u32(buf + 8, txid);

    uint8_t *p = buf + 12;
    ST->frame_seq++;
    wr_u32(p + 0, LAT_MAGIC);
    wr_u32(p + 4, ST->frame_seq);
    wr_u32(p + 8, (handle == 0xAF000002u) ? FRAME_W : (uint32_t)max_len);
    wr_u32(p + 12, (handle == 0xAF000002u) ? FRAME_H : handle);
    if (handle == DBG_STATUS || handle == DBG_SNAPSHOT || is_slot_read(handle)) {
        for (uint32_t i = 16u; i < 64u; i++) p[i] = 0u;
        if (handle == DBG_STATUS) {
            wr_u32(p + 16, 1u); /* debug protocol version */
            wr_u32(p + 20, ST->avcam_patched);
            wr_u32(p + 24, ST->hook_err);
            wr_u32(p + 28, ST->armed);
            wr_u32(p + 32, ST->geometry >> 16);
            wr_u32(p + 36, ST->geometry & 0xffffu);
            wr_u32(p + 40, ST->det_active ? ST->box_seq : 0u);
            wr_u32(p + 44, 1u); /* bit 0: indexed FaceInfo field reads */
        } else if (handle == DBG_SNAPSHOT) {
            debug_snapshot(p);
        } else {
            debug_slot(p, handle - DBG_SLOT_BASE);
        }
        if (out_bytes) *out_bytes = (int)(12u + payload_sz);
        return 0u;
    }

    if (handle == 0xAF000001u || handle == 0xAF000002u || handle == 0xAF000010u) {
        long fd = open_dev_mem(0 /* O_RDONLY */);
        if (fd >= 0) {
            if (handle == 0xAF000010u) {
                wr_u32(p + 16u, ST->hook_err);
                wr_u32(p + 20u, ST->oril_0);
                wr_u32(p + 24u, ST->oril_b8);
                wr_u32(p + 28u, ST->avcam_patched);
                volatile uint8_t *pg_c = map_region(fd, AVCAM_CTRL_PA, 32u, 1);
                if (pg_c) {
                    for (uint32_t i = 0; i < 8u; i++) {
                        wr_u32(p + 16u + i * 4u, ((volatile const uint32_t *)pg_c)[i]);
                    }
                    unmap_region(pg_c, AVCAM_CTRL_PA, 32u);
                }
                if (ST->hook_err != 0u) {
                    wr_u32(p + 16u, ST->hook_err);
                    wr_u32(p + 20u, ST->oril_0);
                    wr_u32(p + 24u, ST->oril_b8);
                    wr_u32(p + 28u, ST->avcam_patched);
                }
                volatile uint8_t *pg_f = map_region(fd, FACEINFO_SING_PA, 0x600u, 1);
                if (pg_f) {
                    uint32_t idx = *(volatile const uint32_t *)(pg_f + 0x5E4u);
                    wr_u32(p + 48u, idx);
                    if (idx < 8u) {
                        volatile const uint8_t *slot = pg_f + 4u + idx * 0xBCu;
                        wr_u32(p + 52u, *(volatile const uint32_t *)(slot + 0x0Cu));
                        wr_u32(p + 56u, *(volatile const uint32_t *)(slot + 0x10u));
                        wr_u32(p + 60u, *(volatile const uint32_t *)(slot + 0x1Cu));
                    }
                    unmap_region(pg_f, FACEINFO_SING_PA, 0x600u);
                }
                sc3(6 /* close */, fd, 0, 0);
                if (out_bytes) *out_bytes = (int)(12u + payload_sz);
                return 0u;
            }
            uint32_t yuv0_pa = 0u;
            uint32_t stride = 1024u;
            volatile uint8_t *pg1 = map_region(fd, VPH_AIF_PA, 4096u, 1);
            if (pg1) {
                yuv0_pa = *(volatile const uint32_t *)(pg1 + 0x24cu) & 0x7fffffffu;
                if (!yuv0_pa) {
                    yuv0_pa = *(volatile const uint32_t *)(pg1 + 0x220u) & 0x7fffffffu;
                }
                uint32_t st = *(volatile const uint32_t *)(pg1 + 0x224u);
                if (st >= 320u && st <= 4096u) stride = st;
                if (handle == 0xAF000001u) {
                    for (uint32_t i = 0; i < 32u; i++) {
                        uint32_t v0 = *(volatile const uint32_t *)(pg1 + 0x200u + i * 4u);
                        uint32_t v1 = *(volatile const uint32_t *)(pg1 + 0x280u + i * 4u);
                        wr_u32(p + 12u + i * 4u, v0);
                        wr_u32(p + 140u + i * 4u, v1);
                    }
                    wr_u32(p + 268u, yuv0_pa);
                }
                unmap_region(pg1, VPH_AIF_PA, 4096u);
            }
            if (handle == 0xAF000002u && yuv0_pa >= 0x01000000u && yuv0_pa < 0x40000000u) {
                uint32_t map_sz = FRAME_H * stride;
                volatile uint8_t *ypg = map_region(fd, yuv0_pa, map_sz, 1);
                if (ypg) {
                    uint8_t *dst = p + 16u;
                    for (uint32_t y = 0; y < FRAME_H; y++) {
                        volatile const uint32_t *s32 = (volatile const uint32_t *)(ypg + y * stride);
                        uint32_t *d32 = (uint32_t *)(dst + y * FRAME_W);
                        for (uint32_t x = 0; x < FRAME_W / 4u; x++) {
                            d32[x] = s32[x];
                        }
                    }
                    unmap_region(ypg, yuv0_pa, map_sz);
                }
            }
            sc3(6 /* close */, fd, 0, 0);
        }
    }

    if (out_bytes) *out_bytes = (int)(12u + payload_sz);
    return 0u;
}

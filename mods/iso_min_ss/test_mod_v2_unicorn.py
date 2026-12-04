"""Cortex-A5 Thumb Unicorn tests for IsoMinSS.mod (Sony ZV-E10 FW 2.02/2.03).

Verifies:
1. SMOD v2 + SMNU packaging (6 options: 1/60s..1/2000s, default 2 = 1/250s).
2. ON writes mode=0, denom=250, numer=1 to PA 0x0448E734..0x0448E73C; OFF restores
   the original mode/denom/numer; CFG updates denom while active.
3. Fail-closed: wrong ORIL header leaves 0x0448E734..0x0448E73C untouched.
4. Retail ZV-E10 av-cam.bin AE consumer (0x63bd3fdc) computes Tv=0x1800 (1/256s)
   from the mod's written values (skipped if .local/dumps/av-cam.bin is absent).
"""
from __future__ import annotations

import hashlib
import struct
import sys
import unittest
from pathlib import Path

import unicorn as uc
from unicorn import arm_const as A

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT))
from mods.tools.smod import parse_smod  # noqa: E402

MOD_PATH = (
    Path(sys.argv[1])
    if len(sys.argv) > 1 and not sys.argv[1].startswith("-")
    else (PROJECT_ROOT / ".local/out/zve10-mods/iso_min_ss/IsoMinSS.mod")
)
AVCAM_PATH = PROJECT_ROOT / ".local/dumps/av-cam.bin"
AVCAM_SHA = "bc6cba98c1ce5ef9c7692b9701ed855c25958d285a646ef90dc3fdf398f5c4fa"

VA_BASE = 0x635C6000
PA_BASE = 0x035C6000
VA2PA = 0x60000000

MINSS_MODE_PA = 0x0448E734
MINSS_DENOM_PA = 0x0448E738
MINSS_NUMER_PA = 0x0448E73C
PREF_BASE_VA = 0x6448E434

MOD_BASE = 0x40AB3000
STOP = 0x3F000000
STACK = 0x20000000
MMAP_BASE = 0x50000000

DENOMS = [60, 125, 250, 500, 1000, 2000]


def _make_oril_header() -> bytes:
    buf = bytearray(4096)
    struct.pack_into("<III", buf, 0, 0xEA00000A, 0x4C49524F, 4)
    struct.pack_into("<II", buf, 0xB8, 0x64560700, 0x000D7A20)
    return bytes(buf)


def _unpack_v2(blob: bytes):
    magic, ver, flags, _name, code_sz, _fnv, bss, on_off, off_off, hooks = struct.unpack_from(
        "<III32s6I", blob, 0
    )
    assert magic == 0x444F4D53 and ver == 2 and hooks == 0
    code = blob[68 : 68 + code_sz]
    pos = 68 + code_sz
    smnu_magic, nitems, bss_cfg_off, _, cfg_off = struct.unpack_from("<IBBHI", blob, pos)
    assert smnu_magic == 0x554E4D53 and nitems == 1
    pos += 12
    opt_count, default_val, _label, raw_opts = struct.unpack_from("<BB2x24s108s", blob, pos)
    opts = [raw_opts[i * 18 : (i + 1) * 18].split(b"\x00", 1)[0].decode("ascii") for i in range(opt_count)]
    return code, bss, on_off, off_off, flags, cfg_off, bss_cfg_off, opt_count, default_val, opts


class _Harness:
    def __init__(self, blob: bytes, *, bad_oril: bool = False) -> None:
        self.smod = parse_smod(blob)
        (
            self.code,
            self.bss_size,
            self.on_off,
            self.off_off,
            self.flags,
            self.cfg_off,
            self.bss_cfg_off,
            _,
            _,
            _,
        ) = _unpack_v2(blob)
        self.mu = uc.Uc(uc.UC_ARCH_ARM, uc.UC_MODE_THUMB)
        self.mu.mem_map(MOD_BASE, 0x10000)
        self.mu.mem_map(STACK, 0x10000)
        self.mu.mem_map(STOP, 0x1000)
        self.mu.mem_map(MMAP_BASE, 0x10000)

        self.mu.mem_write(MOD_BASE, self.code)
        self.bss_addr = MOD_BASE + len(self.code)
        self.mu.mem_write(self.bss_addr, b"\x00" * self.bss_size)

        # Simulated physical pages mapped via /dev/mem mmap2
        self.oril_page = bytearray(_make_oril_header())
        if bad_oril:
            struct.pack_into("<I", self.oril_page, 0xB8, 0xDEAD0000)

        self.pref_page = bytearray(4096)
        # Stock initial values: mode=1 (Auto Standard), denom=1000, numer=1
        off = MINSS_MODE_PA & 0xFFF
        struct.pack_into("<III", self.pref_page, off, 1, 1000, 0xBEEF0001)

        self.mmap_cursor = MMAP_BASE
        self.mapped: dict[int, int] = {}  # page_va -> phys_page_base
        self.logs: list[bytes] = []
        self._fds: dict[int, str] = {}
        self._next_fd = 10

        self.mu.hook_add(uc.UC_HOOK_INTR, self._on_intr)

    def _sync_back(self) -> None:
        for va, pa in self.mapped.items():
            raw = bytes(self.mu.mem_read(va, 4096))
            if pa == PA_BASE:
                self.oril_page[:] = raw
            elif pa == (MINSS_MODE_PA & ~0xFFF):
                self.pref_page[:] = raw

    def _on_intr(self, mu: uc.Uc, intno: int, _user) -> None:
        if intno != 2:  # SWI / SVC
            return
        nr = mu.reg_read(A.UC_ARM_REG_R7)
        r0 = mu.reg_read(A.UC_ARM_REG_R0)
        r1 = mu.reg_read(A.UC_ARM_REG_R1)
        r2 = mu.reg_read(A.UC_ARM_REG_R2)
        r5 = mu.reg_read(A.UC_ARM_REG_R5)

        if nr == 5:  # open
            path = bytes(mu.mem_read(r0, 64)).split(b"\x00", 1)[0].decode("latin1")
            fd = self._next_fd
            self._next_fd += 1
            self._fds[fd] = path
            mu.reg_write(A.UC_ARM_REG_R0, fd)
        elif nr == 6:  # close
            self._fds.pop(r0, None)
            mu.reg_write(A.UC_ARM_REG_R0, 0)
        elif nr == 4:  # write
            self.logs.append(bytes(mu.mem_read(r1, r2)))
            mu.reg_write(A.UC_ARM_REG_R0, r2)
        elif nr == 192:  # mmap2
            pa = (r5 << 12) & 0xFFFFFFFF
            va = self.mmap_cursor
            self.mmap_cursor += 4096
            self.mapped[va] = pa
            if pa == PA_BASE:
                mu.mem_write(va, bytes(self.oril_page))
            elif pa == (MINSS_MODE_PA & ~0xFFF):
                mu.mem_write(va, bytes(self.pref_page))
            mu.reg_write(A.UC_ARM_REG_R0, va)
        elif nr == 91:  # munmap
            self._sync_back()
            self.mapped.pop(r0, None)
            mu.reg_write(A.UC_ARM_REG_R0, 0)
        else:
            mu.reg_write(A.UC_ARM_REG_R0, (-38) & 0xFFFFFFFF)

    def call(self, entry_off: int, arg: int = 0) -> None:
        self.mu.reg_write(A.UC_ARM_REG_R0, arg)
        self.mu.reg_write(A.UC_ARM_REG_SP, STACK + 0xF000)
        self.mu.reg_write(A.UC_ARM_REG_LR, STOP | 1)
        self.mu.emu_start((MOD_BASE + entry_off) | 1, STOP)
        self._sync_back()

    def read_pref(self) -> tuple[int, int, int]:
        off = MINSS_MODE_PA & 0xFFF
        return struct.unpack_from("<III", self.pref_page, off)

    def set_cfg0(self, idx: int) -> None:
        # __smod_bss + 24 (cfg[0]); see struct st in iso_min_ss.c
        self.mu.mem_write(self.bss_addr + 24, bytes([idx]))


class IsoMinSSTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        if not MOD_PATH.is_file():
            raise unittest.SkipTest(f"Mod not built: {MOD_PATH}")
        cls.blob = MOD_PATH.read_bytes()

    def test_smod_header_and_smnu(self) -> None:
        smod = parse_smod(self.blob)
        self.assertEqual(smod.version, 2)
        self.assertEqual(smod.name, "ISO Min SS")
        self.assertEqual(smod.hook_count, 0)
        _, _, _, _, flags, cfg_off, bss_cfg_off, opt_count, default_val, opts = _unpack_v2(self.blob)
        self.assertTrue(flags & 32)  # SMOD_V2_FLAG_SUBMENU
        self.assertGreater(cfg_off, 0)
        self.assertEqual(bss_cfg_off, 24)
        self.assertEqual(opt_count, 6)
        self.assertEqual(default_val, 2)
        self.assertEqual(opts, ["1/60s", "1/125s", "1/250s", "1/500s", "1/1000s", "1/2000s"])

    def test_on_cfg_off_lifecycle(self) -> None:
        h = _Harness(self.blob)
        # Default cfg[0] = 0 in raw BSS -> set to default 2 (1/250s) as mlv2 core does
        h.set_cfg0(2)
        h.call(h.on_off, 0)
        mode, denom, numer_word = h.read_pref()
        self.assertEqual(mode, 0)
        self.assertEqual(denom, 250)
        self.assertEqual(numer_word & 0xFFFF, 1)
        self.assertEqual(numer_word >> 16, 0xBEEF)

        # Cycle through all 6 submenu options while active
        for idx, expected_denom in enumerate(DENOMS):
            h.set_cfg0(idx)
            h.call(h.cfg_off, 1)
            mode, denom, numer_word = h.read_pref()
            self.assertEqual(mode, 0)
            self.assertEqual(denom, expected_denom)
            self.assertEqual(numer_word & 0xFFFF, 1)

        # OFF restores original stock values
        h.call(h.off_off, 0)
        mode, denom, numer_word = h.read_pref()
        self.assertEqual((mode, denom, numer_word), (1, 1000, 0xBEEF0001))

    def test_fail_closed_on_bad_oril(self) -> None:
        h = _Harness(self.blob, bad_oril=True)
        h.set_cfg0(2)
        h.call(h.on_off, 0)
        self.assertEqual(h.read_pref(), (1, 1000, 0xBEEF0001))
        self.assertTrue(any(b"err=oril" in log for log in h.logs))

    def test_avcam_ae_consumer(self) -> None:
        if not AVCAM_PATH.is_file():
            self.skipTest("ZV-E10 av-cam.bin not staged locally")
        img = AVCAM_PATH.read_bytes()
        if hashlib.sha256(img).hexdigest() != AVCAM_SHA:
            self.fail("staged av-cam.bin SHA-256 mismatch")

        mu = uc.Uc(uc.UC_ARCH_ARM, uc.UC_MODE_THUMB)
        mu.mem_map(VA_BASE, 0x01400000)
        mu.mem_write(VA_BASE, img)
        mu.mem_map(STACK, 0x10000)

        mu.mem_write(PREF_BASE_VA + 0x300, struct.pack("<IIH", 0, 250, 1))
        mu.mem_write(STACK + 0x1000, struct.pack("<I", PREF_BASE_VA))
        mu.reg_write(A.UC_ARM_REG_R0, STACK + 0x1000)
        mu.reg_write(A.UC_ARM_REG_R1, STACK + 0x2000)
        mu.reg_write(A.UC_ARM_REG_SP, STACK + 0xF000)
        mu.emu_start(0x63BD3FDC | 1, 0x63BD40D2)
        m, d, n, tv = struct.unpack("<IIHH", mu.mem_read(STACK + 0x2500, 12))
        self.assertEqual((m, d, n, tv), (0, 250, 1, 0x1800))


if __name__ == "__main__":
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(IsoMinSSTests)
    res = unittest.TextTestRunner(verbosity=2).run(suite)
    sys.exit(0 if res.wasSuccessful() else 1)

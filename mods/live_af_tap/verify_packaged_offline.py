"""Replay the packaged mod with a saved AV-CAM image. No USB or hardware I/O."""
import argparse
import hashlib
import struct
from pathlib import Path

from elftools.elf.elffile import ELFFile
from unicorn import Uc, UC_ARCH_ARM, UC_HOOK_INTR, UC_MODE_THUMB
from unicorn.arm_const import (
    UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2,
    UC_ARM_REG_R3, UC_ARM_REG_R4, UC_ARM_REG_R5, UC_ARM_REG_R7, UC_ARM_REG_SP,
)

CODE, STACK, SELF, OP, RETURN = 0x10000000, 0x10010000, 0x10012000, 0x10012100, 0x10013000
CTRL, FACE, STUB = 0x04565C00, 0x0427E028, 0x037806B8
STAGE, FDT = 0x038FC12C, 0x037828A4
PUBLISH_PA = 0x037FF11C
PHYS = 0x035C6000
MAGIC = 0x5441464C


def fnv(data):
    v = 0x811C9DC5
    for b in data:
        v = ((v ^ b) * 16777619) & 0xffffffff
    return v


def package(path):
    data = path.read_bytes()
    magic, version, flags, name, size, checksum, bss, on, off, hooks = struct.unpack_from('<III32s6I', data)
    assert magic == int.from_bytes(b'SMOD', 'little') and version == 2 and name.rstrip(b'\0') == b'LiveAfTap'
    assert hooks == 2 and bss >= 44 and flags & 4
    start = 68 + hooks * 40
    code = data[start:start + size]
    assert fnv(code) == checksum
    trailer = data[start + size:]
    tag, nlib, nrel = struct.unpack_from('<4sHH', trailer)
    rel_start = 8 + 32 * nlib
    assert tag == b'RLC1' and len(trailer) == rel_start + 4 * nrel + 4
    assert fnv(trailer[:-4]) == struct.unpack_from('<I', trailer, len(trailer) - 4)[0]
    libs = [struct.unpack_from('<II24s', trailer, 8 + 32 * i)[2].rstrip(b'\0') for i in range(nlib)]
    relocs = [(w & 0xffffff, libs[w >> 24]) for w in struct.unpack_from(f'<{nrel}I', trailer, rel_start)]
    return code, on, off, relocs


def make_replay(code, fw, blocked_page=None):
    u = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    u.mem_map(CODE, 0x14000)
    u.mem_write(CODE, code)
    mapped = set()
    for pa in (PHYS, CTRL, FACE, STUB, STAGE, FDT, PUBLISH_PA):
        page = pa & ~0xfff
        u.mem_map(page, 0x1000)
        mapped.add(page)
        if page - PHYS < len(fw):
            u.mem_write(page, fw[page - PHYS:page - PHYS + 0x1000])
    failed_maps = []

    def svc(uc, _int, _data):
        n = uc.reg_read(UC_ARM_REG_R7)
        args = [uc.reg_read(r) for r in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3,
                                         UC_ARM_REG_R4, UC_ARM_REG_R5)]
        if n == 5:
            assert uc.mem_read(args[0], 9) == b'/dev/mem\0'
            ret = 3
        elif n == 192:
            assert args[4] == 3 and args[1] == 0x1000
            pa = args[5] << 12
            available = pa in mapped and pa != blocked_page
            if not available:
                failed_maps.append(pa)
            ret = pa if available else -14
        else:
            assert n in (6, 91), n
            ret = 0
        uc.reg_write(UC_ARM_REG_R0, ret & 0xffffffff)

    u.hook_add(UC_HOOK_INTR, svc)

    def call(entry, *args):
        sp = STACK + 0x1000 - 0x20
        u.reg_write(UC_ARM_REG_SP, sp)
        if len(args) > 4:
            u.mem_write(sp, struct.pack(f'<{len(args)-4}I', *args[4:]))
        u.reg_write(UC_ARM_REG_LR, RETURN | 1)
        for reg, val in zip((UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3), args):
            u.reg_write(reg, val)
        u.emu_start((CODE + entry) | 1, RETURN, count=20000)
        assert u.reg_read(UC_ARM_REG_PC) == RETURN
        return u.reg_read(UC_ARM_REG_R0)

    return u, call, failed_maps


def verify(mod, elf, image):
    code, on, off, relocs = package(mod)
    with elf.open('rb') as f:
        symbols = ELFFile(f).get_section_by_name('.symtab')
        cmd = symbols.get_symbol_by_name('lat_hook_cmd')[0]['st_value']
    fw = image.read_bytes()
    w = lambda u, p, n: struct.unpack(f'<{n}I', u.mem_read(p, 4*n))

    def send(u, call, handle):
        u.mem_write(OP, struct.pack('<8I', 0, 0x1009, 1, handle, 0, 0, 0, 0))
        return call(cmd, SELF, OP, 0)

    u, call, missed = make_replay(code, fw)
    stock = bytes(u.mem_read(STUB, 88))
    orig_calls = (w(u, STAGE, 1), w(u, FDT, 1), w(u, PUBLISH_PA, 1))
    call(on)
    assert send(u, call, 0xAF000011) == 0x2001
    assert w(u, CTRL, 1) == (MAGIC,)
    assert w(u, PUBLISH_PA, 1) == (0xBACEF781,)
    assert send(u, call, 0xAF100000 | (256 << 10) | 256) == 0x2001
    assert send(u, call, 0xAF200000 | (768 << 10) | 768) == 0x2001
    assert w(u, CTRL, 6) == (MAGIC, 2, 160, 120, 480, 360)
    assert not any(u.mem_read(FACE, 0x600))
    assert not missed
    print('PASS packaged install and box write with reference mappings; RAM write is not AF consumption')
    call(off)
    assert (w(u, STAGE, 1), w(u, FDT, 1), w(u, PUBLISH_PA, 1)) == orig_calls
    residual = sum(a != b for a, b in zip(stock, u.mem_read(STUB, 88)))
    print(f'rollback: {residual}/88 bytes differ')
    assert residual == 0, 'OFF did not restore the stock routine'

    biased = bytearray(code)
    shifts = {b'libcrypto.so.3': 0x100000, b'libm-2.11.2.so': 0x200000,
              b'libInfraRemote.so': 0x300000}
    assert any(lib == b'libInfraRemote.so' for _, lib in relocs)
    bad = []
    for offset, lib in relocs:
        value, = struct.unpack_from('<I', biased, offset)
        if lib in shifts and value in (CTRL, FACE):
            bad.append((lib.decode(), value))
        struct.pack_into('<I', biased, offset, (value + shifts.get(lib, 0)) & 0xffffffff)
    assert not bad, f'fixed physical addresses in relocation table: {bad}'
    u, call, missed = make_replay(bytes(biased), fw)
    call(on)
    assert send(u, call, 0xAF000011) == 0x2001
    assert send(u, call, 0xAF100000 | (256 << 10) | 256) == 0x2001
    assert send(u, call, 0xAF200000 | (768 << 10) | 768) == 0x2001
    assert w(u, CTRL, 6) == (MAGIC, 2, 160, 120, 480, 360)
    assert not any(u.mem_read(FACE, 0x600))
    assert not missed
    call(off)
    assert bytes(u.mem_read(STUB, 88)) == stock
    assert (w(u, STAGE, 1), w(u, FDT, 1), w(u, PUBLISH_PA, 1)) == orig_calls
    print('PASS box writes and exact code rollback with nonzero library biases')

    def snapshot(u):
        return tuple(bytes(u.mem_read(p, n)) for p, n in ((CTRL, 32), (STUB, 88), (STAGE, 4), (FDT, 4), (PUBLISH_PA, 4), (FACE, 0x600)))

    for blocked in (None, PUBLISH_PA & ~0xfff):
        u, call, missed = make_replay(code, fw, blocked)
        if blocked is None:
            # Alter the last word, not just the routine's prologue.
            u.mem_write(STUB + 84, b'\x00' * 4)
        before = snapshot(u)
        call(on)
        assert send(u, call, 0xAF000011) == 0x2002
        assert send(u, call, 0xAF100000 | (256 << 10) | 256) == 0x2001
        assert send(u, call, 0xAF200000 | (768 << 10) | 768) == 0x2002
        assert snapshot(u) == before, 'failed preflight modified camera RAM'
    print('PASS foreign code and failed mapping leave camera RAM untouched')
    print('module sha256:', hashlib.sha256(mod.read_bytes()).hexdigest())
    print('AV-CAM sha256:', hashlib.sha256(fw).hexdigest())
    print('VERDICT: offline packaging and code rollback passed')
    return 0


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('module', type=Path)
    parser.add_argument('elf', type=Path)
    parser.add_argument('image', type=Path)
    args = parser.parse_args()
    raise SystemExit(verify(args.module, args.elf, args.image))

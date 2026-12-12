"""Compare two packaged box writes against the AV-CAM paths the mod hooks."""
import argparse
import struct
from pathlib import Path

from elftools.elf.elffile import ELFFile
from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_READ
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_SP

from .verify_packaged_offline import CTRL, FACE, STUB, STAGE, FDT, OP, SELF, RETURN, STACK, make_replay, package

BASE = 0x635C6000
OFFSET = 0x60000000
SRC, DST = 0x10014000, 0x10014400
COPY, SERVICE, OUTPUT = 0x63AE83EC, 0x63C48E0C, 0x63796128
FDT_R0, FDT_R1 = 0x64264FB0, 0x64264DA4  # stock getter results
REGS = UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3


def replay(code, on, cmd, fw, corner1, corner2, count):
    u, call, missed = make_replay(code, fw)
    call(on)
    for handle in (0xAF000011, 0xAF100000 | corner1[0] << 10 | corner1[1],
                   0xAF200000 | corner2[0] << 10 | corner2[1]):
        u.mem_write(OP, struct.pack('<8I', 0, 0x1009, 1, handle, 0, 0, 0, 0))
        assert call(cmd, SELF, OP, 0) == 0x2001
    assert not missed
    ctrl = bytes(u.mem_read(CTRL, 32))
    face = bytes(u.mem_read(FACE, 0x600))
    assert struct.unpack_from('<I', ctrl, 4)[0] == 1
    mapped = set()

    def map_addr(addr):
        page = addr & ~0xfff
        if page not in mapped:
            u.mem_map(page, 0x1000)
            mapped.add(page)
            if 0 <= page - BASE < len(fw):
                u.mem_write(page, fw[page-BASE:page-BASE+0x1000])

    for a in (STUB + OFFSET, STAGE + OFFSET, FDT + OFFSET, CTRL + OFFSET, FACE + OFFSET,
              FDT_R0, FDT_R0 + 0x9f, FDT_R1, SRC, 0x63D87A9E, 0x63D21EB8, COPY, SERVICE, OUTPUT):
        map_addr(a)
    for a, n in ((STUB, 88), (STAGE, 4), (FDT, 4), (CTRL, 32), (FACE, 0x600)):
        u.mem_write(a + OFFSET, bytes(u.mem_read(a, n)))
    for a in (CTRL, FACE):  # count reads of the exact box-bearing ranges on either alias
        assert a + OFFSET != FDT_R0 and a + OFFSET != FDT_R1
    log, reads = [], []

    def read(_uc, _access, addr, size, _value, _data):
        for lo, hi, name in ((CTRL+4, CTRL+16, 'box control'), (FACE, FACE+0x600, 'FaceInfo slot')):
            for bias in (0, OFFSET):
                if addr < hi+bias and addr+size > lo+bias:
                    reads.append((name, addr, size))

    def hook(uc, addr, _size, _data):
        if addr == 0x63D21EB8:
            assert uc.reg_read(UC_ARM_REG_R3) == DST, 'FDT wrapper corrupted destination argument r3'
        if addr not in (COPY, SERVICE, OUTPUT):
            return
        r0, r1, r2, _ = (uc.reg_read(r) for r in REGS)
        if addr == COPY:
            assert (r0, r1, r2) == (DST, SRC, 0x28c)
            uc.mem_write(r0, bytes(uc.mem_read(r1, r2)))
        elif addr == SERVICE:
            uc.reg_write(UC_ARM_REG_R0, 0)
        else:
            log.append((r0, r1))
        uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))

    u.hook_add(UC_HOOK_CODE, hook)
    u.hook_add(UC_HOOK_MEM_READ, read)

    def branch(site, *args):
        # Execute the actual installed BL, wrapper, and stock callee up to the next instruction.
        u.reg_write(UC_ARM_REG_SP, STACK+0x1000)
        for reg, val in zip(REGS, args):
            u.reg_write(reg, val)
        u.emu_start(site | 1, site+4, count=20000)
        assert u.reg_read(UC_ARM_REG_PC) == site+4

    stage_src = bytearray((i & 0xff) for i in range(0x28c))
    struct.pack_into('<II', stage_src, 0x5c, 640, 480)
    u.mem_write(SRC, bytes(stage_src))
    branch(STAGE + OFFSET, DST, SRC)
    stage = bytes(u.mem_read(DST, len(stage_src)))
    assert stage == stage_src
    u.mem_write(DST, bytes(0x28c))
    u.mem_write(FDT_R0, bytes(0xa0))
    u.mem_write(FDT_R1, bytes(0xa0))
    u.mem_write(FDT_R0 + 0x98, bytes([count]))
    u.mem_write(FDT_R0 + 0x18, struct.pack('<3H', 11, 22, 33))
    u.mem_write(FDT_R1, struct.pack('<4H', 101, 202, 303, 404))
    branch(FDT + OFFSET, FDT_R0, FDT_R1, 0, DST)
    report = bytes(u.mem_read(DST, 0xcc))
    assert report[0xc4] == count
    assert len(log) == 0x33 and [x for x, _ in log] == list(range(0x60, 0x93))
    telemetry = struct.unpack('<8I', u.mem_read(CTRL + OFFSET, 32))
    assert telemetry[5:7] == (1, 1)
    return ctrl[8:16], face, stage, report, log, reads


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('module', type=Path)
    p.add_argument('elf', type=Path)
    p.add_argument('image', type=Path)
    a = p.parse_args()
    code, on, _, _ = package(a.module)
    with a.elf.open('rb') as f:
        cmd = ELFFile(f).get_section_by_name('.symtab').get_symbol_by_name('lat_hook_cmd')[0]['st_value']
    fw = a.image.read_bytes()
    reports = []
    for count in (0, 1):
        left = replay(code, on, cmd, fw, (64, 128), (256, 384), count)
        right = replay(code, on, cmd, fw, (512, 384), (896, 768), count)
        assert left[0] != right[0] and left[1] != right[1], 'fixture did not publish different boxes'
        assert left[2:5] == right[2:5] and not left[5] and not right[5], 'AV-CAM path saw a box change'
        print(f'Native face count {count}: both hook hit counters advanced; neither path read box fields; outputs identical across boxes')
        reports.append(left[3])
    assert reports[0] != reports[1], 'positive stock-input control did not change report'
    print('Positive control: changing stock face input changed the FDT report')
    print('VERDICT: patched call paths did not consume injected boxes; other native consumers unproven')


if __name__ == '__main__':
    main()

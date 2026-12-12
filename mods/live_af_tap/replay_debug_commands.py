"""Replay the packaged, allowlisted debug command protocol without a camera."""
import argparse
import struct
from pathlib import Path

from elftools.elf.elffile import ELFFile

from .verify_packaged_offline import CTRL, FACE, OP, PUBLISH_PA, SELF, STUB, make_replay, package

STATUS, PAUSE, RESUME, SNAPSHOT = range(0xaf000020, 0xaf000024)
GEOMETRY = 0xaf300000
BOX_A, BOX_B = 0xaf1200c0, 0xaf260240
OK, ERROR = 0x2001, 0x2002
BUF, N = OP + 0x100, OP + 0x200


def run(mod, elf, image):
    code, on, _, _ = package(mod)
    with elf.open('rb') as stream:
        symbols = ELFFile(stream).get_section_by_name('.symtab')
        cmd = symbols.get_symbol_by_name('lat_hook_cmd')[0]['st_value']
        data = symbols.get_symbol_by_name('lat_hook_data')[0]['st_value']
    u, call, missed = make_replay(code, image.read_bytes())
    call(on)

    def request(handle, expected=OK):
        u.mem_write(OP, struct.pack('<8I', 0, 0x1009, 7, handle, 0, 0, 0, 0))
        rc = call(cmd, SELF, OP, 0)
        assert rc == expected, (hex(handle), hex(rc), hex(expected))
        if rc == OK:
            # The data hook has two stack arguments beyond r0-r3.
            call(data, SELF, OP, BUF, 128, N, 0)
            n, = struct.unpack('<I', u.mem_read(N, 4))
            assert n == 76
            return struct.unpack('<16I', u.mem_read(BUF+12, 64))

    assert request(STATUS)[4:11] == (1, 0, 0, 1, 640, 480, 0)
    request(BOX_B, ERROR)  # orphan corner does not implicitly install
    request(0xaf000011)
    request(BOX_A)
    request(BOX_B)
    assert request(STATUS)[4:11] == (1, 1, 0, 1, 640, 480, 2)
    assert request(SNAPSHOT)[4] == 0x1f  # owned code, readable control and stable ring
    u.mem_write(FACE+4+0x1c, struct.pack('<4I', 1, 2, 3, 4))
    assert request(SNAPSHOT)[9:13] == (1, 2, 3, 4)
    code_before = (u.mem_read(STUB, 88), u.mem_read(PUBLISH_PA, 4))
    request(PAUSE)
    assert request(STATUS)[7:11] == (0, 640, 480, 0)
    request(BOX_A, ERROR)
    request(BOX_B, ERROR)
    request(GEOMETRY | (800 << 10) | 600)
    request(RESUME)
    request(BOX_B, ERROR)
    request(BOX_A)
    request(BOX_B)
    assert struct.unpack('<4I', u.mem_read(CTRL+8,16)) == (100, 112, 300, 337)
    request(GEOMETRY, ERROR)
    request(0xaf0000ef, ERROR)
    assert (u.mem_read(STUB,88), u.mem_read(PUBLISH_PA,4)) == code_before
    assert not missed
    print('PASS versioned status, fixed snapshot, pause/re-arm, geometry, invalid and orphan command rejection, unchanged executable bytes')


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    for name in ('module', 'elf', 'image'):
        p.add_argument(name, type=Path)
    a = p.parse_args()
    run(a.module, a.elf, a.image)

"""Offline replay of fixed FaceInfo record reads; no USB activity."""
import argparse
import struct
from pathlib import Path
from elftools.elf.elffile import ELFFile
from .verify_packaged_offline import CTRL, FACE, OP, PUBLISH_PA, SELF, STUB, make_replay, package


def run(mod, elf, image):
    code, on, _, _ = package(mod)
    with elf.open('rb') as f:
        syms = ELFFile(f).get_section_by_name('.symtab')
        cmd, data = (syms.get_symbol_by_name(n)[0]['st_value'] for n in ('lat_hook_cmd','lat_hook_data'))
    fw = image.read_bytes()
    for blocked in (None, FACE & ~0xfff):
        u, call, _ = make_replay(code, fw, blocked)
        call(on)
        buf, n = OP+0x100, OP+0x200
        regions = ((CTRL, 32),(FACE, 0x600),(STUB,88),(PUBLISH_PA,4))
        u.mem_write(FACE+0x5e4, struct.pack('<I', 4))
        for i in range(8):
            slot = FACE+4+i*0xbc
            u.mem_write(slot+0x0c, struct.pack('<6I', 0x01e00280, 1, 0xdeadbeef, 0xdeadbeef, i+10, i+20))
            u.mem_write(slot+0x24, struct.pack('<2I',i+30,i+40))
            u.mem_write(slot+0xb4, struct.pack('<I',100+i))
        before = [bytes(u.mem_read(a,s)) for a,s in regions]
        for i in range(9):
            h = 0xaf000030+i
            u.mem_write(OP, struct.pack('<8I',0,0x1009,7,h,0,0,0,0))
            rc = call(cmd,SELF,OP,0)
            assert rc == (0x2001 if i < 8 else 0x2002), (hex(h),hex(rc))
            if i == 8:
                continue
            call(data,SELF,OP,buf,128,n,0)
            assert struct.unpack('<I',u.mem_read(n,4)) == (76,)
            v=struct.unpack('<16I',u.mem_read(buf+12,64))
            assert v[3] == h and v[5] == i
            expected = (3,i,4,0x01e00280,1,100+i,i+10,i+20,i+30,i+40) if blocked is None else (0,i,0,0,0,0,0,0,0,0)
            assert v[4:14]==expected, v
            assert v[14:]==(0,0)
        assert before == [bytes(u.mem_read(a,s)) for a,s in regions]
    print('PASS eight named slot reads, mapping failure and out-of-range refusal; target and executable bytes unchanged')


if __name__ == '__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for name in ('module','elf','image'):
        p.add_argument(name,type=Path)
    a=p.parse_args()
    run(a.module,a.elf,a.image)

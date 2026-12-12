"""Execute packaged request -> stock FaceInfo producer -> stock consumer offline."""
import argparse
import struct
from pathlib import Path

from elftools.elf.elffile import ELFFile
from unicorn import UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_SP

from .verify_packaged_offline import CTRL, FACE, OP, RETURN, SELF, STACK, STUB, make_replay, package

BASE = 0x635C6000
BIAS = 0x60000000
PUBLISH = 0x637FF216
PUBLISH_ENTRY = 0x637FF11C
COMMIT = 0x63D39B08
CONSUMER = 0x63D390C4
SOURCE = 0x10014000
DEST = 0x10014400
RING = FACE + BIAS


def run(code, on, off, cmd, fw):
    u, call, missed = make_replay(code, fw)
    call(on)

    def send(handle):
        u.mem_write(OP, struct.pack('<8I', 0, 0x1009, 1, handle, 0, 0, 0, 0))
        assert call(cmd, SELF, OP, 0) == 0x2001

    send(0xAF000011)
    # Publish two boxes separated by complete stock ring wrap, then one stock box.
    mapped = set()
    def map_page(a):
        page = a & ~0xfff
        if page in mapped:
            return
        mapped.add(page)
        u.mem_map(page, 0x1000)
        if 0 <= page - BASE < len(fw):
            u.mem_write(page, fw[page-BASE:page-BASE+0x1000])

    for addr in (STUB+BIAS, PUBLISH, PUBLISH_ENTRY, CTRL+BIAS, RING, SOURCE,
                 COMMIT, CONSUMER, 0x637fefa4, 0x637fefec, 0x637fe734,
                 0x63d398ce, 0x63d31be8, 0x63d2f404, 0x63d3a108, 0x63d2cc58, 0x63d2f3c2,
                 0x64638120+0x726c, 0x6463a82c, 0x63d38f22):
        map_page(addr)
    u.mem_write(STUB+BIAS, bytes(u.mem_read(STUB, 88)))
    u.mem_write(PUBLISH_ENTRY, bytes(u.mem_read(PUBLISH_ENTRY-BIAS, 4)))
    guard_ptr, = struct.unpack_from('<I', fw, 0x64638120+0x726c-BASE)
    map_page(guard_ptr)
    u.mem_write(guard_ptr, struct.pack('<I', 1))
    # Bypass only logging, lifetime tracing, and post-consumer display/update.
    unrelated = {0x637eadd0, 0x637fe734, 0x63d38f22}
    map_page(0x637eadd0)
    u.hook_add(UC_HOOK_CODE, lambda uc,a,*_: uc.reg_write(UC_ARM_REG_PC,uc.reg_read(UC_ARM_REG_LR)) if a in unrelated else None)

    def rt(entry, end, r0, r1=0):
        u.reg_write(UC_ARM_REG_SP, STACK+0x1000)
        u.reg_write(UC_ARM_REG_LR, RETURN|1)
        u.reg_write(UC_ARM_REG_R0, r0)
        u.reg_write(UC_ARM_REG_R1, r1)
        u.emu_start(entry|1, end, count=10000)
        assert u.reg_read(UC_ARM_REG_PC) == end

    def publish(expected, stock_count=1):
        index, = struct.unpack('<I', u.mem_read(RING+0x5e4, 4))
        nxt = (index+1)%8
        # Supply genuine stock input geometry with one face and unrelated metadata.
        stock = bytearray(0x98)
        struct.pack_into('<HHI', stock, 0x14, 640, 480, stock_count)
        struct.pack_into('<I', stock, 8, 0x76543210)
        struct.pack_into('<4H', stock, 0x70, 20, 30, 40, 50)
        u.mem_write(SOURCE, bytes(stock))
        rt(PUBLISH, PUBLISH+4, RING+4+nxt*0xbc, SOURCE)
        rt(COMMIT, RETURN, RING)
        u.mem_write(DEST, bytes(0x100))
        rt(CONSUMER, RETURN, DEST)
        got = struct.unpack('<4I', u.mem_read(DEST+0x54, 16))
        assert got == expected, f'native consumer got {got}, expected {expected}'
        assert struct.unpack('<I',u.mem_read(RING+4+nxt*0xbc+4,4))[0] == 0x76543210

    for c1,c2,expected,repeats in (((128,128),(384,384),(80,60,240,180),9),
                                    ((512,512),(896,768),(320,240,560,360),3)):
        send(0xAF100000 | c1[0]<<10 | c1[1])
        send(0xAF200000 | c2[0]<<10 | c2[1])
        for _ in range(repeats):
            u.mem_write(CTRL+BIAS, bytes(u.mem_read(CTRL,32)))
            publish(expected)
            submitted, = struct.unpack('<I', u.mem_read(CTRL+BIAS+4, 4))
            accepted, = struct.unpack('<I', u.mem_read(CTRL+BIAS+24, 4))
            assert submitted and accepted == submitted
    publish((320,240,560,360), stock_count=0)
    seq, = struct.unpack("<I", u.mem_read(CTRL+BIAS+4, 4))
    u.mem_write(CTRL+BIAS+4, struct.pack("<I", seq | 1))
    publish((20,30,60,80))
    send(0xAF000005)
    u.mem_write(CTRL+BIAS, bytes(u.mem_read(CTRL,32)))
    publish((20,30,60,80))
    call(off)
    assert not missed
    assert bytes(u.mem_read(STUB,88))==fw[STUB+BIAS-BASE:STUB+BIAS-BASE+88]
    assert bytes(u.mem_read(PUBLISH_ENTRY-BIAS,4)) == fw[PUBLISH_ENTRY-BASE:PUBLISH_ENTRY-BASE+4]
    print('PASS: 13 injected publishes reached the stock FaceInfo consumer, including ring wrap and zero stock faces; incomplete update and clear preserved stock; OFF restored code')


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('module',type=Path); p.add_argument('elf',type=Path); p.add_argument('image',type=Path)
    a=p.parse_args()
    code,on,off,_=package(a.module)
    with a.elf.open('rb') as f:
        cmd=ELFFile(f).get_section_by_name('.symtab').get_symbol_by_name('lat_hook_cmd')[0]['st_value']
    run(code,on,off,cmd,a.image.read_bytes())


if __name__=='__main__':
    main()

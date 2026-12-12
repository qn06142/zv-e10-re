"""Replay the Thumb bytes that LiveAfTap installs on the AV-CAM core."""
import re
import struct
import unittest
from pathlib import Path

from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R1, UC_ARM_REG_SP

SOURCE = Path(__file__).with_name("live_af_tap.c")
STUB = 0x637806BC
CONTROL = 0x64565C00
SOURCE_RECORD = 0x10000
STACK = 0x11800
NATIVE_STAGE = 0x63D87A9E
NATIVE_FDT = 0x63D21EB8


def replay(entry, magic):
    text = SOURCE.read_text()
    constants = {
        name: int(value, 16)
        for name, value in re.findall(r"(?m)^#define\s+(\w+)\s+(0x[0-9a-fA-F]+)u?\b", text)
    }
    words = re.search(r"avcam_stub_words\[21\]\s*=\s*\{([^}]+)\}", text)
    assert words is not None
    code = struct.pack("<21I", *[
        constants[w] if w in constants else int(w.removesuffix("u"), 16)
        for w in map(str.strip, words[1].split(","))
    ])
    u = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    for base, size in [(STUB & ~0xFFF, 0x1000), (CONTROL & ~0xFFF, 0x1000), (SOURCE_RECORD, 0x3000)]:
        u.mem_map(base, size)
    u.mem_write(STUB, code)
    u.mem_write(CONTROL, struct.pack("<8I", constants["LAT_MAGIC"] if magic else 0, 1, 0, 0, 0, 0, 0, 0))
    u.mem_write(SOURCE_RECORD + 0x5C, struct.pack("<II", 640, 480))
    stop = NATIVE_FDT if entry else NATIVE_STAGE
    u.mem_map(stop & ~0xFFF, 0x1000)
    u.reg_write(UC_ARM_REG_SP, STACK)
    u.reg_write(UC_ARM_REG_LR, 0x12011)
    u.reg_write(UC_ARM_REG_R1, SOURCE_RECORD)
    u.emu_start((STUB + entry) | 1, stop, count=64)
    assert u.reg_read(UC_ARM_REG_PC) == stop
    assert u.reg_read(UC_ARM_REG_SP) == STACK
    return struct.unpack("<8I", u.mem_read(CONTROL, 32))


class TestAvcamStub(unittest.TestCase):
    def test_stage_hook_accepts_installed_control_block(self):
        self.assertEqual(replay(0, True)[4:], (SOURCE_RECORD, 0, 1, (640 << 16) | 480))

    def test_fdt_hook_accepts_installed_control_block(self):
        self.assertEqual(replay(0x28, True)[4:], (0, 1, 0, 0))

    def test_foreign_magic_does_not_change_state(self):
        for entry in (0, 0x28):
            with self.subTest(entry=entry):
                self.assertEqual(replay(entry, False)[4:], (0, 0, 0, 0))


if __name__ == "__main__":
    unittest.main()

"""Offline Unicorn tests for the Version-screen GUI launcher payload (gui_launcher.c -> ZVRAM001)."""
from __future__ import annotations

import struct
import sys
import unittest
import zlib
from pathlib import Path

from unicorn import UC_ARCH_ARM, UC_HOOK_CODE, UC_HOOK_INTR, UC_MODE_THUMB, UC_PROT_EXEC, UC_PROT_READ, UC_PROT_WRITE, Uc
from unicorn.arm_const import (
    UC_ARM_REG_LR,
    UC_ARM_REG_PC,
    UC_ARM_REG_R0,
    UC_ARM_REG_R1,
    UC_ARM_REG_R2,
    UC_ARM_REG_R3,
    UC_ARM_REG_R7,
    UC_ARM_REG_SP,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
PAYLOAD_PATH = REPO_ROOT / ".local/out/zve10-mlv2/mlv2_gui_payload.bin"
RAM_ABI = 1
RAM_RETURN = 0x52414D31


def _read_cstr(mu: Uc, addr: int, limit: int = 256) -> str:
    raw = bytes(mu.mem_read(addr, limit))
    return raw.split(b"\0", 1)[0].decode("latin1")


def _run_payload(blob: bytes, base: int, *, has_script: bool = True, fork_mode: str = "parent") -> tuple[int, str, list[tuple[int, object]]]:
    """Execute ZVRAM001 payload at `base + 0x20` under a modeled Linux EABI kernel."""
    assert blob[:8] == b"ZVRAM001"
    ver, hdr_sz, body_len, entry_off, crc, abi = struct.unpack_from("<6I", blob, 8)
    assert (ver, hdr_sz, abi) == (1, 32, RAM_ABI)
    assert 2 <= body_len <= 2048 and len(blob) == 32 + body_len
    assert (entry_off & 1) == 0 and entry_off < body_len
    assert zlib.crc32(blob[32:]) == crc

    mu = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    code_va = base
    stack_va = 0x20000000
    api_va = 0x21000000
    buf_va = 0x21000100
    stop_va = 0x3F000000

    mu.mem_map(code_va, 0x1000, UC_PROT_READ | UC_PROT_EXEC)
    mu.mem_write(code_va, blob[32:])
    mu.mem_map(stack_va, 0x10000, UC_PROT_READ | UC_PROT_WRITE)
    mu.mem_map(api_va, 0x1000, UC_PROT_READ | UC_PROT_WRITE)
    mu.mem_map(stop_va, 0x1000, UC_PROT_READ | UC_PROT_EXEC)

    # struct ram_api { unsigned version, size; char *text; unsigned capacity; }
    mu.mem_write(api_va, struct.pack("<4I", RAM_ABI, 16, buf_va, 16))
    events: list[tuple[int, object]] = []
    fork_calls = 0

    def hook_intr(_mu: Uc, _intno: int, _ud: object) -> None:
        nonlocal fork_calls
        nr = mu.reg_read(UC_ARM_REG_R7)
        r0 = mu.reg_read(UC_ARM_REG_R0)
        r1 = mu.reg_read(UC_ARM_REG_R1)
        r2 = mu.reg_read(UC_ARM_REG_R2)
        r3 = mu.reg_read(UC_ARM_REG_R3)
        ret = 0

        if nr == 5:  # open
            path = _read_cstr(mu, r0)
            events.append((nr, path))
            assert path == "/log/mlv2/load_mods.sh"
            ret = 42 if has_script else -2
        elif nr == 6:  # close
            events.append((nr, r0))
            assert r0 == 42
        elif nr == 2:  # fork
            fork_calls += 1
            events.append((nr, fork_calls))
            if fork_mode == "fail":
                ret = -12
            elif fork_mode == "parent":
                ret = 1234
            elif fork_mode == "child1":
                ret = 0 if fork_calls == 1 else 2345
            elif fork_mode == "grandchild":
                ret = 0
            else:
                raise AssertionError(fork_mode)
        elif nr == 114:  # wait4
            events.append((nr, r0))
            assert r0 == 1234
            mu.mem_write(r1, struct.pack("<I", 0))
            ret = r0
        elif nr == 66:  # setsid
            events.append((nr, None))
            ret = 100
        elif nr == 1:  # _exit
            events.append((nr, r0))
            mu.emu_stop()
            return
        elif nr == 11:  # execve
            exe = _read_cstr(mu, r0)
            a0_ptr, a1_ptr, a2_ptr = struct.unpack("<3I", mu.mem_read(r1, 12))
            e0_ptr = struct.unpack("<I", mu.mem_read(r2, 4))[0]
            argv = [_read_cstr(mu, a0_ptr), _read_cstr(mu, a1_ptr), a2_ptr]
            events.append((nr, (exe, argv, e0_ptr)))
            mu.emu_stop()
            return
        else:
            raise AssertionError(f"Unexpected syscall {nr}")
        mu.reg_write(UC_ARM_REG_R0, ret & 0xFFFFFFFF)

    def hook_code(_mu: Uc, addr: int, _sz: int, _ud: object) -> None:
        if not (code_va <= addr < code_va + len(blob) - 32 or addr == stop_va):
            raise AssertionError(f"PC escaped payload: {addr:#x}")

    mu.hook_add(UC_HOOK_INTR, hook_intr)
    mu.hook_add(UC_HOOK_CODE, hook_code)
    mu.reg_write(UC_ARM_REG_R0, api_va)
    mu.reg_write(UC_ARM_REG_SP, stack_va + 0xF000)
    mu.reg_write(UC_ARM_REG_LR, stop_va | 1)
    mu.emu_start((code_va + entry_off) | 1, stop_va, count=50_000)

    r0 = mu.reg_read(UC_ARM_REG_R0)
    txt = _read_cstr(mu, buf_va, 16)
    return r0, txt, events


class TestGuiLauncherPayload(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.blob = PAYLOAD_PATH.read_bytes()

    def test_parent_launches_and_returns_mods_on_at_two_biases(self) -> None:
        for base in (0x01000000, 0x02200000):
            rc, text, events = _run_payload(self.blob, base, has_script=True, fork_mode="parent")
            self.assertEqual(rc, RAM_RETURN)
            self.assertEqual(text, "MODS ON")
            self.assertEqual(events, [(5, "/log/mlv2/load_mods.sh"), (6, 42), (2, 1), (114, 1234)])

    def test_child1_detaches_and_exits_cleanly(self) -> None:
        rc, _text, events = _run_payload(self.blob, 0x01800000, has_script=True, fork_mode="child1")
        self.assertEqual(events, [(5, "/log/mlv2/load_mods.sh"), (6, 42), (2, 1), (66, None), (2, 2), (1, 0)])
        self.assertEqual(rc, 0)

    def test_grandchild_execs_load_mods_sh(self) -> None:
        _rc, _text, events = _run_payload(self.blob, 0x01800000, has_script=True, fork_mode="grandchild")
        self.assertEqual(
            events,
            [
                (5, "/log/mlv2/load_mods.sh"),
                (6, 42),
                (2, 1),
                (66, None),
                (2, 2),
                (11, ("/bin/sh", ["/bin/sh", "/log/mlv2/load_mods.sh", 0], 0)),
            ],
        )

    def test_missing_script_returns_no_scr(self) -> None:
        rc, text, events = _run_payload(self.blob, 0x01000000, has_script=False)
        self.assertEqual(rc, RAM_RETURN)
        self.assertEqual(text, "NO SCR")
        self.assertEqual(events, [(5, "/log/mlv2/load_mods.sh")])

    def test_fork_error_returns_fork_er(self) -> None:
        rc, text, events = _run_payload(self.blob, 0x01000000, has_script=True, fork_mode="fail")
        self.assertEqual(rc, RAM_RETURN)
        self.assertEqual(text, "FORK ER")
        self.assertEqual(events, [(5, "/log/mlv2/load_mods.sh"), (6, 42), (2, 1)])


if __name__ == "__main__":
    if len(sys.argv) > 1 and not sys.argv[1].startswith("-"):
        PAYLOAD_PATH = Path(sys.argv.pop(1)).resolve()
    unittest.main()

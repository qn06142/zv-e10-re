"""Automated offline Unicorn MMIO & call tracer for ZV-E10 av-cam.bin (v2.03).

Maps firmware + BSS, scratch heap, and full SoC/CamCore/DFE MMIO space
(0xf2000000..0xf4000000, 0xfc000000..0xfc400000), auto-stubs OS/log/poll loops,
and dumps grouped MMIO writes or diffs across scenarios in one deterministic run.
"""
import argparse
import hashlib
import json
from pathlib import Path
import struct
import sys

from unicorn import (
    UC_ARCH_ARM,
    UC_HOOK_CODE,
    UC_HOOK_MEM_INVALID,
    UC_HOOK_MEM_READ,
    UC_HOOK_MEM_WRITE,
    UC_MODE_THUMB,
    Uc,
)
from unicorn.arm_const import (
    UC_ARM_REG_C1_C0_2,
    UC_ARM_REG_CPSR,
    UC_ARM_REG_FPEXC,
    UC_ARM_REG_LR,
    UC_ARM_REG_PC,
    UC_ARM_REG_R0,
    UC_ARM_REG_R1,
    UC_ARM_REG_R2,
    UC_ARM_REG_R3,
    UC_ARM_REG_SP,
)

REPO = Path(__file__).resolve().parents[3]
FW_BASE = 0x635C6000
FW_END = 0x65000000
HEAP_BASE = 0x40000000
HEAP_SIZE = 0x00800000
STACK_TOP = 0x50010000
STOP_ADDR = 0x60000000

MMIO_RANGES = (
    (0xF2000000, 0x02000000),  # 0xf2000000..0xf3ffffff (ARB, CRG0/1, ISP0/1, IIF0/1, SYSV)
    (0xFC000000, 0x00400000),  # 0xfc000000..0xfc3fffff (DFE, SyncSeq, SLVSEC)
)

# Registers whose busy/ack bits auto-clear after write or read in polling loops.
AUTO_CLEAR_BITS = {
    0xF2A01030: 0x1,
    0xF2A11030: 0x1,
    0xF2A12030: 0x1,
    0xF2A32030: 0x1,
    0xF2A00030: 0xFFFFFFFF,
    0xF2A30030: 0xFFFFFFFF,
    0xF2A30060: 0xFFFFFFFF,
}

AUTO_SET_BITS = {
    0xF2A1102C: 0x2,  # PLL1 lock status
    0xF2A11004: 0x1,  # PLL1 ready status
    0xF2A1202C: 0x2,  # PLL2 lock status
    0xF2A12004: 0x1,  # PLL2 ready status
}

# Set/Clear MMIO register pairs where *_SET / *_CLR mutate a companion state word if needed,
# plus pure OS/logging stubs in av-cam.bin 2.03.
DEFAULT_STUBS = {
    0x635DF208: 0,  # OS irq/lock enter
    0x635DF224: 0,  # OS irq/lock exit
    0x635DF550: 0,  # semaphore/mutex wait
    0x635DF56C: 0,  # semaphore/mutex post
    0x635DF684: 0,
    0x635DF688: 0,
    0x635DF194: 0,
    0x635DF1B0: 0,
    0x635DF1CC: 0,
    0x63C48E92: 0,  # Backup/regulator property init check
    0x63DCF600: 0,
    0x63DCF606: 0,
    0x63AE1BA4: 0,
    0x637AD794: 0,  # delay_us
    0x63D0A678: 0,  # CamCore obj lock? returns handle/0
    0x63D0A67C: 0,  # CamCore obj init check
}


def find_firmware() -> bytes:
    for rel in (".local/dumps/firmware/av-cam.bin", ".local/dumps/av-cam.bin"):
        p = REPO / rel
        if p.is_file():
            data = p.read_bytes()
            if hashlib.md5(data).hexdigest() == "cdcae9d4fdbf66a33704a4c7564e346d":
                return data
    raise FileNotFoundError("Could not locate ZV-E10 av-cam.bin v2.03")


def mmio_block(addr: int) -> str:
    if 0xF2800000 <= addr < 0xF2810000:
        return "ARB"
    if 0xF2A00000 <= addr < 0xF2A40000:
        return "SOC_CRG"
    if 0xF3000000 <= addr < 0xF3020000:
        return "ISP0"
    if 0xF3100000 <= addr < 0xF3120000:
        return "ISP1"
    if 0xF3120000 <= addr < 0xF3122000:
        return "IIF0_SGC1"
    if 0xF3122000 <= addr < 0xF3124000:
        return "MIF"
    if 0xF3124000 <= addr < 0xF3130000:
        return "IIF1"
    if 0xF3400000 <= addr < 0xF3410000:
        return "SYSV"
    if 0xFC000000 <= addr < 0xFC100000:
        return "DFE"
    return "OTHER"


class CamTracer:
    def __init__(self, trace_calls: bool = False, max_call_depth: int = 8):
        self.fw = find_firmware()
        self.u = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
        self.u.mem_map(FW_BASE, FW_END - FW_BASE)
        self.u.mem_write(FW_BASE, self.fw)
        self.u.mem_map(HEAP_BASE, HEAP_SIZE)
        self.u.mem_map(STACK_TOP - 0x20000, 0x40000)
        self.u.mem_map(STOP_ADDR, 0x1000)
        for base, size in MMIO_RANGES:
            self.u.mem_map(base, size)

        self.u.reg_write(UC_ARM_REG_C1_C0_2, 0xF00000)
        self.u.reg_write(UC_ARM_REG_FPEXC, 0x40000000)

        self.heap_ptr = HEAP_BASE
        self.writes = []
        self.fw_logs = []
        self.call_log = []
        self.stubs = dict(DEFAULT_STUBS)
        self.callbacks = {}
        self.trace_calls = trace_calls
        self.max_call_depth = max_call_depth
        self.depth = 0
        self.capturing = False
        self.last_calls = []
        self._install_hooks()

    def alloc(self, size: int, align: int = 16) -> int:
        self.heap_ptr = (self.heap_ptr + align - 1) & ~(align - 1)
        addr = self.heap_ptr
        self.heap_ptr += max(size, align)
        self.u.mem_write(addr, b"\x00" * size)
        return addr

    def r32(self, addr: int) -> int:
        return struct.unpack("<I", self.u.mem_read(addr, 4))[0]

    def w32(self, addr: int, val: int) -> None:
        self.u.mem_write(addr, struct.pack("<I", val & 0xFFFFFFFF))

    def cstr(self, addr: int, limit: int = 160) -> str:
        try:
            raw = bytes(self.u.mem_read(addr, limit))
            return raw.split(b"\x00", 1)[0].decode("ascii", "replace")
        except Exception:
            return f"<bad:{addr:#x}>"

    def ret(self, val: int = 0) -> None:
        self.u.reg_write(UC_ARM_REG_R0, val & 0xFFFFFFFF)
        self.u.reg_write(UC_ARM_REG_PC, self.u.reg_read(UC_ARM_REG_LR))

    def _install_hooks(self) -> None:
        def on_code(uc, pc, size, _):
            if pc == 0x63AE8AD0:  # memset
                a0, a1, a2 = (uc.reg_read(r) for r in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2))
                uc.mem_write(a0, bytes([a1 & 0xFF]) * a2)
                self.ret(a0)
                return
            if pc == 0x63AE83EC:  # memcpy
                a0, a1, a2 = (uc.reg_read(r) for r in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2))
                uc.mem_write(a0, bytes(uc.mem_read(a1, a2)))
                self.ret(a0)
                return
            if pc == 0x6396F8C4:  # FW printf logger
                r0, r1, r2, r3 = (uc.reg_read(r) for r in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3))
                self.fw_logs.append((hex(uc.reg_read(UC_ARM_REG_LR)), self.cstr(r0), r1, r2, r3))
                self.ret(0)
                return
            if pc in self.callbacks:
                args = [uc.reg_read(r) for r in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3)]
                self.callbacks[pc](self, args)
                return
            if pc in self.stubs:
                self.ret(self.stubs[pc])
                return

            if size == 4:
                hw = struct.unpack("<HH", uc.mem_read(pc, 4))
                if (hw[0] & 0xF800) == 0xF000 and (hw[1] & 0xD000) == 0xD000:
                    self.last_calls.append(pc)
                    if len(self.last_calls) > 32:
                        self.last_calls.pop(0)
                    if self.trace_calls and self.capturing and self.depth <= self.max_call_depth:
                        s = (hw[0] >> 10) & 1
                        j1 = (hw[1] >> 13) & 1
                        j2 = (hw[1] >> 11) & 1
                        i1 = 1 ^ (j1 ^ s)
                        i2 = 1 ^ (j2 ^ s)
                        imm = (s << 24) | (i1 << 23) | (i2 << 22) | ((hw[0] & 0x3FF) << 12) | ((hw[1] & 0x7FF) << 1)
                        if s:
                            imm -= 1 << 25
                        dst = ((pc + 4) + imm) & 0xFFFFFFFF
                        args = [uc.reg_read(r) for r in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3)]
                        self.call_log.append((pc, dst, args))

        self.read_counts = {}
        def on_read(uc, _acc, addr, size, _val, _):
            if addr in AUTO_CLEAR_BITS:
                uc.mem_write(addr, b"\x00\x00\x00\x00")
                return
            if addr in AUTO_SET_BITS:
                uc.mem_write(addr, struct.pack("<I", AUTO_SET_BITS[addr]))
                return
            pc = uc.reg_read(UC_ARM_REG_PC)
            key = (pc, addr)
            c = self.read_counts.get(key, 0) + 1
            self.read_counts[key] = c
            if c == 64:
                print(f"[POLL-LOOP?] pc={pc:#010x} addr={addr:#010x} cur={self.r32(addr):#010x}", file=sys.stderr)

        def on_write(uc, _acc, addr, size, val, _):
            if self.capturing:
                self.writes.append(
                    {
                        "pc": uc.reg_read(UC_ARM_REG_PC),
                        "lr": uc.reg_read(UC_ARM_REG_LR),
                        "addr": addr,
                        "size": size,
                        "val": val & ((1 << (8 * size)) - 1),
                    }
                )

        def on_invalid(uc, access, addr, size, val, _):
            raise RuntimeError(
                f"Invalid mem access={access} addr={addr:#x} size={size} val={val:#x} "
                f"pc={uc.reg_read(UC_ARM_REG_PC):#x} lr={uc.reg_read(UC_ARM_REG_LR):#x} "
                f"calls={[hex(x) for x in self.last_calls[-10:]]}"
            )

        self.u.hook_add(UC_HOOK_CODE, on_code)
        self.u.hook_add(UC_HOOK_MEM_READ, on_read, begin=0xF0000000, end=0xFFFFFFFF)
        self.u.hook_add(UC_HOOK_MEM_WRITE, on_write, begin=0xF0000000, end=0xFFFFFFFF)
        self.u.hook_add(UC_HOOK_MEM_INVALID, on_invalid)

    def run(self, entry: int, *args: int, max_insns: int = 200000, capture: bool = True) -> int:
        prev = self.capturing
        self.capturing = capture
        self.u.reg_write(UC_ARM_REG_CPSR, 0x10)
        self.u.reg_write(UC_ARM_REG_SP, STACK_TOP)
        self.u.reg_write(UC_ARM_REG_LR, STOP_ADDR | 1)
        regs = (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3)
        for i, v in enumerate(args):
            if i < 4:
                self.u.reg_write(regs[i], v & 0xFFFFFFFF)
            else:
                self.w32(STACK_TOP + (i - 4) * 4, v)
        try:
            self.u.emu_start(entry | 1, STOP_ADDR, count=max_insns)
        except Exception as exc:
            raise RuntimeError(
                f"{exc} from {entry:#x}; pc={self.u.reg_read(UC_ARM_REG_PC):#x} "
                f"lr={self.u.reg_read(UC_ARM_REG_LR):#x} sp={self.u.reg_read(UC_ARM_REG_SP):#x} "
                f"calls={[hex(x) for x in self.last_calls[-12:]]}"
            ) from exc
        finally:
            self.capturing = prev
        if self.u.reg_read(UC_ARM_REG_PC) != STOP_ADDR:
            raise RuntimeError(
                f"Did not reach STOP from {entry:#x}; stopped at pc={self.u.reg_read(UC_ARM_REG_PC):#x}"
            )
        return self.u.reg_read(UC_ARM_REG_R0)

    def reset_trace(self) -> None:
        self.writes.clear()
        self.fw_logs.clear()
        self.call_log.clear()

    def final_mmio(self) -> dict[int, int]:
        out = {}
        for w in self.writes:
            out[w["addr"]] = w["val"]
        return out


def init_camcore_reg_helper_obj(t: CamTracer, obj: int, mmio_base: int) -> None:
    """For 0x63d0a678 which reads base pointer at [obj] (see av-cam CamCore objects)."""
    # When stubbing 0x63d0a678 to return mmio_base directly:
    t.callbacks[0x63D0A678] = lambda tr, args: tr.ret(mmio_base)
    # 0x63d0a67c writes mmio_base into [obj]
    t.callbacks[0x63D0A67C] = lambda tr, args: (tr.w32(args[0], args[1]), tr.ret(0))[1]


def scenario_iif0_crg(freq_mhz: int, link_freq: int, mode30: int) -> dict:
    """Execute FUN_637787f0 (IIF0/SGC1 CRG + HW init) for a given config."""
    t = CamTracer()
    init_camcore_reg_helper_obj(t, 0, 0xF3120000)
    # Stub subcalls inside 0x637787f0 that register irq/callback objects at [r4+0x50..0xa0]
    for fn in (0x63D10652, 0x63D09E66, 0x637787B8):
        t.stubs[fn] = 0

    obj = t.alloc(0x200)
    arg2 = t.alloc(0x100)  # [r5] = sync param struct (r2)
    cfg = t.alloc(0x100)   # [r6] = clock/link config (r3)
    t.w32(arg2 + 0x04, 1)
    t.w32(arg2 + 0x08, 1)
    t.w32(arg2 + 0x0C, 3)
    t.w32(cfg + 0x30, mode30)
    t.u.mem_write(cfg + 0x34, struct.pack("<HH", freq_mhz, link_freq))

    t.run(0x637787F0, obj, 0xF3120000, arg2, cfg, 0)
    return {
        "name": f"iif0_crg(freq={freq_mhz},link={link_freq},m30={mode30})",
        "writes": [
            {"addr": f"{w['addr']:#010x}", "val": f"{w['val']:#010x}", "pc": f"{w['pc']:#010x}", "blk": mmio_block(w["addr"])}
            for w in t.writes
        ],
        "final": {f"{a:#010x}": f"{v:#010x}" for a, v in sorted(t.final_mmio().items())},
        "fw_logs": t.fw_logs,
    }


def scenario_sgc1_setup(sgc1_mode: int, h_total: int, v_total: int, m0: int = 1, m1: int = 1) -> dict:
    """Execute FUN_63778410 (CamCore SGC1 mode setup) deterministically."""
    t = CamTracer()
    init_camcore_reg_helper_obj(t, 0, 0xF3120000)
    for fn in (0x63D10652, 0x63D09E66, 0x63D0F746, 0x63D10128, 0x63D1011E):
        t.stubs[fn] = 0
    obj = t.alloc(0x200)
    cb1 = t.alloc(0x40)
    cb2 = t.alloc(0x40)
    t.run(
        0x63778410,
        obj,        # r0
        sgc1_mode,  # r1 (r6)
        h_total,    # r2 (r7)
        v_total,    # r3 (r5)
        m0,         # +0x60: sgc1 sync/nlr mode
        m1,         # +0x64
        1,          # +0x68
        0,          # +0x6c (r8)
        0,          # +0x70
        0,          # +0x74
        0,          # +0x78
        0,          # +0x7c
        cb1,        # +0x80 (fp ptr)
        cb2,        # +0x84 (r3 ptr)
    )
    return {
        "name": f"sgc1_setup(mode={sgc1_mode},H={h_total},V={v_total})",
        "writes": [
            {"addr": f"{w['addr']:#010x}", "val": f"{w['val']:#010x}", "pc": f"{w['pc']:#010x}", "blk": mmio_block(w["addr"])}
            for w in t.writes
        ],
        "final": {f"{a:#010x}": f"{v:#010x}" for a, v in sorted(t.final_mmio().items())},
        "fw_logs": t.fw_logs,
    }


def scenario_mif_mode(port: int, b0c: int = 0, b0d: int = 0, b0e: int = 0, h10: int = 0, h12: int = 0) -> dict:
    """Execute FUN_637a86c8 (SetMIFMode) for port 0 (0xf3122000) or 1 (0xf3123000)."""
    t = CamTracer()
    obj = t.alloc(0x40)
    param = t.alloc(0x40)
    t.w32(param + 0x00, port)
    t.u.mem_write(param + 0x0C, struct.pack("<BBBxHH", b0c, b0d, b0e, h10, h12))
    t.run(0x637A86C8, obj, param)
    return {
        "name": f"mif_mode(port={port})",
        "writes": [
            {"addr": f"{w['addr']:#010x}", "val": f"{w['val']:#010x}", "pc": f"{w['pc']:#010x}", "blk": mmio_block(w["addr"])}
            for w in t.writes
        ],
        "final": {f"{a:#010x}": f"{v:#010x}" for a, v in sorted(t.final_mmio().items())},
        "fw_logs": t.fw_logs,
    }


def scenario_crg_clk_ids(ids: tuple[int, ...] = (0x16, 3, 0x15, 1)) -> dict:
    """Execute FUN_63a26438 for CRG clock/reset domain IDs (seen in 0x63771420)."""
    t = CamTracer()
    for cid in ids:
        t.run(0x63A26438, cid)
    return {
        "name": f"crg_clk_ids({','.join(hex(x) for x in ids)})",
        "writes": [
            {"addr": f"{w['addr']:#010x}", "val": f"{w['val']:#010x}", "pc": f"{w['pc']:#010x}", "blk": mmio_block(w["addr"])}
            for w in t.writes
        ],
        "final": {f"{a:#010x}": f"{v:#010x}" for a, v in sorted(t.final_mmio().items())},
        "fw_logs": t.fw_logs,
    }


def print_diff(res_a: dict, res_b: dict) -> None:
    fa = res_a["final"]
    fb = res_b["final"]
    all_addrs = sorted(set(fa) | set(fb))
    print(f"\n=== DIFF {res_a['name']} vs {res_b['name']} ===")
    for a in all_addrs:
        va = fa.get(a, "<unset>")
        vb = fb.get(a, "<unset>")
        if va != vb:
            print(f"  {a} ({mmio_block(int(a, 16))}): {va}  ->  {vb}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--scenario", choices=("iif0-crg", "sgc1", "mif", "crg-ids", "all"), default="all")
    ap.add_argument("--call", help="Generic Thumb function VA in hex (e.g. 0x637787f0)")
    ap.add_argument("--args", nargs="*", default=[], help="Hex/int args for --call")
    ap.add_argument("--trace-calls", action="store_true")
    ap.add_argument("--json", type=Path, help="Optional JSON dump path")
    args = ap.parse_args()

    out = []
    if args.call:
        t = CamTracer(trace_calls=args.trace_calls)
        fn = int(args.call, 0)
        fargs = [int(x, 0) for x in args.args]
        ret = t.run(fn, *fargs)
        print(f"call {fn:#x}({', '.join(hex(x) for x in fargs)}) -> {ret:#x}, writes={len(t.writes)}")
        for w in t.writes:
            print(f"  [{w['pc']:#010x}] {w['addr']:#010x} ({mmio_block(w['addr'])}) = {w['val']:#010x}")
        if t.fw_logs:
            print("FW logs:", t.fw_logs)
        if args.trace_calls:
            for pc, dst, ca in t.call_log[:120]:
                print(f"  BL {pc:#010x} -> {dst:#010x} r0..3={[hex(x) for x in ca]}")
        return

    if args.scenario in ("iif0-crg", "all"):
        a = scenario_iif0_crg(0x48, 0xA2, 1)  # 72 MHz, 162 MHz mux, mode30=1
        b = scenario_iif0_crg(0x48, 0xC0, 1)  # 72 MHz, 192 MHz mux, mode30=1
        c = scenario_iif0_crg(0x36, 0x60, 0)  # 54 MHz, 96 MHz mux, mode30=0
        out.extend([a, b, c])
        for item in (a, b, c):
            print(f"\n=== {item['name']} ===")
            for w in item["writes"]:
                print(f"  {w['addr']} ({w['blk']}) = {w['val']}  @ {w['pc']}")
            if item["fw_logs"]:
                print("  FW:", item["fw_logs"])
        print_diff(c, a)
        print_diff(a, b)

    if args.scenario in ("sgc1", "all"):
        m1 = scenario_sgc1_setup(1, 2860, 1050)
        m2 = scenario_sgc1_setup(2, 2860, 1050)
        m0 = scenario_sgc1_setup(0, 2860, 1050)
        out.extend([m0, m1, m2])
        for item in (m0, m1, m2):
            print(f"\n=== {item['name']} ===")
            for w in item["writes"]:
                print(f"  {w['addr']} ({w['blk']}) = {w['val']}  @ {w['pc']}")
        print_diff(m1, m2)

    if args.scenario in ("mif", "all"):
        mifs = [scenario_mif_mode(0, 1, 1, 1, 0x1234, 0x5678), scenario_mif_mode(1, 1, 1, 1, 0x1234, 0x5678)]
        out.extend(mifs)
        for item in mifs:
            print(f"\n=== {item['name']} ===")
            for a, v in item["final"].items():
                print(f"  {a} = {v}")

    if args.scenario in ("crg-ids", "all"):
        crg = scenario_crg_clk_ids()
        out.append(crg)
        print(f"\n=== {crg['name']} ===")
        for w in crg["writes"]:
            print(f"  {w['addr']} ({w['blk']}) = {w['val']}  @ {w['pc']}")

    if args.json:
        args.json.write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()

"""Run the linked ZVOS AIF3 mode with synthetic MMIO and deterministic DMA."""
from pathlib import Path
import struct
import sys

from elftools.elf.elffile import ELFFile
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE
from unicorn.arm_const import UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_PC

SIZE = 4032 * 574
AIF = 0xf3002380
DMA = 0x25200000
HISTORY = 0x86000000
STOP = 0x810f0000
BLOCKERS = {
    "busy": (0xfc0a1110, 0x10001), "pending": (0xfc0a1110, 1),
    "en2": (0xf3120300, 1), "req2": (0xf3120310, 0x10000),
    "en3": (0xf3120400, 1), "req3": (0xf3120410, 1),
    "armed": (AIF, 0x13), "running": (AIF+4, 0x80000000),
    "stopping": (AIF+4, 0x40000000),
}
WRITER_BLOCKERS = {"cam_en": 0xf3000400, "cam_req": 0xf3000410,
                   "isp_route": 0xf3003300, "dfe_route": 0xfc0a3300}


def pattern(i):
    return struct.pack("<HH", 4*i, 4*i+8) * (SIZE//4)


def check(folder, scenario, fixtures=None):
    def frame(number):
        if fixtures is not None and number >= 19:
            return fixtures[number-19]
        return pattern(number)

    with (folder / "rtos.elf").open("rb") as f:
        sym = {s.name: s["st_value"] for s in ELFFile(f).get_section_by_name(".symtab").iter_symbols()}
    uc = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    uc.mem_map(0x81000000, 0x1000000)
    uc.mem_map(0x85000000, 0x4000000)
    uc.mem_map(0xf0000000, 0x10000000)
    uc.mem_write(0x81000000, (folder / "rtos.bin").read_bytes()[32:])

    def word(a):
        return int.from_bytes(uc.mem_read(a, 4), "little")

    def put(a, v):
        uc.mem_write(a, struct.pack("<I", v & 0xffffffff))

    def call(name, a=0, b=0):
        for r, v in [(UC_ARM_REG_LR, STOP), (UC_ARM_REG_SP, 0x81fffff0),
                     (UC_ARM_REG_R0, a), (UC_ARM_REG_R1, b)]:
            uc.reg_write(r, v)
        uc.emu_start(sym[name], STOP, count=150_000_000)
        assert uc.reg_read(UC_ARM_REG_PC) == STOP, hex(uc.reg_read(UC_ARM_REG_PC))

    frames = ticks = phase = drive = irq = 0
    bursts = seq_done = 0
    pulse = []
    gates = {0xf3120010: 3, 0xf3000010: 15}
    probe = []
    i40_writes = []
    requests = []
    writes = set()

    def write(cpu, access, a, size, v, ctx):
        nonlocal phase, irq, bursts, seq_done
        assert not 0xfc0a9200 <= a < 0xfc0a9300
        writes.add(a)
        if a == 0xf3120040:
            i40_writes.append(v)
            if len(i40_writes) == 1:
                assert not requests and word(AIF) == 0x13
            else:
                assert not word(AIF) & 1 and not word(0xf3120300)
        if (a & ~4) in gates:
            if word(0xf3120210) & 1:
                assert not word(AIF) & 1 and not word(0xf3120300) and not word(0xf3120400)
                probe.append((a, v))
                if scenario == "stuck":
                    return
            if a & 4:
                gates[a-4] &= ~v
            else:
                gates[a] |= v
        if a == 0xf3120210 and v & 1 and scenario in ("pair", "stuck"):
            gates.update({0xf3120010: 2, 0xf3000010: 12})
        if a == 0xf3120210 and v & 1:
            assert word(0xf3120200) & 1 and word(0xf312020c) == 1
            assert word(0xf3120038) == 0x101 and word(0xf3000038) == 0x10101
        if a == 0xfc088f04:
            seq_done &= ~v
        if a == 0xfc088e08:
            # The software trigger ends in 1,0,1. Count only the final edge.
            pulse.append(v)
            if len(pulse) == 3:
                assert pulse == [1, 0, 1] and word(0xfc088300) & 1 and not seq_done
                pulse.clear()
                bursts += 1
                fail_at = {"wake_fail": 1, "wake_last": 4, "mode_fail": 5,
                           "commit_fail": 7}.get(scenario)
                seq_done = int(bursts != fail_at)
        if a == 0xf3002000:
            irq &= ~v
        if a == 0xfc0a1210 and v == 1:
            assert not any(gates.values())
            assert all(word(req) & 1 for req in (0xf3000410, 0xf3120410, 0xf3120310))
            assert word(AIF) == 0x13 and word(AIF+0x50) == 3
            assert word(AIF+0x24) == 4032 and word(AIF+0x2c) == 573
            assert word(0xfc0a7018) == 508*602
            assert word(0xf3000478) == 1 and word(0xf3003300) == 0
            requests.append(ticks)
            phase = 1

    def read(cpu, access, a, size, v, ctx):
        nonlocal frames, ticks, phase, drive, irq
        assert not 0xfc0a9200 <= a < 0xfc0a9300
        if (a & ~4) in gates:
            put(a, gates[a & ~4])
        elif a == WRITER_BLOCKERS.get(scenario):
            put(a, 1)
        elif scenario in BLOCKERS and a == BLOCKERS[scenario][0]:
            put(a, BLOCKERS[scenario][1])
        elif scenario == "drain" and a == 0xf3120310 and not writes:
            put(a, int(ticks < 10000))
        elif a == 0xf240310c:
            ticks += 1000
            put(a, ticks)
        elif a == 0xfc0300f8:
            put(a, 0xff00 if word(a+4) & (1 << 28) else 0xfe00)
        elif a == 0xfc088f00:
            put(a, 0)
        elif a == 0xfc088f04:
            put(a, seq_done & word(a+4))
        elif a == 0xfc0a1110:
            put(a, 0x10001 if word(a) & 1 else 0)
        elif a == 0xfc0a1128:
            drive += 3 if scenario == "gap" and frames == 6 else 2
            put(a, drive+240)
        elif a == 0xfc0a1228:
            put(a, frames+250)
        elif scenario == "timeout" and a == 0xfc0a7044:
            put(a, 0x49caa if phase and ticks-requests[0] < 8000 else 0)
        elif a == 0xf3002000:
            put(a, irq)
        elif a == AIF+4:
            put(a, 0)
            if phase == 1 and scenario != "timeout":
                put(a, 0x80000001)
                phase = 2
            elif phase == 2:
                slot = frames % 4
                dest = word(AIF + (0x50+4*slot if slot else 0x20))
                assert dest == DMA + slot*SIZE
                frames += 1
                data = frame(frames) if frames > 1 else bytes(SIZE)
                if frames == 6 and scenario == "short":
                    data = data[:-4]
                if frames == 6 and scenario == "blank":
                    data = bytes(SIZE)
                if scenario == "all_blank" or (scenario == "late" and frames == 5):
                    data = bytes(SIZE)
                if frames == 6 and scenario == "duplicate":
                    data = frame(5)
                if frames == 6 and scenario == "guard":
                    put(0x60000000 + DMA + 4*SIZE, 0)
                uc.mem_write(dest+0x60000000, data)
                put(AIF+16, dest+SIZE-128)
                for addr in (0xfc0a1210, 0xfc0a1310, 0xfc0ad610, 0xf3000410, 0xf3120410, 0xf3120310):
                    put(addr, 0)
                if frames == 21 or (frames == 6 and scenario == "guard"):
                    put(0xf2407014, 0)
                irq = {"no_irq": 0, "irq_error": 0x2000}.get(scenario, 0x1000)
                phase = 0

    for a, val in [(0xf01050a0, 1 << 24), (0xf01050a4, 1), (0xf0105148, 0x20200010),
                   (0xfc0f0080, 15), (0xf2407014, 1023), (0xf2407020, 1023)]:
        put(a, val)
    uc.hook_add(UC_HOOK_MEM_READ, read, begin=0xf0000000, end=0xffffffff)
    put(0xf3120200, int(scenario == "drain"))
    i40 = 0x02000007 if scenario in ("timeout", "normal") else 0x02000017
    put(0xf3120040, i40)
    uc.hook_add(UC_HOOK_MEM_WRITE, write, begin=0xf0000000, end=0xffffffff)
    call("raw_enter")
    session = sym["raw"]
    assert word(session) == DMA+0x60000000 and word(session+4) == HISTORY
    call("raw_tick", 16, 0x85000000)
    count = word(session+8)
    assert word(0xf3120040) == i40
    assert i40_writes == ([0x02000006, i40] if i40 == 0x02000007 else [])
    assert word(0xf3120200) == int(scenario == "drain")
    if scenario == "drain":
        assert 0xf3120200 not in writes
    error = word(session+44)
    msg = bytes(uc.mem_read(error, 40)).split(b"\0")[0] if error else None
    print(scenario, frames, count, msg)
    assert msg == {**dict.fromkeys(BLOCKERS, b"PIPELINE BUSY"),
                   **dict.fromkeys(WRITER_BLOCKERS, b"ISP0 BUSY"),
                   "drain": None, "timeout": b"FRAME TIMEOUT", "no_irq": None,
                   "irq_error": b"AIF3 IRQ ERROR",
                   "pair": None, "stuck": b"SYNC GATE CHECK",
                   "late": None, "all_blank": b"BLANK FIELD",
                   "gap": b"FRAME GAP", "normal": None, "short": b"SHORT DMA",
                   "blank": b"BLANK FIELD", "duplicate": b"REPEATED GRID",
                   "guard": b"DMA GUARD", "wake_fail": b"SENSOR WAKE",
                   "wake_last": b"SENSOR WAKE", "mode_fail": b"SENSOR MODE",
                   "commit_fail": b"SENSOR COMMIT"}[scenario]
    if scenario in BLOCKERS:
        addr, val = BLOCKERS[scenario]
        offsets = [0xfc0a1110, 0xf3120300, 0xf3120310, 0xf3120400, 0xf3120410, AIF, AIF+4]
        assert word(session+120+4*offsets.index(addr)) == val
        assert word(session+164) == 1 and ticks >= 100000 and not writes
    elif scenario in WRITER_BLOCKERS:
        assert word(session+148+4*list(WRITER_BLOCKERS).index(scenario)) == 1
        assert word(session+164) == 2 and AIF not in writes and not requests
        assert not word(0xfc0a1110) & 1
    else:
        # SGC0 bit 16 is read-only running status. Refresh it after the
        # final read-modify-write clears the request at bit 0.
        read(uc, None, 0xfc0a1110, 4, 0, None)
        assert not word(AIF) & 1 and not word(0xf3000400) and not word(0xfc0a1110)
        if msg and msg.startswith(b"SENSOR"):
            assert word(session + 56) == bursts-1 and word(session + 60) >= 2
            assert word(session + 64) & 1
            assert not requests
    if scenario == "timeout":
        assert word(session+320) == 0x02000006 and word(session+904) > 6
        assert word(session+1060) == 0x11
        call("raw_tick", 8, 0x85000000)
        assert word(session+908) == 1
        assert word(session+232) == 0 and word(session+236) == 1
        assert word(session+240) == 0x101 and word(session+260) == 8
        assert word(session+264) == 0x49caa and word(session+204) == 0
        assert word(session+288) & 4 and word(session+292) == 0xf3120050
        assert word(session+168) == 1 and word(session+172) == 0
        assert word(session+176) == word(session+180) == 0x3f
        assert word(session+192) == 0x13 and word(session+216) == word(session+220) == 0xffffffff
    if scenario == "irq_error":
        assert word(session+184) == 0x2000 and count == 0
    if scenario == "late":
        assert frames == 22 and count == 17 and requests[5]-requests[4] >= 62000
    if scenario == "all_blank":
        assert frames == 9 and not count
    if scenario == "stuck":
        assert not requests and AIF not in writes and len(probe) == 2
    if scenario == "pair":
        assert probe == [(0xf3120014, 2), (0xf3000014, 12)]
        assert [word(session+i) for i in range(300,316,4)] == [0x20002,0xc000c,0,0]
    if scenario in ("normal", "drain", "no_irq", "pair"):
        assert count == 18 and frames == 22 and bursts == 7
        assert requests[1]-requests[0] >= 62000
        for i in range(count-16, count):
            assert uc.mem_read(HISTORY + (i % 16)*SIZE, SIZE) == frame(i+5)
    call("raw_exit")
    assert not word(session) and not word(session+4)


if __name__ == "__main__":
    saved = None
    if len(sys.argv) > 2:
        saved = [(Path(sys.argv[2]) / f"frame{i}.raw").read_bytes() for i in range(4)]
        assert all(len(a) == SIZE for a in saved)
    for case in (*BLOCKERS, *WRITER_BLOCKERS, "drain", "wake_fail", "wake_last", "mode_fail", "commit_fail",
                 "timeout", "irq_error", "no_irq", "gap", "short", "blank", "duplicate", "guard",
                 "pair", "stuck", "late", "all_blank", "normal"):
        check(Path(sys.argv[1]), case, saved)

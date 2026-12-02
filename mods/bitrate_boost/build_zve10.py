"""Windows-native builder for ZV-E10 Bitrate Boost (SMOD v2 + SMNU submenu)."""
from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
DEFAULT_OUT = REPO / ".local/out/zve10-mods/bitrate_boost"

GCC = Path(r"C:\msys64\ucrt64\bin\arm-none-eabi-gcc.exe")
LD = Path(r"C:\msys64\ucrt64\bin\arm-none-eabi-ld.exe")
READELF = Path(r"C:\msys64\ucrt64\bin\arm-none-eabi-readelf.exe")
OBJDUMP = Path(r"C:\msys64\ucrt64\bin\arm-none-eabi-objdump.exe")

COMMON_THUMB = [
    "-mthumb", "-mcpu=cortex-a5", "-mno-unaligned-access", "-mfloat-abi=softfp", "-mfpu=vfpv3-d16",
    "-Os", "-ffreestanding", "-fno-builtin", "-nostdlib", "-nostartfiles",
    "-fno-stack-protector", "-fomit-frame-pointer", "-fno-tree-vectorize",
    "-fno-unwind-tables", "-fno-asynchronous-unwind-tables",
    "-Wall", "-Wextra", "-Werror", "-fpie", "-fvisibility=hidden",
    "-DTARGET_ZVE10=1",
]

BAD_RELOC_RE = re.compile(r"R_ARM_(ABS32|GOT|TARGET1|PLT32|JUMP_SLOT|GLOB_DAT)")
BAD_HELPER_RE = re.compile(r"<(memcpy|memset|__aeabi_[a-z]*)>")
NEON_RE = re.compile(
    r"\t(vld[1-4]|vst[1-4]|vdup|vmov\.i|vorr|veor|vadd\.i)|[ \t,{]q[0-9]+|[ \t,{]d(1[6-9]|2[0-9]|3[01])\b"
)


def run(cmd: list[str], **kw) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, check=True, text=True, **kw)


def check_no_abs_relocs(obj_path: Path) -> None:
    out = subprocess.check_output([str(READELF), "-rW", str(obj_path)], text=True)
    for line in out.splitlines():
        if BAD_RELOC_RE.search(line):
            raise SystemExit(f"{obj_path} has non-PIC relocation: {line}")


def check_disasm(elf_path: Path) -> None:
    dis = subprocess.check_output([str(OBJDUMP), "-d", str(elf_path)], text=True)
    for line in dis.splitlines():
        if BAD_HELPER_RE.search(line):
            raise SystemExit(f"Unexpected runtime helper in {elf_path}: {line}")
    dis_no_addr = subprocess.check_output(
        [str(OBJDUMP), "-d", "--no-addresses", "--no-show-raw-insn", str(elf_path)],
        text=True,
    )
    for line in dis_no_addr.splitlines():
        if NEON_RE.search(line):
            raise SystemExit(f"NEON instruction in {elf_path}: {line}")


def build_zve10(out_dir: Path = DEFAULT_OUT, extra_defs: list[str] | None = None) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    obj = out_dir / "bitrate_boost.o"
    elf = out_dir / "bitrate_boost.elf"
    extra = list(extra_defs or [])

    run([str(GCC), *COMMON_THUMB, *extra, "-c", str(HERE / "bitrate_boost.c"), "-o", str(obj)])
    check_no_abs_relocs(obj)

    run([str(LD), "--build-id=none", "-T", str(REPO / "mods/mlv2/mod_v2.ld"),
         str(obj), "-o", str(elf)])
    check_disasm(elf)

    dis = subprocess.check_output([str(OBJDUMP), "-d", str(elf)], text=True)
    (out_dir / "bitrate_boost.dis").write_text(dis, encoding="utf-8")

    env = os.environ.copy()
    env["PYTHONPATH"] = str(REPO)
    pack_out = subprocess.check_output(
        [
            sys.executable, "-B", "-m", "mods.tools.pack_mod_v2",
            "--elf", str(elf),
            "--name", "Bitrate Boost",
            "--on", "bb_on",
            "--off", "bb_off",
            "--bss", "64",
            "--submenu-bss-off", "4",
            "--submenu-cfg", "bb_cfg",
            "--submenu-item", "HD 24-60p:0:100 Mbps|Stock 50 Mbps",
            "--submenu-item", "4K 24-30p:0:Stock 100 Mbps|150 Mbps|200 Mbps|240 Mbps",
            "--submenu-item", "HD Slices:0:Stock (4)|8 (as 120p)",
            "--submenu-item", "GOP:0:Stock|Short|Short no-B",
            "--out", str(out_dir / "BitrateBoost.mod"),
        ],
        env=env,
        text=True,
    )
    (out_dir / "pack_bitrate_boost.json").write_text(pack_out, encoding="utf-8")
    print(f"BUILD_BITRATEBOOST_ZVE10_OK: {out_dir}")
    return out_dir / "BitrateBoost.mod"


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args, unknown = p.parse_known_args()
    build_zve10(args.out, unknown)

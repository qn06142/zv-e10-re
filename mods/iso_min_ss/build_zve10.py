"""Windows-native builder for ZV-E10 ISO AUTO Min. SS (SMOD v2 + SMNU)."""
from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
DEFAULT_OUT = REPO / ".local/out/zve10-mods/iso_min_ss"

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
]

BAD_RELOC_RE = re.compile(r"R_ARM_(ABS32|GOT|TARGET1|PLT32|JUMP_SLOT|GLOB_DAT)")
BAD_HELPER_RE = re.compile(r"<(memcpy|memset|__aeabi_[a-z]*)>")
NEON_RE = re.compile(
    r"\t(vld[1-4]|vst[1-4]|vdup|vmov\.i|vorr|veor|vadd\.i)|[ \t,{]q[0-9]+|[ \t,{]d(1[6-9]|2[0-9]|3[01])\b"
)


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


def build_zve10(out_dir: Path = DEFAULT_OUT) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    obj = out_dir / "iso_min_ss.o"
    elf = out_dir / "iso_min_ss.elf"
    mod = out_dir / "IsoMinSS.mod"

    subprocess.run([str(GCC), *COMMON_THUMB, "-c", str(HERE / "iso_min_ss.c"), "-o", str(obj)], check=True)
    check_no_abs_relocs(obj)
    subprocess.run([str(LD), "--build-id=none", "-T", str(REPO / "mods/mlv2/mod_v2.ld"), str(obj), "-o", str(elf)], check=True)
    check_disasm(elf)

    env = dict(os.environ)
    env["PYTHONPATH"] = str(REPO)
    subprocess.run(
        [
            sys.executable,
            "-B", "-m", "mods.tools.pack_mod_v2",
            "--elf", str(elf),
            "--out", str(mod),
            "--name", "ISO Min SS",
            "--on", "min_ss_on",
            "--off", "min_ss_off",
            "--bss", "28",
            "--submenu-bss-off", "24",
            "--submenu-cfg", "min_ss_cfg",
            "--submenu-item", "Min Shutter:2:1/60s|1/125s|1/250s|1/500s|1/1000s|1/2000s",
        ],
        check=True,
        env=env,
    )
    return mod


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = ap.parse_args()
    out_mod = build_zve10(args.out)
    print(f"Built {out_mod} ({out_mod.stat().st_size} bytes)")

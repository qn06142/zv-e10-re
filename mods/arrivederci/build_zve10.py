"""Windows-native builder for ZV-E10 Arrivederci (SMOD v2)."""
from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
DEFAULT_OUT = REPO / ".local/out/zve10-mods/arrivederci"

GCC = Path(r"C:\msys64\ucrt64\bin\arm-none-eabi-gcc.exe")
LD = Path(r"C:\msys64\ucrt64\bin\arm-none-eabi-ld.exe")
READELF = Path(r"C:\msys64\ucrt64\bin\arm-none-eabi-readelf.exe")
OBJDUMP = Path(r"C:\msys64\ucrt64\bin\arm-none-eabi-objdump.exe")

COMMON_THUMB = [
    "-mthumb", "-mcpu=cortex-a5", "-mfloat-abi=softfp", "-mfpu=vfpv3-d16",
    "-Os", "-ffreestanding", "-fno-builtin", "-nostdlib", "-nostartfiles",
    "-fno-stack-protector", "-fomit-frame-pointer",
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


def build_zve10(out_dir: Path = DEFAULT_OUT) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    hdr = out_dir / "arrivederci_data.h"
    obj = out_dir / "arrivederci.o"
    elf = out_dir / "arrivederci.elf"

    run([sys.executable, "-B", str(HERE / "make_data.py"), str(hdr), "--from-v5-mod", "--zve10"])
    run([str(GCC), *COMMON_THUMB, f"-I{out_dir}", "-c", str(HERE / "arrivederci.c"), "-o", str(obj)])
    check_no_abs_relocs(obj)

    run([str(LD), "--build-id=none", "-T", str(REPO / "mods/mlv2/mod_v2.ld"), str(obj), "-o", str(elf)])
    check_disasm(elf)

    dis = subprocess.check_output([str(OBJDUMP), "-d", str(elf)], text=True)
    (out_dir / "arrivederci.dis").write_text(dis, encoding="utf-8")

    env = os.environ.copy()
    env["PYTHONPATH"] = str(REPO)
    pack_out = subprocess.check_output(
        [
            sys.executable, "-B", "-m", "mods.tools.pack_mod_v2",
            "--elf", str(elf),
            "--name", "Arrivederci",
            "--on", "arri_life",
            "--off", "arri_life",
            "--out", str(out_dir / "Arrivederci.mod"),
        ],
        env=env,
        text=True,
    )
    (out_dir / "pack.json").write_text(pack_out, encoding="utf-8")
    print(f"BUILD_ARRIVEDERCI_ZVE10_OK: {out_dir}")
    return out_dir / "Arrivederci.mod"


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = p.parse_args()
    build_zve10(args.out)

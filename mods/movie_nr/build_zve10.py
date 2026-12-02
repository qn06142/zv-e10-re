"""Windows-native builder for ZV-E10 Movie NR (SMOD v2 + SMNU submenu)."""
from __future__ import annotations

import argparse
import hashlib
import os
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
DEFAULT_OUT = REPO / ".local/out/zve10-mods/movie_nr"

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
    obj = out_dir / "movie_nr.o"
    elf = out_dir / "movie_nr.elf"
    extra = list(extra_defs or [])

    run([str(GCC), *COMMON_THUMB, *extra, "-c", str(HERE / "movie_nr.c"), "-o", str(obj)])
    check_no_abs_relocs(obj)

    run([str(LD), "--build-id=none", "-T", str(REPO / "mods/mlv2/mod_v2.ld"),
         str(obj), "-o", str(elf)])
    check_disasm(elf)

    dis = subprocess.check_output([str(OBJDUMP), "-d", str(elf)], text=True)
    (out_dir / "movie_nr.dis").write_text(dis, encoding="utf-8")

    env = os.environ.copy()
    env["PYTHONPATH"] = str(REPO)
    mod_path = out_dir / "MovieNR.mod"
    pack_out = subprocess.check_output(
        [
            sys.executable, "-B", "-m", "mods.tools.pack_mod_v2",
            "--elf", str(elf),
            "--name", "Movie NR",
            "--on", "nr_on",
            "--off", "nr_off",
            "--bss", "144",
            "--submenu-bss-off", "140",
            "--submenu-cfg", "nr_cfg",
            "--submenu-item", "Movie NR:0:Off|Stock",
            "--submenu-item", "2nd NR block:0:Stock|Off",
            "--out", str(mod_path),
        ],
        env=env,
        text=True,
    )
    (out_dir / "pack_movie_nr.json").write_text(pack_out, encoding="utf-8")
    sha = hashlib.sha256(mod_path.read_bytes()).hexdigest()
    print(f"BUILD_MOVIENR_ZVE10_OK: {mod_path} sha256={sha}")
    return mod_path


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--out", type=Path, default=DEFAULT_OUT)
    p.add_argument("--extra-cflag", action="append", default=[])
    args, unknown = p.parse_known_args()
    build_zve10(args.out, [*args.extra_cflag, *unknown])

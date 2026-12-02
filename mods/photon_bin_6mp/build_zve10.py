"""Windows-native builder for ZV-E10 PhotonBin 6MP (SMOD v2 + RLC1 + SMNU)."""
from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
DEFAULT_OUT = REPO / ".local/out/zve10-mods/photon_bin_6mp"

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
    c_obj = out_dir / "photon_bin_6mp.o"
    s_obj = out_dir / "photon_bin_6mp_tramp.o"
    elf = out_dir / "photon_bin_6mp.elf"

    run([str(GCC), *COMMON_THUMB, "-c", str(HERE / "photon_bin_6mp.c"), "-o", str(c_obj)])
    run([str(GCC), *COMMON_THUMB, "-c", str(HERE / "photon_bin_6mp_trampoline.S"), "-o", str(s_obj)])
    check_no_abs_relocs(c_obj)
    check_no_abs_relocs(s_obj)

    run([str(LD), "--build-id=none", "-T", str(REPO / "mods/mlv2/mod_v2.ld"),
         str(c_obj), str(s_obj), "-o", str(elf)])
    check_disasm(elf)

    dis = subprocess.check_output([str(OBJDUMP), "-d", str(elf)], text=True)
    (out_dir / "photon_bin_6mp.dis").write_text(dis, encoding="utf-8")

    env = os.environ.copy()
    env["PYTHONPATH"] = str(REPO)
    pack_out = subprocess.check_output(
        [
            sys.executable, "-B", "-m", "mods.tools.pack_mod_v2",
            "--elf", str(elf),
            "--name", "PhotonBin 6MP",
            "--on", "pb_on",
            "--off", "pb_off",
            "--bss", "126976",
            "--submenu-bss-off", "4",
            "--submenu-cfg", "pb_cfg",
            "--hook", "0x07318a48:2de9f04f85b002af04460e46:pb_hook_make_raw_info_area",
            "--reloc-layout", str(REPO / "mods/mlv2/reference_layout_zve10.txt"),
            "--submenu-item", "Binning Mode:0:4x4->2x2 Bayer|2x2 Mono Quad|Sensor Only",
            "--submenu-item", "Photon Gain:0:+2 EV Sum (4x)|+1 EV Mid (2x)|+0 EV Avg (1x)",
            "--submenu-item", "Spatial Kernel:0:[1,2,1] Phase|2x2 Box Sum",
            "--submenu-item", "ARW Output:0:16-bit Uncomp|14-bit Uncomp|14-bit cRAW",
            "--submenu-item", "FD Conv Gain:0:Force HCG|Stock Auto|Force LCG",
            "--submenu-item", "14b 1H2H Read:0:Bulb + Silent|Stock Gate",
            "--out", str(out_dir / "PhotonBin6MP.mod"),
        ],
        env=env,
        text=True,
    )
    (out_dir / "pack.json").write_text(pack_out, encoding="utf-8")
    print(f"BUILD_PHOTONBIN_ZVE10_OK: {out_dir}")
    return out_dir / "PhotonBin6MP.mod"


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = p.parse_args()
    build_zve10(args.out)

"""Windows-native builder for ZV-E10 Mod Loader v2 (PR #1110 zv_e10 target)."""
from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
DEFAULT_OUT = REPO / ".local/out/zve10-mlv2"

GCC = Path(r"C:\msys64\ucrt64\bin\arm-none-eabi-gcc.exe")
LD = Path(r"C:\msys64\ucrt64\bin\arm-none-eabi-ld.exe")
READELF = Path(r"C:\msys64\ucrt64\bin\arm-none-eabi-readelf.exe")
OBJDUMP = Path(r"C:\msys64\ucrt64\bin\arm-none-eabi-objdump.exe")

COMMON_THUMB = [
    "-mthumb", "-mcpu=cortex-a5", "-mfloat-abi=softfp", "-mfpu=vfpv3-d16",
    "-Os", "-ffreestanding", "-fno-builtin", "-nostdlib", "-nostartfiles",
    "-fno-stack-protector", "-fomit-frame-pointer",
    "-Wall", "-Wextra", "-Werror", "-Wno-unused-parameter",
    "-DMLV2_TARGET_ZVE10=1",
]

BAD_RELOC_RE = re.compile(r"R_ARM_(ABS32|GOT|TARGET1|PLT32|JUMP_SLOT|GLOB_DAT)")
BAD_HELPER_RE = re.compile(r"<(memcpy|memset|__aeabi_[a-z]*div[a-z]*)>")
NEON_RE = re.compile(
    r"\t(vld[1-4]|vst[1-4]|vdup|vmov\.i|vorr|veor|vadd\.i)|[ \t,{]q[0-9]+|[ \t,{]d(1[6-9]|2[0-9]|3[01])\b"
)


def run(cmd: list[str], **kw) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, check=True, text=True, **kw)


def libgcc_thumb() -> str:
    return subprocess.check_output([str(GCC), "-mthumb", "-mcpu=cortex-a5", "-mfloat-abi=softfp", "-mfpu=vfpv3-d16", "-print-libgcc-file-name"], text=True).strip()


def check_no_abs_relocs(obj_path: Path) -> None:
    out = subprocess.check_output([str(READELF), "-rW", str(obj_path)], text=True)
    for line in out.splitlines():
        if BAD_RELOC_RE.search(line):
            raise SystemExit(f"{obj_path} has non-PIC relocation: {line}")


def check_disasm(elf_path: Path, *, check_helpers: bool = True) -> None:
    if check_helpers:
        dis = subprocess.check_output([str(OBJDUMP), "-d", str(elf_path)], text=True)
        for line in dis.splitlines():
            if BAD_HELPER_RE.search(line):
                raise SystemExit(f"Unexpected runtime helper in {elf_path}: {line}")
    dis_no_addr = subprocess.check_output([str(OBJDUMP), "-d", "--no-addresses", "--no-show-raw-insn", str(elf_path)], text=True)
    for line in dis_no_addr.splitlines():
        if NEON_RE.search(line):
            raise SystemExit(f"NEON instruction in {elf_path}: {line}")


def build_core(out_dir: Path) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    objects = []
    for name in ("core", "registered_frame"):
        obj = out_dir / (name + ".o")
        run([str(GCC), *COMMON_THUMB, "-fpie", "-fvisibility=hidden", "-c",
             str(HERE / (name + ".c")), "-o", str(obj)])
        check_no_abs_relocs(obj)
        objects.append(str(obj))
    elf = out_dir / "core.elf"
    run([str(LD), "--build-id=none", "-T", str(HERE / "core.ld"), *objects,
         "-o", str(elf), libgcc_thumb()])
    check_disasm(elf)
    return elf


def build_zve10(out_dir: Path = DEFAULT_OUT) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    shim_ld = HERE / "shim.ld"
    shim_reloc_ld = out_dir / "shim-reloc.ld"
    shim_reloc_ld.write_text(
        shim_ld.read_text().replace("0x05662800", "0x05663800").replace("0x05663000", "0x05664000"),
        encoding="utf-8",
    )

    # 1. Shim (reference link + moved link for relocation diff)
    run([str(GCC), *COMMON_THUMB, "-fno-pic", "-Wl,--build-id=none", "-T", str(shim_ld),
         str(HERE / "shim.c"), str(HERE / "mlv2_trampoline.S"), "-o", str(out_dir / "shim.elf")])
    run([str(GCC), *COMMON_THUMB, "-fno-pic", "-Wl,--build-id=none", "-T", str(shim_reloc_ld),
         "-DMLV2_SHIM_ADDR=0x05663800u", "-DMLV2_VIEW_BASE=0x155f6000u",
         str(HERE / "shim.c"), str(HERE / "mlv2_trampoline.S"), "-o", str(out_dir / "shim-reloc.elf")])

    # 2. Core (PIE, zero absolute/GOT relocs)
    build_core(out_dir)
    check_disasm(out_dir / "shim.elf")

    # 3. Package shim.bin, core.bin, mlv2.req, build.json
    env = os.environ.copy()
    env["PYTHONPATH"] = str(REPO)
    run([sys.executable, "-B", str(HERE / "package.py"), str(out_dir), "--target", "zv_e10"], env=env)

    # 4. Freestanding static ARM Linux EABI guard (mlv2_guard_arm)
    run([str(GCC), "-marm", "-mcpu=cortex-a5", "-mfloat-abi=softfp", "-mfpu=vfpv3-d16",
         "-Os", "-ffreestanding", "-fno-builtin", "-nostdlib", "-nostartfiles",
         "-fno-stack-protector", "-Wall", "-Wextra", "-Werror", "-Wno-unused-parameter",
         "-DMLV2_TARGET_ZVE10=1", "-DMLV2_ZVE10_FREESTANDING=1",
         "-Wl,-e,_start,-Ttext=0x00010000,--build-id=none",
         str(HERE / "mlv2_guard.c"), "-lgcc", "-o", str(out_dir / "mlv2_guard_arm")])
    check_disasm(out_dir / "mlv2_guard_arm", check_helpers=False)

    # 5. Test SMOD v2 mods (required by test_mlv2_zve10_unicorn.py)
    run([str(GCC), *COMMON_THUMB, "-fpie", "-fvisibility=hidden", "-c", str(HERE / "test_mod.c"), "-o", str(out_dir / "test_mod.o")])
    check_no_abs_relocs(out_dir / "test_mod.o")
    run([str(LD), "--build-id=none", "-T", str(HERE / "mod_v2.ld"), str(out_dir / "test_mod.o"), "-o", str(out_dir / "test_mod.elf")])
    check_disasm(out_dir / "test_mod.elf", check_helpers=False)

    def pack_v2(*args: str) -> None:
        run([sys.executable, "-B", "-m", "mods.tools.pack_mod_v2", *args], env=env, stdout=subprocess.DEVNULL)

    pack_v2("--elf", str(out_dir / "test_mod.elf"), "--name", "Test Mod",
            "--on", "t_life", "--off", "t_life",
            "--hook", "0x33000100:2de9f04788b04ff014080122:t_hook",
            "--out", str(out_dir / "TestMod.mod"))
    pack_v2("--elf", str(out_dir / "test_mod.elf"), "--name", "USB Streaming Test",
            "--on", "t_life", "--off", "t_life", "--action",
            "--out", str(out_dir / "ActionTest.mod"))
    pack_v2("--elf", str(out_dir / "test_mod.elf"), "--name", "Submenu Test",
            "--on", "t_life", "--off", "t_life",
            "--bss", "16", "--submenu-bss-off", "4", "--submenu-cfg", "t_cfg",
            "--hook", "0x33000100:2de9f04788b04ff014080122:t_hook",
            "--submenu-item", "Binning Mode:0:2x2 Bayer|2x2 Mono|Sensor Only",
            "--submenu-item", "Photon Gain:0:+2 EV (4x)|+1 EV (2x)|+0 EV (1x)",
            "--submenu-item", "Spatial Kernel:1:Binomial|Box Sum",
            "--submenu-item", "ARW Output:0:16-bit Uncomp|14-bit cRAW",
            "--submenu-item", "FD Conv Gain:0:Force HCG|Stock Auto|Force LCG",
            "--out", str(out_dir / "SubmenuTest.mod"))

    # 6. HelloZVE10 / HelloAction / HelloOptions diagnostic mods
    run([str(GCC), *COMMON_THUMB, "-fpie", "-fvisibility=hidden", "-c", str(HERE / "hello_mod.c"), "-o", str(out_dir / "hello_mod.o")])
    check_no_abs_relocs(out_dir / "hello_mod.o")
    run([str(LD), "--build-id=none", "-T", str(HERE / "mod_v2.ld"), str(out_dir / "hello_mod.o"), "-o", str(out_dir / "hello_mod.elf")])
    check_disasm(out_dir / "hello_mod.elf", check_helpers=False)
    pack_v2("--elf", str(out_dir / "hello_mod.elf"), "--name", "Hello ZVE10",
            "--on", "hello_life", "--off", "hello_life", "--out", str(out_dir / "HelloZVE10.mod"))
    pack_v2("--elf", str(out_dir / "hello_mod.elf"), "--name", "Hello Action", "--action",
            "--on", "hello_action", "--off", "hello_action", "--out", str(out_dir / "HelloAction.mod"))
    pack_v2("--elf", str(out_dir / "hello_mod.elf"), "--name", "Hello Options",
            "--on", "hello_opts", "--off", "hello_opts", "--bss", "8",
            "--submenu-bss-off", "0", "--submenu-cfg", "hello_opts_cfg",
            "--submenu-item", "Greeting:0:Hi|Hello|Hey", "--submenu-item", "Repeat:1:1x|2x|3x",
            "--out", str(out_dir / "HelloOptions.mod"))

    print("BUILD_ZVE10_OK:", out_dir)
    return out_dir


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = ap.parse_args()
    build_zve10(args.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

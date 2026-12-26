"""Build the ZV-E10 RAW export SMOD v2 plugin."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import argparse

root = Path(__file__).resolve().parents[2]
sys.path.insert(0,str(root))
from mods.mlv2.build_zve10 import GCC, LD, COMMON_THUMB, check_no_abs_relocs, check_disasm
from mods.tools.pack_mod_v2 import read_layout

PHASE_HOOKS = (
    (0xa1dd44, "2de9f041c4b004460d4606af", "pc_dispatch_enter", "DISPATCH_RESUME"),
    (0xa1cc90, "2de9f04fadf5285d8fb01546", "pc_prewrite_enter", "PREWRITE_RESUME"),
    (0xa1aac8, "f0b59db005460e46084602af", "pc_transfer_cmp", "TRANSFER_CMP_RESUME"),
    (0xa1db14, "304607f5da7707f52057bd46", "pc_prewrite_leave", "PREWRITE_LEAVE_RESUME"),
)

def build_writer(out=None):
    """Link the local still writer without any PC Remote entry or camera patch."""
    out = Path(out) if out else root / ".local/out/zve10-mods/raw_arw_usb3/local"
    out.mkdir(parents=True, exist_ok=True)
    objects = []
    for name in ("still_sink", "transport"):
        obj = out / (name + ".o")
        subprocess.run([GCC, *COMMON_THUMB, "-DARW_SINK_ONLY", "-fpie",
                        "-fvisibility=hidden", "-c", Path(__file__).with_name(name+".c"),
                        "-o", obj], check=True)
        check_no_abs_relocs(obj)
        objects.append(obj)
    elf = out / "StillWriter.elf"
    subprocess.run([LD, "--build-id=none", "-T", root/"mods/mlv2/mod_v2.ld",
                    *objects, "-o", elf], check=True)
    check_disasm(elf)
    return elf

def build(*, pc_remote_only=False, timing=False, recorder_timing=False):
    if recorder_timing:
        pc_remote_only = timing = True
    lib = (root / ".local/dumps/camera_2025/usr/usr/lib/libObj.so").read_bytes()
    if hashlib.sha256(lib).hexdigest() != "bc0deb2f0e94218752e42ce6f5a3576d7456971eb63fbde705ffbd9b3a7fdeea":
        raise ValueError("Unexpected ZV-E10 libObj build")
    layout = root/"mods/mlv2/reference_layout_zve10.txt"
    libobj_base = read_layout(layout)["libObj.so"][0]
    target = libobj_base + 0xa1865c
    original = lib[0xa1865c:0xa18668].hex()
    out = root / ".local/out/zve10-mods/raw_arw_usb3"
    out.mkdir(parents=True, exist_ok=True)
    stem, name = "RawARWUSB3", "RAW USB3 Transport"
    if recorder_timing:
        stem, name = "PcRawRecorderTiming", "PC RAW Recorder Timing"
    elif timing:
        stem, name = "PcRawTiming", "PC RAW Timing"
    elif pc_remote_only:
        stem, name = "PcRawTraceV2", "PC RAW Trace v2"
    obj, elf, mod = (out / (stem + "." + ext) for ext in ("o", "elf", "mod"))
    subprocess.run([GCC,*COMMON_THUMB,"-fpie","-fvisibility=hidden",
                    *(["-DPC_REMOTE_ONLY", "-DRECORDER_USB_TRACE", "-DDCF_MIXED_BANKS"] if pc_remote_only else []),
                    *(["-DPC_REMOTE_TIMING"] if timing else []),
                    *(["-DPC_REMOTE_PHASES"] if recorder_timing else []),
                    "-c",
                    Path(__file__).with_name("transport.c"),"-o",obj],check=True)
    check_no_abs_relocs(obj)
    objects = [obj]
    hooks = ["--hook", f"{target:#x}:{original}:arw_delivery"]
    resumes = {}
    if recorder_timing:
        for offset, expected, entry, resume in PHASE_HOOKS:
            length = len(bytes.fromhex(expected))
            if lib[offset:offset+length].hex() != expected:
                raise ValueError(f"Unexpected firmware instructions at libObj+{offset:#x}")
            hooks.extend(["--hook", f"{libobj_base+offset:#x}:{expected}:{entry}"])
            resumes[resume] = libobj_base + offset + length + 1
        phases = out / (stem + "Phases.o")
        subprocess.run([GCC, *COMMON_THUMB, "-fpie",
                        *(f"-D{key}={value:#x}" for key, value in resumes.items()),
                        "-c", Path(__file__).with_name("pc_remote_phases.S"), "-o", phases],
                       check=True)
        check_no_abs_relocs(phases)
        objects.append(phases)
    subprocess.run([LD,"--build-id=none","-T",root/"mods/mlv2/mod_v2.ld",
                    *objects,"-o",elf],check=True)
    check_disasm(elf,check_helpers=False)
    staged = mod.with_suffix(".staging")
    report = json.loads(subprocess.check_output([
                    sys.executable,"-B","-m","mods.tools.pack_mod_v2","--elf",elf,
                    "--name",name,
                    "--on","arw_life","--off","arw_life",
                    *([] if pc_remote_only else ["--auto-on"]),
                    *hooks, "--reloc-layout",layout,
                    "--bss","65552","--out",staged],cwd=root,text=True))
    if sorted(int(word["value"], 16) for word in report["reloc_words"]) != sorted(resumes.values()):
        raise ValueError("Unexpected recorder timing relocation table")
    staged.replace(mod)
    return mod

if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--pc-remote-timing", action="store_true", help="Package PC Remote RAW with per-frame timings")
    mode.add_argument("--pc-remote-recorder-timing", action="store_true",
                      help="Package PC Remote RAW with recorder phase timings")
    mode.add_argument("--pc-remote-only", action="store_true", help="Package the PC Remote RAW handoff")
    mode.add_argument("--local-writer", action="store_true",
                        help="Build standalone ARM writer ELF only (no installable mod)")
    args = parser.parse_args()
    print(build_writer() if args.local_writer else build(
        pc_remote_only=args.pc_remote_only or args.pc_remote_timing,
        timing=args.pc_remote_timing, recorder_timing=args.pc_remote_recorder_timing))

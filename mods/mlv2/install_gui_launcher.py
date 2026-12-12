"""Redirect ZV-E10 Version-screen GUI RAM loader (/log/zve10-ram-loader/payload.bin) to launch mlv2 + mods."""
from __future__ import annotations

import argparse
import hashlib
import shutil
import sys
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
for p in (
    REPO_ROOT / "research" / "common",
    REPO_ROOT / "research" / "device",
    REPO_ROOT,
):
    sp = str(p)
    if sp not in sys.path:
        sys.path.insert(0, sp)

import senser_fix  # noqa: F401, E402 -- fixes 0x8000 payload loss on PID 0x0336
from pmca.commands.usb import senserShellCommand  # noqa: E402
from pmca.platform.backend.senser import SenserPlatformBackend  # noqa: E402

GUI_PAYLOAD = REPO_ROOT / ".local/out/zve10-mlv2/mlv2_gui_payload.bin"
EXPECTED_VIEW6_MD5 = "9a3cc1f700cbe4a255e29cb5d5b2e2fc"

LOADER_FILES: list[tuple[Path, str, str]] = [
    (REPO_ROOT / ".local/out/zve10-mlv2/mlv2_guard_arm", "/log/mlv2/mlv2_guard", "755"),
    (REPO_ROOT / ".local/out/zve10-mlv2/mlv2.req", "/log/mlv2/mlv2.req", "644"),
    (REPO_ROOT / ".local/out/zve10-mlv2/core.bin", "/log/mlv2/core.bin", "644"),
    (REPO_ROOT / "mods/mlv2/load_mods.sh", "/log/mlv2/load_mods.sh", "755"),
]

MOD_FILES: list[Path] = [
    REPO_ROOT / "mods/wifisync/WiFiSync.mod",
    REPO_ROOT / ".local/out/zve10-mods/photon_bin_6mp/PhotonBin6MP.mod",
    REPO_ROOT / ".local/out/zve10-mods/slog3_ext/SLog3Ext.mod",
    REPO_ROOT / ".local/out/zve10-mods/arrivederci/Arrivederci.mod",
    REPO_ROOT / ".local/out/zve10-mods/dcv_soft/DcvSoft.mod",
    REPO_ROOT / ".local/out/zve10-mods/bitrate_boost/BitrateBoost.mod",
    REPO_ROOT / ".local/out/zve10-mods/movie_nr/MovieNR.mod",
    REPO_ROOT / ".local/out/zve10-mods/iso_min_ss/IsoMinSS.mod",
    REPO_ROOT / ".local/out/zve10-mods/live_af_tap/LiveAfTap.mod",
]


def _pump(raw, idle: float = 1.2, hard: float = 30.0, until: str | None = None) -> str:
    buf = b""
    last = time.time()
    end = time.time() + hard
    while time.time() < end:
        d = raw.readTerminal()
        if d:
            buf += d
            last = time.time()
            if until and until in buf.decode("latin1", "replace"):
                break
        elif until:
            time.sleep(0.03)
        elif time.time() - last > idle:
            break
        else:
            time.sleep(0.02)
    return buf.decode("latin1", "replace")


def _sh(raw, cmd: str, *, hard: float = 30.0) -> str:
    marker = "__DONE_GUIL__"
    raw.writeTerminal(f"{cmd}; echo __DONE_GUIL''__\n".encode("latin1"))
    return _pump(raw, idle=1.5, hard=hard, until=f"\n{marker}")


def stage_sd_card(drive: str | None = None) -> list[Path]:
    """Copy the 8 .mod files to SD:/mods/ on a mounted camera SD card if present."""
    candidates: list[Path] = []
    if drive:
        candidates.append(Path(f"{drive.rstrip(':\\/')}:/"))
    else:
        for letter in "DEFGHIJKLMNOPQRSTUVWXYZ":
            root = Path(f"{letter}:/")
            if (root / "PRIVATE" / "M4ROOT").is_dir():
                candidates.append(root)
    copied: list[Path] = []
    for root in candidates:
        dst_dir = root / "mods"
        dst_dir.mkdir(parents=True, exist_ok=True)
        for src in MOD_FILES:
            if not src.is_file():
                raise FileNotFoundError(f"Missing mod: {src}")
            dst = dst_dir / src.name
            shutil.copy2(src, dst)
            copied.append(dst)
        print(f"[+] Staged {len(MOD_FILES)} mods to {dst_dir}", flush=True)
    return copied


def install_gui(*, check_only: bool = False) -> None:
    if not GUI_PAYLOAD.is_file():
        raise FileNotFoundError(f"Missing GUI payload: {GUI_PAYLOAD}")
    payload_bytes = GUI_PAYLOAD.read_bytes()
    payload_md5 = hashlib.md5(payload_bytes).hexdigest()

    loader_data = []
    for src, dst, mode in LOADER_FILES:
        if not src.is_file():
            raise FileNotFoundError(f"Missing loader file: {src}")
        b = src.read_bytes()
        loader_data.append((b, hashlib.md5(b).hexdigest(), dst, mode))

    mod_data = []
    for src in MOD_FILES:
        if not src.is_file():
            raise FileNotFoundError(f"Missing mod file: {src}")
        b = src.read_bytes()
        mod_data.append((b, hashlib.md5(b).hexdigest(), f"/log/mlv2/mods/{src.name}", "644"))

    def complete(dev) -> None:
        SenserPlatformBackend(dev).start()
        raw = dev.dev

        # 1. Preflight /log state and viewUnified6.so identity
        dev.setTerminalEnable(False)
        dev.setTerminalEnable(True)
        stage_mods_in_log = True
        try:
            _pump(raw, idle=1.5, hard=8.0)
            raw.writeTerminal(b"\n")
            _pump(raw, idle=0.8, hard=3.0)

            pre = _sh(
                raw,
                "/bin/busybox ls -la /log/zve10-ram-loader/payload.bin /log/mlv2/previous-zvos.payload.bin 2>/dev/null || true; "
                "/bin/busybox md5sum /usr/lib/viewUnified6.so /log/zve10-ram-loader/payload.bin 2>/dev/null || true",
            )
            print("=== Camera /log Preflight ===", flush=True)
            print(pre.strip(), flush=True)
            if EXPECTED_VIEW6_MD5 not in pre:
                raise RuntimeError(f"Unexpected /usr/lib/viewUnified6.so (expected {EXPECTED_VIEW6_MD5}):\n{pre}")
            if "/log/zve10-ram-loader/payload.bin" not in pre:
                raise RuntimeError("/log/zve10-ram-loader/payload.bin not found on camera")

            if check_only:
                print("CHECK_ONLY_OK", flush=True)
                return

            # Ensure directories + one-time backup of previous ZVOS payload
            _sh(
                raw,
                "/bin/busybox mkdir -p /log/mlv2 /log/mlv2/mods; "
                "if [ ! -e /log/mlv2/previous-zvos.payload.bin ]; then "
                "/bin/busybox cp /log/zve10-ram-loader/payload.bin /log/mlv2/previous-zvos.payload.bin; "
                "fi",
            )
        finally:
            try:
                dev.setTerminalEnable(False)
            except Exception:
                pass

        # 2. Binary upload via Senser writeFile
        uploads = list(loader_data) + (mod_data if stage_mods_in_log else [])
        uploads.append((payload_bytes, payload_md5, "/log/zve10-ram-loader/payload.next", "644"))
        print(f"=== Uploading {len(uploads)} files via Senser writeFile ===", flush=True)
        for data, md5, dst, _mode in uploads:
            dev.writeFile(dst, data)
            print(f"[+] Wrote {dst} ({len(data)} B, md5={md5})", flush=True)

        # 3. Verify MD5s, chmod, atomically swap payload.bin, and sync
        dev.setTerminalEnable(True)
        try:
            _pump(raw, idle=1.5, hard=8.0)
            raw.writeTerminal(b"\n")
            _pump(raw, idle=0.8, hard=3.0)

            for _data, _md5, dst, mode in uploads:
                _sh(raw, f"/bin/busybox chmod {mode} {dst}")

            all_dst = " ".join(dst for _d, _m, dst, _mode in uploads)
            md5_out = _sh(raw, f"/bin/busybox md5sum {all_dst}")
            print("=== MD5 Verification ===", flush=True)
            print(md5_out.strip(), flush=True)
            for _data, md5, dst, _mode in uploads:
                if md5 not in md5_out:
                    raise RuntimeError(f"MD5 mismatch for {dst} (want {md5})")

            swap_out = _sh(
                raw,
                "/bin/busybox mv /log/zve10-ram-loader/payload.next /log/zve10-ram-loader/payload.bin; "
                "/bin/busybox sync; "
                "/bin/busybox md5sum /log/zve10-ram-loader/payload.bin; "
                "/bin/busybox ls -la /log/mlv2 /log/mlv2/mods /log/zve10-ram-loader",
            )
            print("=== Finalize & Sync ===", flush=True)
            print(swap_out.strip(), flush=True)
            if payload_md5 not in swap_out:
                raise RuntimeError(f"Final payload.bin MD5 check failed (want {payload_md5})")
            print("INSTALL_GUI_LAUNCHER_OK", flush=True)
        finally:
            try:
                dev.setTerminalEnable(False)
            except Exception:
                pass

    senserShellCommand(complete=complete)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--sd-only", action="store_true", help="Only stage .mod files to mounted SD card")
    p.add_argument("--no-sd", action="store_true", help="Skip SD card staging")
    p.add_argument("--check-only", action="store_true", help="Check camera /log state only")
    args = p.parse_args()
    if not args.no_sd:
        stage_sd_card()
    if not args.sd_only:
        install_gui(check_only=args.check_only)

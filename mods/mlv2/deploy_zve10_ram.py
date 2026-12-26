"""RAM-only live deployment of Mod Loader v2 (mlv2) and SMOD v2 mods to Sony ZV-E10 via single-session Senser backend."""
from __future__ import annotations

import argparse
import hashlib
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

STAGE_SPECS: list[tuple[Path, str, bool]] = [
    (REPO_ROOT / ".local/out/zve10-mlv2/mlv2_guard_arm", "/tmp_bt/mlv2_guard", True),
    (REPO_ROOT / ".local/out/zve10-mlv2/mlv2.req", "/tmp_bt/mlv2.req", False),
    (REPO_ROOT / ".local/out/zve10-mlv2/core.bin", "/tmp_bt/mlv2/core.bin", False),
    (REPO_ROOT / "mods/wifisync/WiFiSync.mod", "/tmp_bt/mods/WiFiSync.mod", False),
    (REPO_ROOT / ".local/out/zve10-mods/photon_bin_6mp/PhotonBin6MP.mod", "/tmp_bt/mods/PhotonBin6MP.mod", False),
    (REPO_ROOT / ".local/out/zve10-mods/slog3_ext/SLog3Ext.mod", "/tmp_bt/mods/SLog3Ext.mod", False),
    (REPO_ROOT / ".local/out/zve10-mods/arrivederci/Arrivederci.mod", "/tmp_bt/mods/Arrivederci.mod", False),
    (REPO_ROOT / ".local/out/zve10-mods/dcv_soft/DcvSoft.mod", "/tmp_bt/mods/DcvSoft.mod", False),
    (REPO_ROOT / ".local/out/zve10-mods/bitrate_boost/BitrateBoost.mod", "/tmp_bt/mods/BitrateBoost.mod", False),
    (REPO_ROOT / ".local/out/zve10-mods/movie_nr/MovieNR.mod", "/tmp_bt/mods/MovieNR.mod", False),
    (REPO_ROOT / ".local/out/zve10-mods/iso_min_ss/IsoMinSS.mod", "/tmp_bt/mods/IsoMinSS.mod", False),
    (REPO_ROOT / ".local/out/zve10-mods/raw_arw_usb3/RawARWUSB3.mod", "/tmp_bt/mods/RawARWUSB3.mod", False),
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
    # Split marker in shell syntax so the pty echo does not match before execution finishes.
    marker = "__DONE_MLV2__"
    raw.writeTerminal(f"{cmd}; echo __DONE_MLV2''__\n".encode("latin1"))
    return _pump(raw, idle=1.5, hard=hard, until=f"\n{marker}")


def deploy(*, check_only: bool = False, with_raw_usb3: bool = False) -> None:
    specs = list(STAGE_SPECS)
    if with_raw_usb3:
        specs.append(
            (REPO_ROOT / "research/firmware/dwc3_raw_usb3/raw_usb3_composite.ko", "/tmp_bt/raw_usb3.ko", False)
        )
    expected: dict[str, tuple[bytes, str, bool]] = {}
    for local_path, remote_path, is_exec in specs:
        if not local_path.is_file():
            raise FileNotFoundError(f"Missing local artifact: {local_path}")
        raw = local_path.read_bytes()
        expected[remote_path] = (raw, hashlib.md5(raw).hexdigest(), is_exec)

    def complete(dev) -> None:
        SenserPlatformBackend(dev).start()
        raw = dev.dev

        # 1. Preflight + create directories in /tmp_bt
        dev.setTerminalEnable(False)
        dev.setTerminalEnable(True)
        try:
            _pump(raw, idle=1.5, hard=8.0)
            raw.writeTerminal(b"\n")
            _pump(raw, idle=0.8, hard=3.0)
            pre_out = _sh(
                raw,
                "uname -a; df -h /tmp_bt; /bin/busybox mkdir -p /tmp_bt/mlv2 /tmp_bt/mods; /bin/busybox rm -f /tmp_bt/.mlv2_part_*",
            )
            print("=== Preflight ===", flush=True)
            print(pre_out.strip(), flush=True)
        finally:
            dev.setTerminalEnable(False)

        # 2. Binary bulk upload via Senser writeFile
        print(f"=== Uploading {len(expected)} files via Senser writeFile ===", flush=True)
        t0 = time.time()
        for remote_path, (data, md5, _is_exec) in expected.items():
            t1 = time.time()
            dev.writeFile(remote_path, data)
            print(f"[+] Wrote {remote_path} ({len(data)} B, md5={md5}) in {time.time() - t1:.2f}s", flush=True)
        print(f"Total upload time: {time.time() - t0:.2f}s", flush=True)

        # 3. Verify MD5s, chmod, guard check, guard install, post-check in one terminal session
        dev.setTerminalEnable(True)
        try:
            _pump(raw, idle=1.5, hard=8.0)
            raw.writeTerminal(b"\n")
            _pump(raw, idle=0.8, hard=3.0)

            _sh(raw, "/bin/busybox chmod 755 /tmp_bt/mlv2_guard; /bin/busybox chmod 644 /tmp_bt/mlv2.req /tmp_bt/mlv2/core.bin /tmp_bt/mods/*.mod")
            paths_arg = " ".join(expected.keys())
            md5_out = _sh(raw, f"/bin/busybox md5sum {paths_arg}")
            print("=== MD5 Verification ===", flush=True)
            print(md5_out.strip(), flush=True)
            for remote_path, (_data, md5, _is_exec) in expected.items():
                if md5 not in md5_out:
                    raise RuntimeError(f"MD5 mismatch on camera for {remote_path} (want {md5})")

            print("=== Guard Pre-Check ===", flush=True)
            chk = _sh(raw, "/tmp_bt/mlv2_guard check /tmp_bt/mlv2.req")
            print(chk.strip(), flush=True)
            if "MLV2_RESULT=0" not in chk:
                raise RuntimeError(f"mlv2_guard check failed:\n{chk}")

            if "STATE hooks=v2" in chk:
                print("[=] mlv2 v2 hooks already active; skipping install.", flush=True)
            elif check_only:
                print("[=] --check-only specified; skipping mlv2_guard install.", flush=True)
            elif "STATE hooks=stock" in chk and "shim=zero" in chk:
                print("=== Guard Install ===", flush=True)
                inst = _sh(raw, "/tmp_bt/mlv2_guard install /tmp_bt/mlv2.req")
                print(inst.strip(), flush=True)
                if "MLV2_RESULT=0" not in inst or "INSTALLED" not in inst:
                    raise RuntimeError(f"mlv2_guard install failed:\n{inst}")
            else:
                raise RuntimeError(f"Unexpected guard state before install:\n{chk}")

            print("=== Post-Install Verification ===", flush=True)
            post = _sh(raw, "/tmp_bt/mlv2_guard check /tmp_bt/mlv2.req; /bin/busybox ls -la /tmp_bt/mlv2 /tmp_bt/mods")
            print(post.strip(), flush=True)
            if not check_only and ("MLV2_RESULT=0" not in post or "STATE hooks=v2" not in post):
                raise RuntimeError(f"Post-install check failed:\n{post}")
            if with_raw_usb3 and not check_only:
                print("=== Loading Composite RawUSB3 Backend ===", flush=True)
                ins_cmd = (
                    "rmmod raw_usb3 2>/dev/null; rmmod raw_uvc 2>/dev/null; "
                    "insmod /tmp_bt/raw_usb3.ko && "
                    "IFS=: read M m < /sys/class/misc/raw_usb3/dev && "
                    "/bin/busybox rm -f /tmp_bt/raw_usb3 && "
                    "/bin/busybox mknod /tmp_bt/raw_usb3 c $M $m && "
                    "/bin/busybox ls -l /tmp_bt/raw_usb3; echo INS_RC=$?"
                )
                ins1 = _sh(raw, ins_cmd)
                print(ins1.strip(), flush=True)
                if "INS_RC=0" not in ins1:
                    raise RuntimeError(f"insmod/mknod /tmp_bt/raw_usb3.ko failed:\n{ins1}")
            print("DEPLOY_ZVE10_RAM_OK", flush=True)
        finally:
            try:
                dev.setTerminalEnable(False)
            except Exception:
                pass

    senserShellCommand(complete=complete)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--check-only", action="store_true", help="Stage files and run mlv2_guard check only")
    p.add_argument("--with-raw-usb3", action="store_true", help="Also stage and insmod raw_usb3_composite.ko and create /tmp_bt/raw_usb3 in the same session")
    args = p.parse_args()
    deploy(check_only=args.check_only, with_raw_usb3=args.with_raw_usb3)

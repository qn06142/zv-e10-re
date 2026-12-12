"""Real-world USB 3.0 SuperSpeed throughput benchmark for Sony ZV-E10."""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
import time
from pathlib import Path
from statistics import median
from time import perf_counter

REPO_ROOT = Path(__file__).resolve().parents[3]
for p in (
    REPO_ROOT,
    REPO_ROOT / "research" / "common",
    REPO_ROOT / "research" / "device",
):
    sp = str(p)
    if sp not in sys.path:
        sys.path.insert(0, sp)

import senser_fix  # noqa: F401, E402 -- fixes 0x8000 payload loss on PID 0x0336
from pmca.commands.usb import senserShellCommand  # noqa: E402
from pmca.platform.backend.senser import SenserPlatformBackend  # noqa: E402

HUB_PROBE = REPO_ROOT / ".local/out/zve10-usb3-live-01/hub_speed.exe"
HUB_PATH = r"\\?\USB#ROOT_HUB30#4&82029f0&0&0#{f18a0e88-c30c-11d0-8815-00a0c906bed8}"
TMP_FILE = "/tmp_bt/_u3bench.bin"
LARGE_LIB = "/usr/lib/libObj.so"

# (kib, reps) ladder inside /tmp_bt (1 MiB tmpfs; stays <= 512 KiB when mods are staged)
RAM_PLAN = ((64, 6), (256, 8), (512, 16))


class CountSink:
    def __init__(self) -> None:
        self.count = 0

    def write(self, data: bytes) -> int:
        n = len(data)
        self.count += n
        return n


def _probe_hub() -> None:
    if not HUB_PROBE.is_file():
        return
    for port in ("13", "5"):
        proc = subprocess.run([str(HUB_PROBE), HUB_PATH, port], capture_output=True, text=True)
        out = (proc.stdout or "").strip()
        if "vid=054c" in out:
            print(f"[Windows hub] {out}", flush=True)


def _pump(raw, idle: float = 1.2, hard: float = 15.0, until: str | None = None) -> str:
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


def _sh(raw, cmd: str, hard: float = 15.0) -> str:
    marker = "__U3B_DONE__"
    raw.writeTerminal(f"{cmd}; echo __U3B_DONE''__\n".encode("latin1"))
    return _pump(raw, idle=1.2, hard=hard, until=f"\n{marker}")


def _fmt_stats(label: str, size_bytes: int, durs: list[float]) -> None:
    total_b = size_bytes * len(durs)
    total_s = sum(durs)
    agg_mbs = total_b / total_s / 1e6
    med_mbs = size_bytes / median(durs) / 1e6
    pk_mbs = size_bytes / min(durs) / 1e6
    agg_mbps = agg_mbs * 8.0
    med_mbps = med_mbs * 8.0
    pk_mbps = pk_mbs * 8.0
    print(
        f"  {label:20s}: {len(durs):2d}x {size_bytes/1024:8.1f} KiB = {total_b/1e6:6.2f} MB in {total_s:5.3f} s | "
        f"agg {agg_mbs:6.2f} MB/s ({agg_mbps:6.1f} Mbps) | "
        f"med {med_mbs:6.2f} MB/s ({med_mbps:6.1f} Mbps) | "
        f"peak {pk_mbs:6.2f} MB/s ({pk_mbps:6.1f} Mbps)",
        flush=True,
    )


def run_senser() -> None:
    _probe_hub()

    def complete(dev) -> None:
        SenserPlatformBackend(dev).start()
        raw = dev.dev

        # Read camera kernel link state + MemFree once via terminal
        dev.setTerminalEnable(False)
        dev.setTerminalEnable(True)
        try:
            _pump(raw, idle=1.5, hard=8.0)
            raw.writeTerminal(b"\n")
            _pump(raw, idle=0.8, hard=3.0)
            info = _sh(
                raw,
                "grep -E '^(MemFree|Buffers|Cached):' /proc/meminfo; "
                "for u in /sys/class/udc/*; do echo UDC=$u speed=$(cat $u/current_speed 2>/dev/null) max=$(cat $u/maximum_speed 2>/dev/null); done; "
                "/bin/busybox rm -f " + TMP_FILE,
            )
            print("=== Camera Link & Memory ===", flush=True)
            for line in info.splitlines():
                s = line.strip()
                if (s.startswith("MemFree:") or s.startswith("Buffers:") or s.startswith("Cached:") or s.startswith("UDC=")) and "grep " not in s and "echo " not in s:
                    print(" ", s, flush=True)
        finally:
            try:
                dev.setTerminalEnable(False)
            except Exception:
                pass

        _probe_hub()
        try:
            print("\n=== Senser RAM Bulk OUT (writeFile) & Bulk IN (readFile) ===", flush=True)
            for kib, reps in RAM_PLAN:
                size = kib * 1024
                payload = bytes((i & 0xFF for i in range(size)))
                w_durs: list[float] = []
                r_durs: list[float] = []
                try:
                    dev.deleteFile(TMP_FILE)
                except Exception:
                    pass
                for _ in range(reps):
                    t0 = perf_counter()
                    dev.writeFile(TMP_FILE, payload)
                    w_durs.append(perf_counter() - t0)

                    sink = CountSink()
                    t0 = perf_counter()
                    dev.readFile(TMP_FILE, sink)
                    r_durs.append(perf_counter() - t0)
                    if sink.count != size:
                        raise RuntimeError(f"Short readFile: got {sink.count}, expected {size}")

                _fmt_stats(f"{kib} KiB writeFile", size, w_durs)
                _fmt_stats(f"{kib} KiB readFile", size, r_durs)

            print(f"\n=== Multi-MB Single-Transfer Bulk IN ({LARGE_LIB}) ===", flush=True)
            lib_durs: list[float] = []
            lib_size = 0
            for idx in range(2):
                sink = CountSink()
                t0 = perf_counter()
                dev.readFile(LARGE_LIB, sink)
                dt = perf_counter() - t0
                lib_size = sink.count
                lib_durs.append(dt)
                tag = "cold" if idx == 0 else "warm"
                print(
                    f"  {tag} run: {lib_size} B / {dt:.3f} s = {lib_size/dt/1e6:.2f} MB/s ({lib_size*8/dt/1e6:.1f} Mbps)",
                    flush=True,
                )
            _fmt_stats("libObj.so readFile", lib_size, lib_durs)
            best_read = max(lib_size / min(lib_durs) / 1e6, 0.0)
            print(
                f"\n4K 240 Mbps reference: 30.00 MB/s (240.0 Mbps) -> "
                f"measured peak {best_read:.2f} MB/s ({best_read*8:.1f} Mbps)",
                flush=True,
            )
        finally:
            try:
                dev.deleteFile(TMP_FILE)
            except Exception:
                pass

    senserShellCommand(complete=complete)


def run_uvc(seconds: int) -> None:
    _probe_hub()
    cmd = [
        "ffmpeg", "-hide_banner", "-stats", "-f", "dshow",
        "-i", "video=ZV-E10", "-c", "copy", "-t", str(seconds), "-f", "null", "-",
    ]
    print(f"Running: {' '.join(cmd)}", flush=True)
    proc = subprocess.run(cmd, text=True, capture_output=True)
    out = (proc.stdout or "") + "\n" + (proc.stderr or "")
    print(out.strip(), flush=True)
    if proc.returncode != 0:
        raise SystemExit(proc.returncode)
    m_vid = re.search(r"video:(\d+)KiB", out)
    m_tm = re.search(r"elapsed=(\d+):(\d+):([\d.]+)", out)
    m_fr = re.findall(r"frame=\s*(\d+)\s+fps=\s*([\d.]+)", out)
    if m_vid and m_tm:
        kib = int(m_vid.group(1))
        secs = int(m_tm.group(1)) * 3600 + int(m_tm.group(2)) * 60 + float(m_tm.group(3))
        mbs = kib * 1024 / secs / 1e6
        fps_info = f"{m_fr[-1][0]} frames @ {m_fr[-1][1]} fps" if m_fr else ""
        print(f"UVC SUMMARY: {kib} KiB in {secs:.2f} s ({fps_info}) = {mbs:.2f} MB/s ({mbs*8:.1f} Mbps)")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--mode", choices=("senser", "uvc"), default="senser")
    p.add_argument("--seconds", type=int, default=10, help="Capture duration for --mode uvc")
    args = p.parse_args()
    if args.mode == "senser":
        run_senser()
    else:
        run_uvc(args.seconds)

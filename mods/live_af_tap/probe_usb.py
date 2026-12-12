"""Probe LiveAfTap.mod: enable LiveView (0xAF000003) and stream native 0xFFFFC002 JPEGs."""
from __future__ import annotations

import struct
import sys
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT))

from pmca.usb.driver.windows.wpd import MtpContext  # noqa: E402


def main() -> None:
    with MtpContext() as ctx:
        devs = list(ctx.listDevices(0x054C))
        if not devs:
            raise SystemExit("No Sony WPD device found (switch USB Connection -> PC Remote)")
        drv = ctx.openDevice(devs[0])

        # Enable LiveView via SetLiveViewStatus(1)
        resp, _ = drv.sendReadCommand(0x1009, [0xAF000003])
        print(f"Enable LiveView (0xAF000003) resp={resp:#x}")
        time.sleep(0.25)

        t0 = time.perf_counter()
        ok = 0
        last = b""
        for i in range(20):
            resp, data = drv.sendReadCommand(0x1009, [0xFFFFC002])
            if resp == 0x2001 and len(data) > 100:
                ok += 1
                last = data
            else:
                print(f"frame {i}: resp={resp:#x} len={len(data)}")
                time.sleep(0.05)
        dt = time.perf_counter() - t0
        print(f"LiveView JPEG: {ok}/20 in {dt:.3f}s -> {ok/dt:.1f} fps, last_len={len(last)}")
        if last:
            # Find JPEG SOI (FFD8) inside Sony's LiveView frame container
            soi = last.find(b"\xff\xd8")
            print(f"Container header ({soi} B):", last[:min(32, max(0, soi))].hex())
            if soi >= 0:
                eoi = last.rfind(b"\xff\xd9")
                jpg = last[soi : eoi + 2] if eoi > soi else last[soi:]
                out_jpg = REPO_ROOT / ".local/out/zve10-mods/live_af_tap/live_view.jpg"
                out_jpg.write_bytes(jpg)
                print(f"Saved {out_jpg} ({len(jpg)} B)")


if __name__ == "__main__":
    main()

"""Mount the SD card over Senser and measure free space and sequential write speed."""
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(REPO), str(REPO / "research/common"), str(REPO / "research/device/zve10_hardware_map")]
import senser_fix  # noqa: F401
from capture_display_state import TerminalSession
from pmca.commands.usb import senserShellCommand
from pmca.platform.backend.senser import SenserPlatformBackend
from zve10_dumpall import _preflight

CMDS = [
    ("mkdir -p /tmp/sd", True),
    ("mount -t vfat /dev/mmca1 /tmp/sd", True),
    ("busybox df -k /tmp/sd", True),
    ("busybox mount | busybox grep sd", True),
    ("busybox free", True),
    ("busybox dd if=/dev/zero of=/tmp/sd/wtest.bin bs=1M count=512 conv=fsync", True),
    ("rm -f /tmp/sd/wtest.bin", True),
]


def worker(device):
    SenserPlatformBackend(device).start()
    device.setTerminalEnable(False)
    device.setTerminalEnable(True)
    terminal = TerminalSession(device.dev, {c for c, _ in CMDS})
    try:
        for cmd, allow in CMDS:
            rc, body = terminal.run(cmd, timeout=90)
            print(f"$ {cmd} -> rc={rc}\n{body.strip()}\n", flush=True)
    finally:
        device.setTerminalEnable(False)


if __name__ == "__main__":
    _preflight()
    senserShellCommand(complete=worker)

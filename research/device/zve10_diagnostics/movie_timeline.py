"""Extract stock imaging markers from a saved or piped Sony tmonitor trace."""
import argparse
import re
import sys
from decimal import Decimal

PROFILE = re.compile(r"\[\s*(\d+\.\d+)\s*\]\s+-profile user (.+?) cpu:(\d+)")
MARKERS = {
    "ALL::VD_Pos", "ALL::VD_Drv", "SetIDTWak", "TC::HS3_Mai_2",
    "SetImgExp", "SetImgRd", "SetCamCor", "StaCamCore S", "StaCamCor E",
    "irq:74", "irq:75",
}


def timeline(lines):
    # A saved session can contain several disjoint reads or identical replays.
    seen = set()
    previous = origin = None
    window = 0
    last = {}
    for number, line in enumerate(lines, 1):
        match = PROFILE.search(line)
        if not match:
            continue
        stamp, name, cpu = match.groups()
        us = int(Decimal(stamp) * 1_000_000)
        if previous is None or us < previous or us - previous > 10_000:
            window += 1
            origin = us
            last.clear()
        previous = us
        if name.startswith("irq:"):
            name = name.partition(",")[0]
        key = us, name, cpu
        if name not in MARKERS or key in seen:
            continue
        seen.add(key)
        delta = us - last[name] if name in last else ""
        last[name] = us
        yield window, number, stamp, us - origin, cpu, name, delta


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", nargs="?", type=argparse.FileType("r", encoding="utf-8",
                                                                errors="replace"), default=sys.stdin)
    print("window,line,seconds,offset_us,cpu,marker,same_marker_delta_us")
    for row in timeline(parser.parse_args().file):
        print(*row, sep=",")

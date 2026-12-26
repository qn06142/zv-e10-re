"""Deterministic MMIO state parser & differ across stock snaps, --hs3 reports, and Unicorn JSON traces."""
import argparse
import json
from pathlib import Path
import re

from trace_camcore import mmio_block

HEX8_EQ_RE = re.compile(r"\b([0-9a-fA-F]{8})=([0-9a-fA-F]{8})\b")
W_LINE_RE = re.compile(r"^W\s+([0-9a-fA-F]{6,8})\s+([0-9a-fA-F]{8})(?:\s+([0-9a-fA-F]{8}))*")


def parse_stock_snap(path: Path, phase: str = "LIVE") -> dict[int, int]:
    """Parse isp0-stock-snap.txt for PRE or LIVE register values."""
    out = {}
    want_live = phase.upper() == "LIVE"
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        tag = line.split(" ", 1)[0]
        if want_live and not tag.startswith("LIVE_"):
            continue
        if not want_live and (tag.startswith("LIVE_") or not (tag.startswith("PRE_") or tag.startswith("ISP0_") or tag.startswith("ARB_") or tag.startswith("DFE_") or tag.startswith("CAMCORE_"))):
            continue
        for m in HEX8_EQ_RE.finditer(line):
            addr = int(m.group(1), 16)
            val = int(m.group(2), 16)
            out[addr] = val
    return out


def parse_hs3_report(path: Path, col: int = 0) -> dict[int, int]:
    """Parse b5-hs3-*/report.json `W <addr> <v0> <v1> <v2> <v3>` snapshots."""
    text = path.read_text(encoding="utf-8", errors="replace")
    if path.suffix == ".json":
        obj = json.loads(text)
        text = obj.get("runs", {}).get("b5-burst", "")
    out = {}
    for line in text.splitlines():
        if line.startswith("W "):
            parts = line.split()
            addr = int(parts[1], 16)
            vals = [int(x, 16) for x in parts[2:]]
            if vals:
                out[addr] = vals[min(col, len(vals) - 1)]
    return out


def parse_unicorn_json(path: Path, index_or_name: str = "0") -> dict[int, int]:
    """Parse trace_camcore.py --json output by index or scenario substring."""
    arr = json.loads(path.read_text(encoding="utf-8"))
    if index_or_name.isdigit():
        item = arr[int(index_or_name)]
    else:
        item = next(x for x in arr if index_or_name in x["name"])
    return {int(a, 16): int(v, 16) for a, v in item["final"].items()}


def load_source(spec: str) -> tuple[str, dict[int, int]]:
    """Load path[:phase_or_col]."""
    if ":" in spec and not Path(spec).exists():
        # Handle Windows drive letter like C:\... carefully: split on last colon if >2 chars after or non-drive
        idx = spec.rfind(":")
        if idx > 1:
            path_str, sel = spec[:idx], spec[idx + 1 :]
        else:
            path_str, sel = spec, ""
    else:
        path_str, sel = spec, ""

    p = Path(path_str)
    if p.is_dir():
        if (p / "isp0-stock-snap.txt").is_file():
            p = p / "isp0-stock-snap.txt"
        elif (p / "report.json").is_file():
            p = p / "report.json"

    name = p.name
    if "stock-snap" in name:
        phase = sel or "LIVE"
        return f"{p.parent.name}:{phase}", parse_stock_snap(p, phase)
    if name == "report.json" or p.suffix == ".log":
        col = int(sel) if sel.isdigit() else 0
        return f"{p.parent.name}:col{col}", parse_hs3_report(p, col)
    if p.suffix == ".json":
        return f"{p.name}:{sel or '0'}", parse_unicorn_json(p, sel or "0")
    raise ValueError(f"Unsupported MMIO source: {spec}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("left", help="Left MMIO source (path[:LIVE|PRE|col|scenario])")
    ap.add_argument("right", help="Right MMIO source (path[:LIVE|PRE|col|scenario])")
    ap.add_argument("--block", default="all", help="Filter block: all, SOC_CRG, ARB, ISP0, IIF0_SGC1, MIF, DFE")
    ap.add_argument("--shared-only", action="store_true", help="Only compare addresses present in both sources")
    args = ap.parse_args()

    lname, left = load_source(args.left)
    rname, right = load_source(args.right)
    addrs = sorted((set(left) & set(right)) if args.shared_only else (set(left) | set(right)))

    print(f"Comparing {lname} ({len(left)} regs) vs {rname} ({len(right)} regs), block={args.block}")
    diffs = 0
    for a in addrs:
        blk = mmio_block(a)
        if args.block != "all" and blk.lower() != args.block.lower():
            continue
        vl = left.get(a)
        vr = right.get(a)
        if vl != vr:
            diffs += 1
            sl = f"{vl:#010x}" if vl is not None else "<absent>  "
            sr = f"{vr:#010x}" if vr is not None else "<absent>  "
            print(f"  {a:#010x} [{blk:9s}]: {sl}  vs  {sr}")
    print(f"Total diffs: {diffs}")


if __name__ == "__main__":
    main()

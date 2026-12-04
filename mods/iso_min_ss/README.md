# ISO AUTO Min. SS (`IsoMinSS.mod`) — Sony ZV-E10

Ports the ILCE-6400's **ISO AUTO Minimum Shutter Speed** feature to the Sony ZV-E10 (`FW 2.02/2.03`, `SMOD v2 + SMNU`).

## How it works
ZV-E10's `av-cam.bin` (`0x635c6000`) already contains `CheckSetIsoAutoMinShutSpeed` (`0x4104`, writer `0x63c1bb60`) and the AE consumer (`0x63bd3fdc`), which reads:
- `mode` (`VA 0x6448e734`, `PA 0x0448e734`, `u32`): `0` = exact `numer/denom`, `!= 0` = Auto
- `denom` (`VA 0x6448e738`, `PA 0x0448e738`, `u32`): denominator (e.g. `250` for `1/250s`)
- `numer` (`VA 0x6448e73c`, `PA 0x0448e73c`, `u16`): numerator (`1`)

Because the ZV-E10 menu hides this item, `IsoMinSS.mod` exposes it in the `Mods` tab with a nested submenu (`1/60s`, `1/125s`, `1/250s`, `1/500s`, `1/1000s`, `1/2000s`). Turning it **ON** saves the stock values and writes `(mode=0, denom, numer=1)` to `av-cam` RAM via `/dev/mem` (verified by readback); turning it **OFF** restores the stock values.

## Build
```powershell
.\.venv\Scripts\python.exe mods/iso_min_ss/build_zve10.py
```
Output: `.local/out/zve10-mods/iso_min_ss/IsoMinSS.mod`

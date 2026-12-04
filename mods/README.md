# Sony ZV-E10 (`30110_05.2025031501` / FW 2.02–2.03) Mods Port

Windows-native port of `ivica00/bionz-x-research` **Mod Loader v2 (`mlv2`)** and **SMOD v2** camera mods to the Sony ZV-E10.

> **Verification scope:** All builds, hooks, and mod payloads are verified offline via ARM Thumb-2 Unicorn emulation against extracted ZV-E10 firmware dumps; `mlv2`, `BitrateBoost`, and the Version-screen GUI launcher have additionally been verified on live ZV-E10 hardware (`30110_05.2025031501` / FW 2.02–2.03). Zero flash (`av-cam.bin`, `/usr`, `Backup.bin`) writes are made.

## Upstream Reference Commits

- Base repo (`ivica00/bionz-x-research`): `ef6d7523bf49a28828bdebed57208fc6ca7faba5`
- PR #1110 (`mlv2`): `e93805cbf8fc9a1e367a90a1d35c1a3fc96b2a86`
- PR #1113 (`WiFiSync`): `801f71da5b35a3f5d2eb239aab1d40c0b8eddd83`

## Target Firmware & Local Toolchain

- **Camera / FW:** Sony ZV-E10 `30110_05.2025031501` (FW 2.02 / 2.03)
- **`av-cam.bin` (`.local/dumps/av-cam.bin`):** `17,289,388` B, SHA-256 `bc6cba98c1ce5ef9c7692b9701ed855c25958d285a646ef90dc3fdf398f5c4fa`, base VA `0x635C6000`, `ORIL` data VA `0x64560700`, data size `0x000D7A20`
- **`Backup.bin` (`.local/dumps/camera_2025/usr/setting/Backup.bin`):** `1,235,740` B (`0x12DB1C`)
- **Compiler / Python:** `C:\msys64\ucrt64\bin\arm-none-eabi-{gcc,ld,readelf,objdump}.exe` and `.\.venv\Scripts\python.exe`

## Ported Components & Build Outputs

| Component | Path | Output Artifact(s) | Size (B) | SHA-256 | ZV-E10 Targets / Notes |
| --- | --- | --- | --- | --- | --- |
| **Mod Loader v2 (`mlv2`)** | `mods/mlv2/` | `.local/out/zve10-mlv2/core.bin`<br>`.local/out/zve10-mlv2/shim.bin`<br>`.local/out/zve10-mlv2/mlv2_guard_arm` | `10,536`<br>`1,008`<br>`19,240` | `9716a6bb0ea519dee587384cd82a0a93024e82222d7abdda05d38e7bdedb8e4d`<br>`a5c46d685114c68f78018f38a69c7370ef34ca92f3130c3838da62a5ce2f270a`<br>`beed04b7b409743003366eb3acd325a302703c982093a89c2a539dd1b8b7c2c3` | Shim `0x5662800`; `libWcg.so` / `reference_layout_zve10.txt` |
| **WiFiSync** | `mods/wifisync/` | `mods/wifisync/WiFiSync.mod` | `74,352` | `e88c78fd9883aa9ed75e06f05ad510b25c2d081fc87d11ca030088f73609ddfe` | Profile `camera_profiles/zve10-fw202-8276.json` (`Fsys` family C) |
| **PhotonBin 6MP** | `mods/photon_bin_6mp/` | `.local/out/zve10-mods/photon_bin_6mp/PhotonBin6MP.mod` | `6,612` | `d2eaa3bf54a9b64c84d85d6d5509216fff4acc81ddbb978eef8f0d2e3fd1e87b` | `MakeRawInfoArea` `0x07318a48`; `PA_MAIN_MCONV=0x037AC786`, `PA_ZAF_MCONV=0x037AC83C`, `PA_1H2H_SILENT=0x0390706C`, `PA_1H2H_BULB=0x0390707A` |
| **S-Log3 Ext** | `mods/slog3_ext/` | `.local/out/zve10-mods/slog3_ext/SLog3Ext.mod` | `1,656` | `1e5acadc33056c8b836e98f5d5d687134ec5a6e3a66cf4a5c5b995dff019d74d` | `REC31_VA=0x63EA7A18`, `SLOT63_PA=0x045F5D24`, `REC_FNV_EXP=0x0F64E280` |
| **Arrivederci** | `mods/arrivederci/` | `.local/out/zve10-mods/arrivederci/Arrivederci.mod` | `129,728` | `c495480b008583bab7ff036c7851aca2a4b4ff77c856d3d4ea4e3d721652cbc7` | `GAMMA_PA=0x03EA7A18`, `COLOR_PA=0x044B6F96`, `COLOR_WB_PA=0x044B6138`, `CC_TUNING_PA=0x044B5F5E`, `REFADR0_PA=0x0451C6D1` |
| **DCV Soft 50%** | `mods/dcv_soft/` | `.local/out/zve10-mods/dcv_soft/DcvSoft.mod` | `2,340` | `c02662e2d3ebcf2fd5e5a6fc3addb71537956a71ebab096a9e963bd8c07a963b` | Tmpfs bind-mount over `/usr/sabin/dcv_psf_table_movie{,_4k,_bayer}.bin` |
| **Bitrate Boost** | `mods/bitrate_boost/` | `.local/out/zve10-mods/bitrate_boost/BitrateBoost.mod` | `4,500` | `69417d15e637e4038a4977bd60a111bce248192227fac3b2c01eb63252e7a839` | `BB_ROW_BASE_PA=0x03E8A620` (`config_start_param_avc`) |
| **Movie NR** | `mods/movie_nr/` | `.local/out/zve10-mods/movie_nr/MovieNR.mod` | `4,496` | `7d028783aab6e87c89804822671e0ddda7cb1a40be60c8edd611fff266657e83` | `NR_GOT_SLOT_PA=0x0463CB48`, `NR_WORK_VA=0x643C4540`, `CS_PTR_NR_PA=0x045D1338` (idx 131), `CS_IS_PAL_PA=0x043BD430`, live `0x03CB88` / `0x051554` |
| **ISO Min SS** | `mods/iso_min_ss/` | `.local/out/zve10-mods/iso_min_ss/IsoMinSS.mod` | `1,268` | `91342824bd1036c3203e4b083890b3b05429ac52df67070dd429a07655b928ac` | `MINSS_MODE_PA=0x0448E734`, `MINSS_DENOM_PA=0x0448E738`, `MINSS_NUMER_PA=0x0448E73C` (`CheckSetIsoAutoMinShutSpeed` `0x4104`); SMNU `1/60s`–`1/2000s` |

Shared Python helpers ported from upstream live in `mods/tools/`.

## Build Commands (Windows)

```powershell
# Mod Loader v2 + guard
.\.venv\Scripts\python.exe -B mods/mlv2/build_zve10.py --out .local/out/zve10-mlv2

# Individual SMOD v2 mods
.\.venv\Scripts\python.exe -B mods/photon_bin_6mp/build_zve10.py --out .local/out/zve10-mods/photon_bin_6mp
.\.venv\Scripts\python.exe -B mods/slog3_ext/build_zve10.py --out .local/out/zve10-mods/slog3_ext
.\.venv\Scripts\python.exe -B mods/arrivederci/build_zve10.py --out .local/out/zve10-mods/arrivederci
.\.venv\Scripts\python.exe -B mods/dcv_soft/build_zve10.py --out .local/out/zve10-mods/dcv_soft
.\.venv\Scripts\python.exe -B mods/bitrate_boost/build_zve10.py --out .local/out/zve10-mods/bitrate_boost
.\.venv\Scripts\python.exe -B mods/movie_nr/build_zve10.py --out .local/out/zve10-mods/movie_nr
.\.venv\Scripts\python.exe -B mods/iso_min_ss/build_zve10.py --out .local/out/zve10-mods/iso_min_ss
```

## Offline Unicorn Verification Commands

```powershell
.\.venv\Scripts\python.exe -B mods/mlv2/test_mlv2_zve10_unicorn.py .local/out/zve10-mlv2 .local/dumps/camera_2025/usr/usr/lib mods/wifisync/WiFiSync.mod
.\.venv\Scripts\python.exe -B mods/mlv2/test_mlv2_zve10_guard_unicorn.py .local/out/zve10-mlv2 .local/dumps/camera_2025/usr/usr/lib
.\.venv\Scripts\python.exe -B mods/wifisync/test_fsys_family_unicorn.py --allow-skip
.\.venv\Scripts\python.exe -B mods/photon_bin_6mp/test_mod_v2_unicorn.py .local/out/zve10-mods/photon_bin_6mp
.\.venv\Scripts\python.exe -B mods/slog3_ext/test_mod_v2_unicorn.py
.\.venv\Scripts\python.exe -B mods/arrivederci/test_mod_v2_unicorn.py .local/out/zve10-mods/arrivederci
.\.venv\Scripts\python.exe -B mods/dcv_soft/test_mod_v2_unicorn.py .local/out/zve10-mods/dcv_soft/DcvSoft.mod
.\.venv\Scripts\python.exe -B mods/bitrate_boost/test_mod_v2_unicorn.py .local/out/zve10-mods/bitrate_boost/BitrateBoost.mod
.\.venv\Scripts\python.exe -B mods/movie_nr/test_mod_v2_unicorn.py .local/out/zve10-mods/movie_nr/MovieNR.mod
.\.venv\Scripts\python.exe -B mods/iso_min_ss/test_mod_v2_unicorn.py .local/out/zve10-mods/iso_min_ss/IsoMinSS.mod
.\.venv\Scripts\python.exe -B mods/mlv2/test_gui_launcher_unicorn.py
```

## Live Camera Deployment & Verification

- **RAM-only USB deploy (`mods/mlv2/deploy_zve10_ram.py`):** Stages `mlv2_guard`, `mlv2.req`, `core.bin`, and all 8 `.mod` files into `/tmp_bt` via `SenserPlatformBackend` (`dev.writeFile`), verifies all MD5s on-camera, and installs `mlv2` hooks into `im.elf` RAM (`DEPLOY_ZVE10_RAM_OK`; power cycle resets to stock).
- **Version-screen GUI launcher (`mods/mlv2/gui_launcher.c`, `mods/mlv2/load_mods.sh`, `mods/mlv2/install_gui_launcher.py`):** Builds `mlv2_gui_payload.bin` (`288` B, `test_gui_launcher_unicorn.py` 5/5 PASS) and installs it to `/log/zve10-ram-loader/payload.bin` (backing up previous ZVOS launcher to `/log/mlv2/previous-zvos.payload.bin`). Pressing `Setup → Version → Up → Down → Left → Right → Up` shows `MODS ON`, mounts SD read-only (`/dev/mmca1` / `mmca10p1` / `250:11`) to copy `SD:\mods\*.mod`, falls back to `/log/mlv2/mods/*.mod`, and runs `mlv2_guard install`.
- **Hardware verified on live Sony ZV-E10:** Live `mlv2` menu/hooks, `BitrateBoost` (`C1875.MP4` probed at `230.30 Mbps` 4K with `Short no-B` `I P P P P P` GOP), `IsoMinSS` (ISO AUTO Min. SS clamping in `A` mode), and Version-screen SD-automount GUI launcher verified.

## Safety & Behaviour Notes

- **Remaining offline-only items:** `PhotonBin6MP`, `SLog3Ext`, `Arrivederci`, `DcvSoft`, `MovieNR`, and `WiFiSync` (`WiFiSync` refuses `ON` on ZV-E10 pending `WL_REG_ON` confirmation) were tested offline in Unicorn; only `mlv2`, the GUI launcher, and `BitrateBoost` have live camera confirmation so far.
- **`Arrivederci.mod`:** ZV-E10 `Matrix calc` (`0x63b01a28`) inspects `[CC_STRUCT + 0x3f8]` (`0x01`) and routes S-Gamut3.Cine through `0x63b01860` 3-WB interpolation (`COLOR_WB_PA`, 27 `int16`) instead of `+0x1190`. Both `COLOR_PA` (`+0x1190`) and `COLOR_WB_PA` (`+0x332`) are swapped cleanly against ZV-E10's stock values on ON and restored on OFF; note that the ARRI color coefficients (`COLOR_ARRI`) are upstream's a6400-fitted matrix, and `Arrivederci` must be turned OFF before power-off if Backup-saved CC/3DLUT state is synced.
- **`MovieNR.mod`:** On ZV-E10, `0x0003002E` / `0x000300D7` sits at CamShadow index **131** (`CS_PTR_NR_PA=0x045D1338`, `NR_WORK_VA=0x643C4540`, `NR_GOT_SLOT_PA=0x0463CB48`). `CamShadow` slot redirection protects Backup RAM while ON; block-2 `q >= t` threshold gates close queries up to `0xFFFE` (a query of `0xFFFF` still passes `q >= 0xFFFF`).
- **`WiFiSync` (`test_fsys_family_unicorn.py`):** Running `test_fsys_family_unicorn.py --allow-skip` without a Type-A `libInfraFsys.so` reports `checks=0 failures=0 skipped=1` (skipping the cross-family Type-A vs Type-B comparison); running `own_checks`, canary comparison, and stack-depth checks directly against `.local/dumps/camera_2025/usr/usr/lib/libInfraFsys.so` runs 55 checks (`FAILURES=0`).

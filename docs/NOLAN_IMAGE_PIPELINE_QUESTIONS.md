# Questions for Nolan — Image Pipeline, RAW Video & Bare-Metal Sensor Startup

> **Context:** We're working on bare-metal ZV-E10 (`CXD90057` + `IMX284`) Bayer RAW acquisition, USB3 RAW streaming, and a standalone bare-metal OS (`ZVOS`), and trying to close specific hardware/firmware gaps without needing full file uploads.
>
> *(Updated after seeing your local `ZVP-Tool` with `3:2 30P/24P (2016×1336)`, `Uncompressed 12-bit` / `cRAW`, `80.25 MB/s` USB, and `ZVP_USB_20261225_200425_000000.dng`.)*

---

## 1. RAW Video & `USB ExtRec` (`2016×1134` / `2016×1336` 3:2)

1. **How did you get `3:2 30P` & `3:2 24P` (`2016×1336`, 3×3 binned)?**
   - Your DNG (`2016×1336`, RGGB, `bits 13:2`, `BlackLevel=512`, right margin `1996..2015`) matches our `ISP0_AIF3` (`CamHead W0`) line width (`2016 px`), except ours is `16:9` (`2016×1122`).
   - Which `IMX284` sensor mode ID (or `SGC` / `Ifmt` / `CamCore` table override) switches the 3×3 binned readout from `16:9` (`2016×1122`) to `3:2` Open Gate (`2016×1336`) at 24p and 30p?

2. **Exact Tap Point (`RdcW0` vs. `ISP0_AIF3` vs. `ISP1_AIF6` vs. DMM):**
   - For **Uncompressed 12-bit (`5.14 MiB/f` = 16-bit words with `bits 13:2`)** vs. **`cRAW` (`2.57 MiB/f`)**, where are you tapping the buffer?
   - Are you pulling from `DFECore::RdcW0` (`0xfc0a9000`/`0xfc0a9200`, CamAif 5/6), `ISP0_AIF3` (`0xf3002380`), `ISP1_AIF6` (`0xf3102200`), or a DMM (`MemMap`) / `av-cam` buffer?
   - Is `cRAW` (`2.57 MiB/f`) compressed on-camera by `RdcW0` / `Ofmt` hardware before USB, or packed in software?

3. **`80.25 MB/s` Sustained USB 3.0 & Frame Fence:**
   - How are you pushing `80+ MB/s` over USB with 0 drops inside `LD_PRELOAD` (custom bulk endpoint, `usbg` / `dwc3` gadget ioctl, PTP/MTP data phase, or something else)?
   - What completion/ownership fence guarantees USB never reads a half-written or cancelled frame? (In `av-cam.bin`, we found the `0x63b318ec` waiter ignores cancellation markers and `CamAif::Stop` at `0x637a3c48` times out after 1000 polls even while `busy=1`.)
   - Why is SD disabled in `PC Remote` mode (DMM pool contention, `S-Ele Refresh!` watchdog, or SD bandwidth), and how do you keep `.WAV` audio synced across takes?

4. **Higher-Res (`4896×2760` / `6000×3376`) & `av-cam` Resource `0x39`:**
   - In `av-cam.bin`, 23.976 fps modes (`0x1f` / `0xb5`) select `compressType=3`, `VDNum=2`, MIPI `0x31`, and DFE resource `0x39` (which has no `RdcW0` Aif 5/6 enabled and fails with `SgcParam Not Found` if you force `0x2f`). Did you hit that wall on full-res 24p/4K, and is that why `ZVP-Tool` uses 3×3 binned `2016×1336`?

---

## 2. Image Pipeline (`DFE` / `ISP0` / `CamHead` / `IIF` / `Mwrap`)

1. **`ISP0_AIF3` vs. `ISP0_AIF4` Deadlock, `IIF3 bof=1`, and `S-Ele Refresh!`:**
   - On stock LiveView (`CAMERA_SCN_EE_START_STOP`), we found `ISP0_AIF3` (`CamHead W0`, `0xf3000478` bit 0) and `ISP0_AIF4` (`CAMOUT_V`) are mutually exclusive per frame, and `CamHead 0478[0]=1` alone triggers Core 1's `S-Ele Refresh!` watchdog (`0x63925d0c` when `PA 0x043d6c7c > 10`; bypassing via `PA 0x043bf524 |= 0x00020000` stops the crash).
   - Even with `ARC0/CAS0/DEV0/E00` off, continuous `ISP0_AIF3` hits `IIF3` buffer overflow (`0xf312047c` `bof=1`) mid-frame and stalls `MIF_000`/`CamHead` at `0x00010000`. We also noticed `ISP0_AIF3`'s AIC bus arbiter (`0xf2804114`, `0xf2807064`) sits at `0x00000477` (`pri0=7`, lowest) vs. `0x40000470` (`pri0=0`) on `AIF1`/`AIF5`.
   - **Question:** Did you hit `IIF3 bof=1`, AIC arbiter priority, or `S-Ele Refresh!` when tapping continuous 30p/24p? If so, what cleared or prevented the multi-frame stall?

2. **`CamHead` Bypass (`0xf30001c0`) & Sample Bit-Shift:**
   - Your DNG has `99.995%` of pixels aligned to `bits 13:2` (`(raw & 3) == 0`, `BlackLevel=512`), matching our `ISP0_AIF3` W0 samples. Do you know what the `0xf30001c0` bypass bits (`0x68b4` LiveView vs. `0x7fbc` full RAW bypass) or `0xf3000904` (`bits 9:8`) control, and where the 2-bit shift happens?

3. **`Ofmt_Mwrap` (`0xfc0a7000`), DFE Crossbar (`0xfc0a0150..18c`), and `RdcW0` Shared Regs:**
   - Did you have to reprogram the DFE internal crossbar (`0xfc0a0150..18c`) or `Ofmt_Mwrap` to route live Bayer to DDR, or does a stock movie/LiveView preset already leave a usable path open?
   - Any insight into what `RdcW0` formatter's shared writes to `0xfc0a0500/0504` and `0xfc0a0560/0564` actually do in hardware?

4. **Color / Pipeline Metadata (`export_zcr1_media`):**
   - When unpacking `ZCR1` to 16-bit Linear CinemaDNG, do you pull black level, white balance, `SonyToneCurve` / `cRAW` tables, and `yc_bit_depth` (`DEPTH_8/10/12/14`) dynamically from `av-cam` / `ImagerCtrl_IMX284`, or hardcode them per preset?

---

## 3. ZVOS Bare-Metal Sensor Startup (`IMX284` + `CXD90057`)

We have a bare-metal OS (`ZVOS`) running on Cortex-A5 after Linux quiesce + MMU takeover (LCD scanout works, and our Linux `Senser` runner captures 300 frames at 29.97 fps via `ISP0_AIF3`). However, **cold/bare-metal sensor startup** stalls in two places:

1. **`SGC0` / `SyncSeq` Start Qualification Stall:**
   - On cold bring-up, we load `dfe_dat.bin` (mailbox reaches `0xff`), match **64/64** DFE PLL/CRG words, **63/64** `SGC0` words, and **79/80** `SyncSeq` words vs. active stock, and achieve SLVS-EC lane lock (`0xfc0f00ac = 2`).
   - Yet `DrvSGC0` (`0xfc0a1110[16]`) stays `0`, `HVcnt` stays `0x3fff3fff`, `Fcnt` stays `0x7c`, and `SyncSeq` (`0xfc080030`) freezes—timing out on SPI burst #7 (streaming commit).
   - **Question:** What upstream signal, clock, or register write actually delivers/qualifies the primary sync edge to `SyncSeq` and `SGC0`? Is `SYSV` or a specific `CRG` / `SGC1` / `SyncTask` (`0x635ce230`) trigger required before `SGC0` will latch?

2. **`IIF0` (`0xf3120040`) Preflight Gate in ZVOS:**
   - When running our working `ISP0_AIF3` Mode-1 capture inside `ZVOS` (instead of Linux `Senser`), `Mwrap` (`0xfc0a7044`) runs (`508×602`), `BOF=0`, and `SGC1` is active, **but `IIF0` never pulses `RUN` and `AIF3` transfers 0 bytes.**
   - The only preflight register difference before arming is `IIF0 +0x40` (`0xf3120040`) reading `0x02000007` in ZVOS vs. `0x02000006` in working `Senser` (plus `CRG0` `0xf2a00020` bit 31).
   - **Question:** Do you know what bit 0 of `0xf3120040` (`IIF0`) represents, or what clears/gates `IIF0` so it accepts frames from `Mwrap`?

3. **Cold `IMX284` + `dfe_dat.bin` Init Without Stock `av-cam`:**
   - Have you ever initialized `IMX284` (PMIC/GPIO rails + P2S SPI `0xfc088300` + `dfe_dat.bin` + `ComboPHY`/`AFE`/`SLVS-EC`) completely from scratch without `av-cam` having run LiveView first? If yes, any gotchas in power-up ordering or `dfe_dat.bin` (`0x01036d00` / `0xfc080104`) handshakes?

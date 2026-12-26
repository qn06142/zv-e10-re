# Questions for Nolan — Image Pipeline, RAW Video & Bare-Metal Sensor Startup

> **Context:** We're working on bare-metal ZV-E10 (`CXD90057` + `IMX284`) Bayer RAW acquisition, USB RAW streaming, and a standalone bare-metal OS (`ZVOS`), and trying to close specific hardware/firmware gaps without needing full file uploads.

---

## 1. RAW Video & `USB ExtRec` (`2016×1134` `ARW2 cRAW`)

1. **Exact Tap Point (`RdcW0` vs. `ISP0_AIF3` vs. `ISP1_AIF6` vs. DMM):**
   - Where are you pulling the `2016×1134` cRAW frames from? Are you tapping `DFECore::RdcW0` (`0xfc0a9000`/`0xfc0a9200`, CamAif logical interface 5/6), `ISP0_AIF3` (`0xf3002380`), `ISP1_AIF6` (`0xf3102200`), or a higher-level `av-cam` / `im.elf` / DMM (`MemMap`) buffer?
   - Is `2016×1134` coming straight from sensor Mode 5 / Mode 7 (`1996×1122` active + padding/dark rows, which we also measured as `2016 px` / `4032 B` hardware line width on `ISP0_AIF3`) or from a DFE/ISP downscale/binning stage?
   - Notice in our `ZVOS` Mode-5 / `Senser` Mode-1 `ISP0_AIF3` tests, `2016×574` is a single field (`2,314,368 B`, sensor counter advancing by 2), whereas `2016×1122` (`4,523,904 B`) is full progressive/deinterleaved. Is your `2016×1134` stream progressive 30p directly from the sensor, or two fields combined?

2. **Hardware `ARW2 cRAW` Compression & Frame Fence:**
   - Is the camera's hardware `cRAW` encoder (`RdcW0` formatter / `Ofmt` or `ARW2` packer) compressing on-the-fly during `XAVC HD 30P`, or are you invoking/repurposing the still `ARW2` cRAW path per frame?
   - What completion/ownership fence do you use so USB never reads a half-written or cancelled frame? (In `av-cam.bin`, we found the `0x63b318ec` waiter ignores cancellation markers and `CamAif::Stop` at `0x637a3c48` times out after 1000 polls even while `busy=1`.)

3. **Why `HD 30P` + USB-Only (SD Disabled)?**
   - Is internal SD recording disabled because of DMM pool contention, `S-Ele Refresh!` (`0x63925d0c` / `PA 0x043d6c7c`) watchdog conflicts, or SD card write bandwidth?
   - How are you transporting the raw stream over USB inside `LD_PRELOAD` (custom bulk endpoint, MTP/PTP command, or UVC hijack), and how do you keep the `.WAV` audio track synced across multi-take captures?

4. **Why Not 24p, 4K (`4896×2760`), Full-Sensor (`6000×3376`), or 3:2 Open Gate (`1920×1280`)?**
   - In `av-cam.bin`, we found that the 23.976 fps movie modes (`0x1f` / `0xb5`) select `compressType=3`, `VDNum=2`, MIPI `0x31`, and DFE resource `0x39`—which has **no** `RdcW0` Aif 5/6 enabled and fails with `SgcParam Not Found` if you force resource `0x2f`. Did you hit that exact wall on 24p/4K modes, and is that why `ExtRec` locks to `XAVC HD 30P`?
   - Have you been able to get `RdcW0` or `ISP0_AIF3` to output `4896×2760`, `6000×3376`, or `1920×1280` 10/12-bit RAW continuously, or is `2016×1134` `cRAW` the practical ceiling for USB / DDR bandwidth?

---

## 2. Image Pipeline (`DFE` / `ISP0` / `CamHead` / `IIF` / `Mwrap`)

1. **`ISP0_AIF3` vs. `ISP0_AIF4` Deadlock, `IIF3 bof=1`, and `S-Ele Refresh!`:**
   - On stock LiveView (`CAMERA_SCN_EE_START_STOP`), we found `ISP0_AIF3` (`CamHead W0`, `0xf3000478` bit 0) and `ISP0_AIF4` (`CAMOUT_V`) are mutually exclusive per frame, and `CamHead 0478[0]=1` alone triggers Core 1's `S-Ele Refresh!` watchdog (`0x63925d0c` when `PA 0x043d6c7c > 10`; bypassing via `PA 0x043bf524 |= 0x00020000` stops the crash).
   - Even with `ARC0/CAS0/DEV0/E00` off, continuous `ISP0_AIF3` hits `IIF3` buffer overflow (`0xf312047c` `bof=1`) mid-frame and stalls `MIF_000`/`CamHead` at `0x00010000`. We also noticed `ISP0_AIF3`'s AIC bus arbiter (`0xf2804114`, `0xf2807064`) sits at `0x00000477` (`pri0=7`, lowest) vs. `0x40000470` (`pri0=0`) on `AIF1`/`AIF5`.
   - **Question:** Did you hit `IIF3 bof=1`, AIC arbiter priority, or `S-Ele Refresh!` when tapping live video? If so, what cleared or prevented the multi-frame stall?

2. **`CamHead` Bypass (`0xf30001c0`) & Sample Bit-Shift:**
   - On `ISP0_AIF3`, `0xf30001c0` has 12 bypass bits (`0x68b4` LiveView vs. `0x7fbc` full RAW bypass), and our observed 16-bit W0 samples carry the 12-bit pixel in `bits 13:2` (black level `~512`). Do you know what the remaining `0x01c0` bits or `0xf3000904` (`bits 9:8`) control, and where the 2-bit shift happens?

3. **`Ofmt_Mwrap` (`0xfc0a7000`), DFE Crossbar (`0xfc0a0150..18c`), and `RdcW0` Shared Regs:**
   - Did you have to reprogram the DFE internal crossbar (`0xfc0a0150..18c`) or `Ofmt_Mwrap` to route live Bayer to DDR, or does a stock movie/LiveView preset already leave a usable path open?
   - Any insight into what `RdcW0` formatter's shared writes to `0xfc0a0500/0504` and `0xfc0a0560/0564` actually do in hardware?

4. **Color / Pipeline Metadata (`ZVP-Tool` CinemaDNG):**
   - When unpacking to 16-bit Linear CinemaDNG, do you read black level, white balance, `SonyToneCurve` / `cRAW` tables, and `yc_bit_depth` (`DEPTH_8/10/12/14`) dynamically from `av-cam` / `ImagerCtrl_IMX284`, or hardcode them per mode?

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

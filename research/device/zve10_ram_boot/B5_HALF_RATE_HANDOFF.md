# B5/B4 exact half-rate — full investigation handoff

**Target firmware:** `.local/dumps/firmware/av-cam.bin` (ZV-E10 v2.03, ORIL base `0x635c6000`, Thumb-2, CXD90057 + IMX284). File offset = VA − `0x635c6000`.
**Symptom:** B5 (`0xb5`, 23.976 Hz / 41.708 ms / 83,416 ticks @ 2 MHz) and B4 (`0xb4`, 29.97 Hz / 33.367 ms / 66,733 ticks) Bayer capture is stalled at **exactly half rate** — B5 83.414 ms (11.988 fps), B4 66.731 ms (14.985 fps), while the DFE/IFMT receiver and sensor advance at the full requested rate.
**Scope:** Offline only. No camera/hardware tests have been run during this pass.

**Bottom line (offline conclusion).** The sensor and DFE/IFMT receiver produce **every** frame at the nominal B5 (41.708 ms) / B4 (33.367 ms) rate; the stall is a **1-bit alternating acceptance gate at the IIF0/ISP0 SGC2/SGC3/HEAD0 request-acknowledgement boundary** (`0xf3120310`/`0xf3120410`/`0xf3000410` stay level-asserted with `0xf3122420=0x7fff3fff` on every other DFE frame). The gate is not any of the previously ruled-out setup/timing registers; it is a two-state buffer-ownership / BOF-token handshake whose state bit lives outside the register windows scanned by existing `dranges` logs. Rank 1 (MIF2/MIF3 two-slot ownership) and Rank 2 (DFE BOF/VIC-code-11 + Mwrap in-flight lock) are the two viable exact mechanisms; Rank 3 (missing SIF0/AIF4 init) is the single-register testable alternative. §6 gives the one minimal hardware probe that identifies the exact bit.

---

## 0. What is settled (do not re-investigate)

- SGC1 toggle, blanking margin, arming while busy, resetting SGC2/SGC3/HEAD0 or MIF2/MIF3/`048c`/`2004`, `d318`/`d31c`/`7040`/`7044` deltas, `b5_windows` ROM mismatch for `0xfc0a7008..702c`, non-overridden IIF0 SGC2/SGC3 fields, `0x6377ec90`/`0x6377f1e4` offset tables, TrsSGC manual start, and static reg-diff scans in `fulldiff` logs.
- Also closed in `.local/out`: ISP0/IIF0 IRQ ack, IIF0 request edge/level, decoder `+2404=1`, IIF0 start 6 / 0x38, individual and combined restoration of IIF0 `0338/0358/033c/034c/035c`, DFE request edge/level (`--dfe-toggle`), stock SyncSeq ext-trig (`--syncseq-stock`), ZPDCTL tail (`--zpdctl`), V/2 (`--v1430`), ISP0 arbiter priority `0xf2804114`, Mwrap reset (`B5_HS3_RESETMWRAP`), IIF0 reset, SGC reset. All stayed at 83.41 ms.

---

## 1. The decisive new observation: a 1-bit acceptance parity with one phase slip

From `.local/out/b5-hs3-shortv-01/log.txt`, `.local/out/b5-hs3-fulldiff-02/log.txt`, `.local/out/b5-hs3-fulldiff-01/log.txt`:

```
HS 0 31278 00000100   0   0     0  00000000
HS 1 31279 800f0100   0 73537   1  a309df70     <- accepted
HS 2 31280 00080107   0     0   0  00000000     <- dropped (pending 0/1/2 + DFE RcvSgc0 active)
HS 3 31278 800f0100 166828 73539 2  ef698430    <- accepted (2 frames after HS1)
HS 4 31280 800f0100 83414 73539  1  4d6e0080    <- accepted (1 frame after HS3)  == PHASE SLIP ==
HS 5 31279 00080107   0     0   0  00000000     <- dropped
HS 6 31280 800f0100 166826 73539 2  5d6dc960    <- accepted
HS 7 31279 00080107   0     0   0  00000000     <- dropped
... parity stays even-accepted / odd-dropped through HS 47
```

State decoding (`research/device/zve10_ram_boot/movie_hs3.h:180`):
- `800f0100` = bit31 AIF3 busy, bits16–19 active (IIF0 SGC2/SGC3, ISP0 HEAD0, DFE RcvSgc0), bit8 downstream write block ran, **no pending bits**.
- `00080107` = bits0/1/2 pending (`0xf3120410`, `0xf3000410`, `0xf3120310` all still 1), bit19 `0xfc0a1210[16]` DFE RcvSgc0 active, bit8 block ran, **no active bits**. IIF0 decoder `0xf3122420` stays `0x7fff3fff` on dropped ticks (from `IIF0_B5_CURRENT_STATUS.md`).

**Interpretation.** Sensor + DFE receiver deliver every frame (B5 41.708 ms, B4 33.367 ms). Downstream IIF0/ISP0 holds the request latches asserted across the dropped frame and does not start. Acceptance is governed by a **two-state (alternating) hardware gate** that normally toggles once per VD/frame, and at HS3→HS4 advanced twice — permanently inverting parity for the rest of the 48-period run. Across all HS logs checked (`shortv-01`, `fulldiff-01/02`, `shortv-2525`, `resetmwrap-2550`, `b5-hs3-01`), accepted = **exactly 24 of 48 periods (50.0%)**; a single consecutive accepted pair `3→4` occurs in `shortv-01` and `fulldiff-02` (different runner builds: 248,476 vs 250,312 bytes), so the double-accept is a rare phase coincidence at HS3→4 rather than a build-specific constant. The gate is **period-independent**, which is why B4 is also exactly 2:1 at its own frame period.

**Coverage gap in existing diff logs.** The `dranges` table in `movie_hs3.h` (1,544 words) never scans `0xf3122000..0xf3123fff` (MIF2/MIF3), `0xfc0a0000..0xfc0a021f` (`0xfc0a0020`), `0xfc0a7000..0xfc0a70ff` (`+0x04`), or `0xf312047c`. `fulldiff-01` (1,269 words) saw `fc0a7040 = 0,3,4,4` and `fc0a7044` advancing every snapshot — Mwrap state/count varies with frames but shows no clean accepted/dropped parity bit. Therefore the parity register(s) in the ranked hypotheses below are **unmeasured**, not ruled out; the probe in §6 targets exactly this blind spot.

---

## 2. Firmware / register facts established in this pass

### 2.1 `0xfc01e008` bit 24 (`0x01000000`) — DFE Top VIC/ISR cause bit 11

- `.local/bionz-x-research/docs/evidence/8105-dfeout-o1a-dfetop-isr-and-status.md` §2, row code `11`: DFE Top ISR `0x6377dc08` (`tbb` table `0x6377dc1c..2b`) dispatches code 11 at `0x6377dd18`; VIC enable bit `0x01000000` (`0xfc01f010`), slot `0xfc01f160`, callback `0x63782498` → `0x63cd84b2`, which reads and W1C-clears **`0xfc0a0020`**.
- ZV-E10 counterpart: `0x63d26d18` enables `0xfc01f160` via `0x637a4454` and returns `0x01000000`; `0x6379e800` is the literal for `0xfc0a0020` (with `0x6379e7dc`=`0xfc0a0014`, `0x6379e824`=`0xfc0a002c` for codes 10/12).
- `0xfc01e008` has no software read/write site except the diagnostic dump `0x639d9e58..ea8` (`0x639d9f1c` literal) — it is a hardware latched IRQ-cause/status bank, **not** the ISR handler itself and **not** a crash fault.
- In `.local/out/b5-hs3-resetmwrap-2550/log.txt`: `D fc01e008 00000000 00000000 01000000 00000000` — set only in snapshot #3 (HS 3, the double-accept boundary). `D total=4 scanned=1544` in that run, the 4 differing registers being `fc0ad310`, `fc0ad318`, `fc0ad31c`, `fc01e008`.

### 2.2 Trigger-register write sites (`0xf3120310`, `0xf3120410`, `0xf3000410`)

No literal pool word equals `0xf3120310` or `0xf3120410` — stock code computes offsets from a base held in the SGC object. Located accessor block **`0x63d0ba..`** and vtable **`0x64587300`** (RTTI `0x645b9f4c/58/64/70`, type-name constructors `0x63775db5/0x63775e71/0x63775f0d/0x63775f2d`):

| Accessor VA | Operation |
|---|---|
| `0x63d0ba1c` | `str.w r1, [r0, 0x400]` (SGC enable) |
| `0x63d0ba22` | `bfi` bit0 of `[r0, 0x408]` |
| `0x63d0ba30` | `str.w r1, [r0, 0x40c]` |
| `0x63d0ba36` | `ldr.w r0, [r0, 0x410] & 1` (pending) |
| `0x63d0ba52` | `ldr.w r0, [r0, 0x410]`, `ubfx #16,1` (active) |
| `0x63d0ba74` | `str.w r1, [r0, 0x410]` (simple request) |
| `0x63d0baf0` | `str.w (r1 | r2<<8 | r3<<16), [r0, 0x410]` (packed per-frame request) |
| `0x63d0ba7a` | stop/reset path: clears `+0x410`, `+0x400`, `148/14c/154/158/15c/15d/160/164/168/169/16a`, then calls vtable `+0x18` |

Vtable slots: `0x64587344`=`0x63d0b921`, `+0x48`=`0x63d0c069`, `+0x4c`=`0x63d0ba7b`, `+0x50`=`0x63d0bfc9`, `+0x54`=`0x63d0ba41`, `+0x58`=`0x63d0ba5d`. The two pending values are passed per frame as `1 + (IIF byte +0xa6 << 8)` (E8155 / `MOVIE_SCHEDULING.md`).

Other sites: `0x63772c1c/24/2c` hold literals `0xf3120300`, `0xf3120400`, `0xf3000400` (core enable init); `0x63b6254c` holds `0xf3000410` in a diagnostic halfword reader; `0x6377815c` clears and `0x6377816c` writes `0xf3120038` (SGC1 core start control). `MOVIE_SCHEDULING.md` documents the EE interrupt submission chain `0x63d08ea0` → `0x63d0887e` → `0x63d08610` → `0x63d0a846` → `0x63da20f6` (writes `0xf3102380` channel 9 then IIF `+0x410`/`+0x310`).

### 2.3 Diagnostic strings and verified callers

| String VA | Text | Verified caller / reference |
|---|---|---|
| `0x63f5c179` | `FW: IIF%d SGC3 act:%d,start:%d,status:%d,hqvq:%08x,hvcyc:%08x,bof:%d` | no direct PC-relative literal; via indirect diagnostic catalog |
| `0x63f64ef7` | `IMG:bof:L%x %x,I%x %x,N%x,F%x %x` | fragment base `0x63f64ef1` (`%x %x\0IMG:bof:...`) referenced at `0x6379b249` |
| `0x63f66f1d` | `IMG:Mwrap%d-%d trnsmode%d state%d %d tcnt%x %x status%d %d` | **`0x637a24c4`** (`ldr r0,[0x637a24d0]; add r0,pc`) inside `Ofmt_Mwrap` dump `0x637a2448` |
| `0x63f67094` | `IMG:Of%d HV%x HVcnt%x %x status%d start%d bof%d enc%d` | **`0x637a2a38`** (`ldr r0,[0x637a2a44]; add r0,pc`) in OutSgc dump |

No literal pool word equals any of the four VAs; a verified PC-relative `LDR` + `ADD` scan (16- and 32-bit forms) yields only the two dump callers above. E8137 documents the central diagnostic formatter `0x63d94494`/`0x639d3e04` where callers pass format operands indirectly (stack word / offset / category), so remaining consumers require runtime operand resolution rather than literal xrefs.

### 2.4 Mwrap / FOPD enable relationship to pending requests

`Ofmt_Mwrap::Activate` `0x6379e610` → `0x637a2598`: writes `0xfc0a0200 = 1<<(4+id)` (`0x10`/`0x20`), `+0x00=1` (id0) or checks/sets `+0x04` (id1). `Deactivate` `0x637a264c` writes `+0x00=0`, polls `+0x4c` bit0 up to 1001×, decrements a start-count byte and clears `0xfc0a0204 = 1<<(4+id)` only when it reaches 0 (E8100 §4.1–4.2). `+0x14` transfer mode, `+0x40/+0x50` states, `+0x44/+0x54` transfer counts, `+0x4c/+0x5c` status; `+0x4` is run counter (`0xfc0a7044`).

ZV-E10's Mwrap register accessors at `0x63d25014..0x63d2505a` (called from `0x637a2448` and `0x637a25a0..25ce`) decode `this+4 = 0xfc0a7000` as: `+0x00` enable (`0x63d25014` writes `r1`), `+0x04` run bit0 (`0x63d25018`), `+0x14` transfer mode `&3` (`0x63d25020`), `+0x3c` status (`0x63d25028`), `+0x40` state `&0xf` (`0x63d2502c`), `+0x44` transfer count `&~0xfe000000` (`0x63d25034`), `+0x4c` status bit0 (`0x63d2503c`), `+0x50` state `&0xf` (`0x63d25044`), `+0x54` transfer count (`0x63d2504c`), `+0x5c` status bit0 (`0x63d25054`). `0x63d2505c` picks `+0x4c` for sub-id 0 or `+0x5c` for sub-id 1; the Deactivate path polls that bit up to 1001× until it reads 0. `0x63d2509c`/`0x63d250aa` write `0xfc0a0200 = r1<<4` / `r1<<5` (bridge enable bit 4/5 per Mwrap instance).
Note: in `.local/out/bayer-mode1-iif-native-start-01/log.txt` stock Mode-1 also has `fc0a7000=1, fc0a7004=0` while `fc0a7044` advances, so sub-channel 1 (`+0x04`) is not itself the parity; the candidate is sub-channel 0's single in-flight lock (`+0x4c` bit0) / BOF retirement, not a sub0↔sub1 alternation.
In `.local/out/b5-hs3-fulldiff-01/log.txt` (`fc0a7040 = 0,3,4,4`; `fc0a704c = 1` at HS1..3), Mwrap sub-channel 0 stays busy across frames and its state alternates 3/4. In `.local/out/b5-hs3-resetmwrap-2550/log.txt`, toggling `0xfc0a7000=0` and `0xfc0ad600=0` (then `1`) **cleared `0xf3120310`/`0xf3120410`/`0xf3000410` pending bits from 1→0 while `m7044==0`**, and cadence stayed 2:1. This shows the DFE Mwrap/FOPD enable gates the downstream SGC request latches, so Mwrap's per-frame state is upstream of the drop.

### 2.5 MIF2/MIF3 mode programming (stock path omitted by runner)

`0x637a86c8` (called from `0x637a876a` / `SetMIFMode`, caller `0x63d2b6ea`) programs MIF2 `0xf3122000` or MIF3 `0xf3123000` from a 20-byte record (`[rec+0x0c..+0x13]`) via five leaf writers:

- `0x63d2a208`: `str.w [base+0x130]`
- `0x63d2a20e`: `str.w [base+0x138]`
- `0x63d2a21a`: `str.w [base+0x148]`
- `0x63d2a214`: `str.w [base+0x144]`
- `0x63d2a220`: `bfi [base+0x160], bit0`
- `0x63d2a22e`: `bfi [base+0x160], bits29:16`

E8128/E8146/E8155 show MIF2/MIF3 active with paired descriptor registers `0xf3122134`/`0xf3123134`, status `0xf3122164`/`0xf3123164`; `bayer_sensor_tables.h:1795..1811` writes `2130/2138/2148/2160×2/2144` and `3130/3138/3148/3160×2/3144` all zero, `0xf3122000=0xf3123000=1`. `IIF0_B5_CURRENT_STATUS.md` states the exact MIF descriptor swap/age scheduler is **not** bit-exact. `movie_hs3.h` `B5_MIFSCAN` samples `{0x2134,0x3134,0x2164,0x3164,0x2004,0x3004,0x2410,0x2420}` but no tagged alternate-descriptor trace has been captured.

---

## 3. Stock init vs runner gaps (from `.local/out/movie-uhd/0xb5/receiver.json`)

`receiver.json` SEG0 = acquire/setup (100 writes), SEG1 = 797 setup writes, SEG2 = 7 start writes (`0xfc0ad610=1`, `0xfc0a1410=1`, `0xfc0a1310=1`, `0xfc0a1210=1`, `0xfc0982a0=0`, `0xfc098280=3`, `0xfc099110=1`). SEG2 is **bit-exactly** `b5_submit_upstream()` with `B5_ZPDCTL_TRIG` enabled (and `--zpdctl` gave 0/100 consecutive captures, so this is not the gate).

SEG0/SEG1 writes **absent** from `b5_single()` (`movie_aif3.h`):

| Register | Stock B5 value(s) | Meaning / note |
|---|---|---|
| `0xfc0a301c` | `1` (immediately after `0xfc0a3008=0` in E8146 acquire) | SIF0 enable/route gate; stock writer is `0x6379df30` (`str r1, [r0+8+0xa301c]` with `r0=0xfc000000`, literal `0xa301c` at `0x6379df3c`); runner writes `0xfc0a3008=0x100;0` but never `+0x1c` |
| `0xfc0ac000` | `4`, `2` then `0x40`, `0x20` (bracketed by `0xfc0a0000 |= 0x80/0x1000/0x2000`) | AIF4 domain pulses; constructor selecting this base is `0x637a3c1e` (literal `0x637a3c3c`) |
| `0xfc0a5004` | `1→0` ×3, bracketing `0xfc0b3000..` shuffle LUT | clock/reset pulse for LUT (76 writes are in `b5_windows`) |
| `0xfc0a0000` | `0x40`,`0x20`,`0x100`,`0x80`,`0x1000`,`0x2000`,`0x10`,`0x8` | runner only sets `BIT(3)=8` plus phase-1/4 enables |
| `0xfc098000` / `0xfc098008` / `0xfc098908` | `0x40`,`0x20` / `0x10` / `0x20000` | DFE timer gates |
| `0xfc099100` | `1` | DFE aux timer enable |
| `0xfc0a1208` / `0xfc0a1304/08/0c` / `0xfc0a146c` / `0xfc0a13dc` | `0` / `0,0,3` / `0` / `0` | IFMT/ZpdPre clear-before-enable |
| `0xf3120074` | `0xff000300` (E8128 M-mode) | IIF0 control/status |
| `0xf3120038` | `0x101` / `0x10101` (E8128, `SENSOR_PIPELINE.md`) | SGC1 core start control (`0x6377815c/6c`) |
| `0xf3122000/3000 +0x130/138/144/148/160` | `0x637a86c8` (`SetMIFMode`) | MIF2/MIF3 mode programming, omitted by runner |

`0xfc0800f4` stock `0x2dd266` was tested (`--syncseq-stock`) with no effect; runner's `76488` works.

---

## 4. `b5_spi_2` commit override — not the cause

`research/device/zve10_ram_boot/senser_bayer_runner.c:1760..1762`: `if (b5_frame_requested) commit[5]=commit[11]=IMX284_LINK_MODE_STREAM_LATCH;` (`= 3`, `imx284_sensor.h:331`), i.e. two bytes of the final frame-triggered `0x0832` stream-latch SPI upload change `0 → 3`; matches native `0x637abea4` (link mode 3 + setting `0xff`, `SENSOR_PIPELINE.md §13`). This commits the SLVS-EC link into streaming (`0xfc0f00b0 = 0x0000000f` in all logs) so the sensor emits full-rate frames — proven by the receiver counter advancing twice per 83.41 ms DMA interval (B5) and twice per 66.73 ms interval (B4). Therefore it **cannot** be the 2:1 downstream drop.

---

## 5. Ranked hypotheses (all must explain HS3→HS4 and B4)

### Rank 1 — MIF2/MIF3 two-slot descriptor/ownership ping-pong: one slot is never released/armed
**Mechanism.** IIF0/ISP0 SGC2/SGC3/HEAD0 consume frames through two independent MIF banks (MIF2 `0xf3122000`, MIF3 `0xf3123000`) with paired descriptors `0xf3122134`/`0xf3123134`, status `0xf3122164`/`0xf3123164`, descriptor ownership `0xf3122004`/`0xf3123004`, and mode fields `+0x130/138/144/148/160` programmed by `0x637a86c8`. Stock software re-arms/releases the alternate slot per frame; the runner never calls `SetMIFMode` and leaves MIF config at boot/zero (`bayer_sensor_tables.h:1795..1811`). Hardware alternates between a live descriptor (frame accepted) and a stale/unowned slot (requests `0xf3120310/0410/0xf3000410` stay level-asserted, frame dropped). A one-time early release/age wrap at HS3 lets both consecutive slots be accepted (`HS 3→4`, 83414 ticks), flipping parity to even-success for the remaining 44 samples.
**Why B4 too:** the same two-slot MIF ownership policy runs at 29.97 Hz, so B4 is 66.731 ms (2 × 33.367 ms).
**Supporting evidence:** E8128 (`MIF ownership routing`, `descriptor registers 2134/3134 remain one-word base/selector sites`), E8146/E8155 (`MIF2/MIF3 active while IIF2/IIF3 advance`), `IIF0_B5_CURRENT_STATUS.md` (`exact MIF2/MIF3 descriptor swap scheduler still not known`), `iif0-mifbuf-passive-check/log.txt` (64-sample gate transition trace), `movie_hs3.h` `B5_MIFSCAN`.
**Discriminating prediction:** `0xf3122134/3134`, `0xf3122164/3164`, `0xf3122004/3004` differ between accepted and dropped VDs with a strict 1-frame alternation, while `0xfc0a0020`/`0xfc01e008[24]` do **not** correlate.

### Rank 2 — DFE BOF / VIC-code-11 token (`0xfc0a0020`, `0xfc01e008[24]`) + Mwrap in-flight lock is only re-armed every other frame
**Mechanism.** The per-frame token from DFE Top to downstream is the BOF/OutSgc event: `IMG:bof:L...` (`0x63f64ef7`), `IMG:Of%d ... bof%d enc%d` (`0x63f67094`), `IMG:Mwrap%d-%d ...` (`0x63f66f1d`), `FW: IIF%d SGC3 ... bof:%d` (`0x63f5c179`) all carry BOF. VIC code 11 (`0xfc01f160`, cause bit `0xfc01e008[24]`) W1C-clears `0xfc0a0020` via `0x63782498` → `0x63cd84b2`. `Ofmt_Mwrap` Activate/Deactivate (`0x637a2598`/`0x637a264c`) holds a per-instance start counter and polls `+0x4c bit0` until the in-flight transfer retires; since the runner never issues the stock Activate/Deactivate pair (`0xfc0a0200=0x10`, `0xfc0a7000`/`+0x04` counter, `+0x4c` poll), the single in-flight Mwrap lock alternately blocks and admits frames. Resetting `0xfc0a7000`/`0xfc0ad600` cleared the downstream request latches (`resetmwrap-2550`), directly linking Mwrap state to SGC2/SGC3/HEAD0 acceptance. `0xfc01e008[24]` set **only** at HS3 (the double-accept boundary) marks the one frame where the token fired twice before the parity flip.
**Why B4 too:** B4 uses the same Mwrap channel/script schema (`8100` §5.2, `bayer_sensor_tables.h`), so its in-flight lock is also 2 frames.
**Discriminating prediction:** `0xfc0a0020` / `0xfc01e008[24]` / `0xfc0a7004` / `0xfc0a7040` alternate in lockstep with acceptance, while `0xf3122134/3134` and `0xf3122164/3164` stay constant.

### Rank 3 — Missing stock SIF0/AIF4 init (`0xfc0a301c=1`, `0xfc0ac000`, `0xf3120074`, `0xf3120038`, `SetMIFMode`) leaves only one of the two VD/field phases routed to IIF0
**Mechanism.** `receiver.json` SEG0/SEG1 and E8146 show `0xfc0a3008=0 → 0xfc0a301c=1` as the first acquire step, followed by AIF4 pulses `0xfc0ac000 = 4,2,0x40,0x20` gated by `0xfc0a0000` bits 7/12/13, plus `0xfc0a5004` pulses and IIF0 `0xf3120074=0xff000300`, `0xf3120038=0x101`. `b5_single()` writes none of these. If only one of the two internal field/VD phases is enabled into the downstream SGCs, every other frame is unrouted regardless of sensor rate; a slow phase drift lets two successive frames hit the live phase (`HS 3→4`).
**Why B4 too:** the same omitted init is used in the B4 profile.
**Discriminating prediction:** writing only `0xfc0a301c = 1` (or the AIF4 pulse quartet) during a dropped VD immediately restores a single-period 83414-tick (B5) / 66733-tick (B4) DMA start.

---

## 6. ONE minimal hardware probe (discriminates all three)

**Setup.** Use the existing capture-only B5 HS3 runner (`test_bayer_senser.py --mode b5-burst --hs3`, `movie_hs3.h` `hs_capture`) with no USB traffic, two independent DMM slots, and **one** added hook at the downstream issue sample (`movie_hs3.h:173..181`). No other code changes.

**Read (every HS period, 8 periods is enough).** A single 12-word snapshot vector at each issue sample, tagged with the existing `state` word and `dt`:
```
MIF2/3 descriptor/status/ownership: 0xf3122134 0xf3123134 0xf3122164 0xf3123164 0xf3122004 0xf3123004
BOF/Mwrap/VIC cause:                0xfc0a0020 0xfc01e008 0xfc0a7004 0xfc0a7040 0xf312047c 0xf3122420
```

**Single intervention (after the first dropped VD, e.g. HS 2 with `state=00080107`, while `0xf3120310/0410/0xf3000410` are still pending).** Write exactly one register:
```
w32(0xfc0a301cU, 1U); dsb();
```
then continue the normal 48-period loop with **no other changes**.

**Decision table (readout on the next 6 VDs):**
| Outcome | Conclusion |
|---|---|
| Next VD accepted and `dt` collapses from 166,828 to **83,414 ticks** and stays there | **Rank 3 confirmed**: missing stock SIF0 `0xfc0a301c` gate. Complete the remaining SEG0/SEG1 init gaps (§3) to verify full-rate stability, then check B4. |
| No cadence change; MIF2/3 descriptor/status/ownership words alternate strictly on accepted vs dropped VDs; BOF/VIC words do not | **Rank 1 confirmed**: 2-slot MIF buffer ownership. Next single-register confirmation is re-arming `0xf3122134`/`0xf3123134` from the accepted-slot value on the dropped VD. |
| No cadence change; MIF2/3 words constant across parity, while `0xfc0a0020`, `0xfc01e008[24]`, `0xfc0a7004` or `0xfc0a7040` alternate with acceptance | **Rank 2 confirmed**: BOF/VIC-code-11 + Mwrap in-flight lock; test the stock Mwrap Activate/Deactivate counter pair `0xfc0a0200=0x10` / `0xfc0a7000=1` / `+0x4c` poll. |
| All vectors identical on accepted vs dropped VDs | Gate is internal to IIF0/ISP0 SGC arbitration (`0x63d0ba..` accessors / `0xf312047c` BOF); escalate to tagged alternate MIF descriptors + `0x0314/0414` edge-phase latch trace. |

This is one hardware session, one single-register write, and 48 already-logged periods of readout.

---

## 7. Direct answers to the five open threads

1. **Trigger sites for `0xf3120310`/`0xf3120410`/`0xf3000410`:** stock per-frame requests go through the SGC-object virtual accessor block `0x63d0ba..` (vtable `0x64587300`): `0x63d0ba74` (simple `+0x410` write), `0x63d0baf0` (packed `r1 | r2<<8 | r3<<16` → `+0x410`), `0x63d0ba36`/`0x63d0ba52` (bit0 pending / bit16 active), `0x63d0ba1c` (`+0x400` enable), `0x63d0ba7a` (stop/reset). Core enable init literals at `0x63772c1c/24/2c`; `0xf3000410` halfword dump at `0x63b6254c`; EE dispatcher `0x63d08ea0` → `0x63d0887e` → `0x63d08610` → `0x63d0a846` → `0x63da20f6`. No literal pool contains `0xf3120310` or `0xf3120410` because the base lives in the object.
2. **Stock init vs runner gaps:** see §3 — the load-bearing omissions are `0xfc0a301c=1`, `0xfc0ac000 = 4,2,0x40,0x20`, `0xfc0a5004` pulses, `0xfc0a0000` extra enable bits, `0xfc098000/8008/8908`, `0xfc099100`, `0xf3120074`, `0xf3120038`, and `SetMIFMode` (`0x637a86c8` → `0x63d2a208..236`). SEG2 start sequence is already bit-exact.
3. **Diagnostic string xrefs:** `0x63f5c179` (`FW: IIF%d SGC3 act...`), `0x63f64ef7` (`IMG:bof:L...`), `0x63f66f1d` (`IMG:Mwrap...`), `0x63f67094` (`IMG:Of...`) — exact VAs and verified callers `0x637a24c4` (Mwrap dump `0x637a2448`) and `0x637a2a38` (Of dump), plus fragment `0x63f64ef1` at `0x6379b249`. Others are catalog-offset/indirect via `0x63d94494`/`0x639d3e04` (E8137), not literal VAs.
4. **`0xfc01e008` bit 24:** DFE Top VIC/ISR cause bit for code 11 — slot `0xfc01f160`, enable bit `0x01000000` (`0x63d26d18` → `0x637a4454`, ISR `0x6377dd18`), callback `0x63782498` → `0x63cd84b2` W1C-clears `0xfc0a0020` (E8105). Only software access is the diagnostic dump `0x639d9e58..ea8`; in `resetmwrap-2550` it is set exactly at HS3 (double-accept boundary).
5. **Per-frame handshake/parity/mode register:** top candidates are MIF2/MIF3 descriptor/status/ownership (`0xf3122134/3134`, `0xf3122164/3164`, `0xf3122004/3004`, `+0x130/138/144/148/160` via `0x637a86c8`) and the BOF/Mwrap token (`0xfc0a0020`, `0xfc01e008[24]`, `0xfc0a7004`, `0xf312047c`). `0xfc0a1508[0]` / `0xfc0a1510` TrsSGC sync mode is clear and route-ineligible (already ruled out). `0xfc0ad318/31c`, `0xfc0a7040/44` deltas were scanned and are not the cause.
6. **`b5_spi_2` commit override relevance:** sets `0x0832` stream latch `0→3` at bytes 5 and 11 of the frame-sync SPI upload (`senser_bayer_runner.c:1762`, `imx284_sensor.h:331`); required for SLVS-EC lock and full-rate sensor stream, therefore exonerated as the 2:1 downstream gate.

---

## 8. Key file index

- Firmware: `.local/dumps/firmware/av-cam.bin` (base `0x635c6000`).
- Runner / headers: `research/device/zve10_ram_boot/movie_aif3.h`, `movie_hs3.h`, `cxd90057_pipeline.h`, `cxd90057_hw.h`, `bayer_sensor_tables.h`, `imx284_sensor.h`, `senser_bayer_runner.c`, `test_bayer_senser.py`.
- Prior conclusions: `B5_UHD.md`, `MOVIE_SCHEDULING.md`, `IIF0_B5_CURRENT_STATUS.md`, `BAYER_HANDOFF.md`, `SENSOR_PIPELINE.md`.
- Evidence: `.local/bionz-x-research/docs/evidence/8100-...`, `8105-...`, `8128-...`, `8137-...`, `8143-...`, `8146-...`, `8155-...`.
- Hardware logs: `.local/out/movie-uhd/0xb5/receiver.json`, `.local/out/b5-hs3-shortv-01/log.txt`, `b5-hs3-fulldiff-01/02/log.txt`, `b5-hs3-resetmwrap-2550/log.txt`, `.local/out/iif0-mifbuf-passive-check/log.txt`.

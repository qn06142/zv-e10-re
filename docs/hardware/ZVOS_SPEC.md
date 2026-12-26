# ZV-E10 Bare-Metal OS Specification (`ZVOS v0.1`)

This specification defines the architecture, memory map, boot ABI, and mode-switching contract for our bare-metal C OS on the Sony ZV-E10 (`CXD900x0`, ARMv7 Cortex-A5).

Items marked **[Verified]** are implemented and hardware-tested; items marked **[Planned]** are the next OS layers to build.

---

## 1. Design Principles

1. **Minimal custom core, borrowed generic libraries:** Keep the hardware-specific core small (~500 lines of C + startup assembly) and borrow single-purpose, zero-OS C libraries (**ChaN's `FatFs`** for SD FAT32/exFAT, optional **FreeRTOS** ARMv7-A port when 4K capture + SD write concurrency is needed, optional **TinyUSB** for USB streaming).
2. **Clean Linux exit:** `boot.ko` flushes and remounts RW filesystems read-only before stopping CPUs 1–3 and disabling IRQs/FIQs.
3. **Deterministic hardware ownership:** `crt0.S` quiesces non-display IRQs/timers/DMA and installs a self-owned 16 KiB ARMv7 L1 MMU table + `VBAR` vector table before entering C.
4. **Clean mode isolation:** Modes (Bad Apple, Fire, 4K Bayer RAW Recorder, Diagnostics) implement a single `os_mode` lifecycle (`enter` / `tick` / `exit`) with automatic scratch-memory reclamation on exit.

---

## 2. Boot & Loader ABI (`boot.ko` → `crt0.S`)

- **Trigger [Verified]:** `launcher.c` loads `/log/zve10-ram-boot/boot.ko` into `READY` and writes `GO` to its sysfs command parameter.
- **Shutdown sequence [Verified]:** `boot_worker()` runs `sys_sync()` → `do_emergency_remount(NULL)` → `sys_sync()` → `kernel_restart_prepare(NULL)` → `machine_shutdown()`, disables IRQ/FIQ on CPU0, refreshes the 500 ms watchdog, and enters `os_runtime.S` → `rtos.bin`.
- **Image format [Verified]:** 32-byte `ZVRT` header + CRC32-checked payload up to **1 MiB** (`ZVRT_MAX_IMAGE_BYTES = 1024 * 1024`).
- **Optional clip staging [Verified]:** `/log/zve10-ram-boot/clip.bin` up to **16 MiB** (`ZVRT_CLIP_MAX_BYTES`), staged via `vmalloc` and passed in the 48-byte `zvrt_handoff` struct.
- **Arena allocation:** Currently `ZVRT_ARENA_ORDER = 4` (64 KiB) **[Verified]**; **[Planned]** trim to `ZVRT_ARENA_ORDER = 2` (16 KiB L1 table only, copying `zvrt_handoff` into `.bss`/`.data`) to avoid `order:4` buddy allocation failures after extended Linux uptime.

---

## 3. Memory Map (`1 GiB DDR0` + `MMIO`)

`crt0.S` maps all `1 GiB` of `DDR0` (`PA 0x00000000..0x3fffffff`) both `1:1` (`0x000..0x3ff`) and at Sony's `+0x60000000` alias (`0x600..0x9ff`), plus Device MMIO (`0xf0000000..0xffffffff`, `0x00000406`). Linux `TTBR0` entries (`0x5f0..0x5ff` and `0xa00..0xeff`) are only borrowed during early relocation and wiped before `rtos_main()`.

| Virtual Range | Physical Range | Size | Cache Attr | Owner / Purpose | Status |
| --- | --- | --- | --- | --- | --- |
| `0x81000000..0x81ffffff` | `0x21000000..0x21ffffff` | 16 MiB | WBWA (`0x1140e`) | OS image (`.text/.rodata/.data/.bss`) + stacks (`sp` top `0x82000000`) | **[Verified]** |
| `0x84000000..0x84ffffff` | `0x24000000..0x24ffffff` | 16 MiB | WBWA (`0x1140e`) | Staged `clip.bin` (`ZVRT_CLIP_ADDR`) | **[Verified]** |
| `0x85000000..0x851fffff` | `0x25000000..0x251fffff` | 2 MiB | Non-Cacheable (`0x11402`) | `OSD0` uncached double-buffered framebuffers (`ZVRT_DISPLAY_PA`) | **[Verified]** |
| `0x85200000..0x85ffffff` | `0x25200000..0x25ffffff` | 14 MiB | Non-Cacheable (`0x11402`) | DMA descriptor & uncached I/O ringbuffer pool | **[Planned]** |
| `0x86000000..0x94ffffff` | `0x26000000..0x34ffffff` | 240 MiB | WBWA (`0x1140e`) | Cacheable mode scratch (`zvrt_mode_alloc`) | **[Implemented]** |
| `0x95000000..0x97ffffff` | `0x35000000..0x37ffffff` | 48 MiB | Normal NC (`0x11402`) | Dedicated still Bayer RAW DMA buffer | **[Implemented]** |
| `0xf0000000..0xffffffff` | `0xf0000000..0xffffffff` | 256 MiB | Shared Device (`0x406`) | SoC MMIO (`VPH`, `GIC`, `PL310`, `XDMAC`, `DMA330`, `GPIO`, `TIMER`) | **[Verified]** |

*(Note: `0x643eb19c` AIF mode table and `0x6441b27c` / `0x644194d8` OSD0 slots are read once during `zvrt_display_init()`.)*

---

## 4. Platform Quiesce & Fault Handling

- **`quiesce_platform` [Verified]:** Disables `GICC` (`0xf8000100`), `GICD` (`0xf8001000`, masks/clears 256 IRQs), local timer (`0xf8000608`), `XDMAC0/1` (`+0x18`), `DMA330` (`0xf0030020/2c` + `DMAKILL` on active threads/manager), and Output 1 (`0xf3440184`, `0xf3446000`).
- **Exception vectors (`VBAR`) [Verified]:** 8-entry ARMv7 vector table at `_vectors` reporting fault codes `1..10` via `zvrt_report_error(code)` on `LED_GPIO` (`0xf2910000`).
- **GIC IRQ dispatch [Planned]:** `zvrt_irq_register(uint32_t irq, zvrt_irq_fn fn, void *ctx)` + clean `GICC_IAR` / `GICC_EOIR` dispatch in `_vectors` IRQ stub.

---

## 5. Resident OS Services & Mode Interface

### 5.1 Display & UI Console
- **Scanout [Verified]:** `OSD0` at `640×480 RGBA4444` (`1,280`-byte pitch), 50 Hz VSYNC-locked double-buffering (`zvrt_display_init`, `zvrt_display_flip`, `zvrt_display_wait`).
- **Overlay font [Planned]:** Minimal 8×8 bitmap console (`zvrt_draw_text`) rendering mode menus, FPS/drop counters, and fault messages directly into the back buffer.

### 5.2 Input service

The shell calls `zvrt_poll_keys()` once per rendered frame. It returns the debounced `held`, `pressed` and `released` bitmasks. Two agreeing ADC conversions establish a ladder sample. Two successive matching polls commit a button transition. Invalid readings and conversion timeouts preserve the last held state and interrupt the debounce sequence.

Live `rtos_key_probe.c` hardware probing on the ZV-E10 established the actual direct SoC ADC/GPIO mappings (which differ from the older `Backup unit 0x01120000` / `B0` table):

| Control | ZVOS Key | Hardware Path & Observed Values |
| --- | --- | --- |
| OK (Center) | `ZVRT_KEY_OK` | `ADC1 B3` (`0xf2407020`, idle `0x3FF`), `0x000–0x05B` (`0x000`) |
| Left | `ZVRT_KEY_LEFT` | `ADC1 B3`, `0x05C–0x111` (`~0x0D4`) |
| Up | `ZVRT_KEY_UP` | `ADC1 B3`, `0x112–0x1B7` (`~0x15F`) |
| Down | `ZVRT_KEY_DOWN` | `ADC1 B3`, `0x1B8–0x257` (`~0x1FA`) |
| Right | `ZVRT_KEY_RIGHT` | `ADC1 B3`, `0x258–0x304` (`~0x2AD`) |
| C1 | `ZVRT_KEY_C1` | `ADC0 A4` (`0xf2406024`, idle `0x000`), `0x080–0x150` (`~0x0D9`) |
| Fn | `ZVRT_KEY_FN` | `ADC0 A4`, `0x180–0x238` (`~0x201`) |
| Menu | `ZVRT_KEY_MENU` | `ADC0 A4`, `0x239–0x2C0` (`~0x26D`) |
| Zoom Lever | — | `ADC0 A5` (`0xf2406028`, `0x3FF` vs `0x000`) |
| Mode (Top) | `ZVRT_KEY_MODE` | `GPIO G00` (`0xf2910010`), `0x00000400` |
| Rear Control Dial | `rear_delta` | `GPIO G00`, `0x00000004` + quadrature bits `0x1`/`0x2` (`g00 & 3U`) |
| Movie REC, Playback, Delete/Trash, Control Wheel ring | `ZVRT_KEY_REC`, `ZVRT_KEY_PLAY`, `ZVRT_KEY_DELETE`, `top_delta` | `FRONT(CA)` via UIPC `0x00280132` (not on `GPIO(0..23)` or `ADC0/1`) |

The runtime polls `ADC0 A4`, `ADC1 B3`, and `GPIO G00` (`0x400` for `ZVRT_KEY_MODE`, `g00 & 3U` for `rear_delta`) with a 50-tick (`>300` ADC cycles) conversion settle wait per `adc.c`. `os_shell.c` uses `MENU` (or `DELETE`) to exit Fire and Bad Apple!! modes. [Extracted name and source records](data/sony-key-names.json)

For `FRONT(CA)` (`Movie REC`, `Playback`, `Delete/Trash`, `Control Wheel rotary ring`), stock `input.ko` queries UIPC endpoint `0x00280132` (`kbd_timer_hndlr`). In `av-cam.bin`, the endpoint callback at `0x63a95dd4` (file `0x4cfdd4`) calls `0x63dd134e` (`0x80b34e`), `0x63dd08ae` (`0x80a8ae`), and `0x63dd1292` (`0x80b292`), which copy the state from the `g_front_state` snapshot (`0x4d7f30`). That snapshot is updated via UIPC `0x002804b6` (`0x4d8ba8` ← `0x1a31fc` ← `0x1a329c` 128-byte `0x30`-prefixed CRC16 packet over `0x00150300`). The direct bare-metal transport for `FRONT(CA)` after takeover remains to be wired up.

### 5.3 Mode Lifecycle (`struct os_mode`) **[Planned]**
```c
struct os_mode {
    const char *name;
    int  (*enter)(const struct zvrt_handoff *handoff); /* allocate mode memory, arm peripherals */
    int  (*tick)(uint32_t keys_pressed, uint16_t *fb); /* step 1 VSYNC frame; return 0=stay, 1=exit */
    void (*exit)(void);                                /* stop capture/DMA/IRQs, flush SD */
};
```
On every `switch_mode(next)` transition:
1. Call `current->exit()` (drain capture DMA, mask mode IRQs, flush/close open SD files).
2. Reset the 240 MiB mode scratch arena and 14 MiB uncached DMA pool with `zvrt_mode_reset()` and `zvrt_dma_reset()`.
3. Call `next->enter(handoff)` and resume the 50 Hz `tick()` loop.

---

## 6. External Library Integration Plan **[Planned]**

| Subsystem | Choice | Glue Required |
| --- | --- | --- |
| SD card filesystem | **ChaN's `FatFs`** (`ff.c` / `ff.h`) | ~100-line `disk_initialize` / `disk_read` / `disk_write` over ZV-E10 SDHCI |
| Preemptive tasks *(when needed for 4K RAW)* | **FreeRTOS** (ARMv7-A GIC port) | `vApplicationIRQHandler` wired to `GICC`, tick wired to `LOCAL_TMR` (`0xf8000600`) |
| Bare-metal USB streaming *(optional)* | **TinyUSB** | ZV-E10 USB controller DCD driver |

## Mode 5 AIF3 RAW to RAM

**Implemented and ARM-emulated. On-camera ZVOS validation pending.** The hardware reference is the standalone Senser Mode 1 run in `.local/out/sa-live-05`. The 300-frame result at 29.97 fps applies to that reference. The ZVOS port adds a CPU copy for each frame and uses a different DMA allocation.

Select **5. AIF3 RAW to RAM** with OK. Press OK again to start. The screen stays on the instructions while the capture loop owns the CPU. The LED toggles every 16 transfers. Hold DELETE to stop and review the last copied frame. Press DELETE again to leave and release the mode's RAM. Frame count and longest copy time appear in hexadecimal. Each timer tick is 0.5 microseconds.

The driver uses the resident DFE mailbox, IMX284 Mode 1 sequences, Mwrap, IIF0, CamHead W0 and ISP0 AIF3. It makes no DMM or Linux calls and does not use RDCW0. The existing boot handoff and DFE firmware are still prerequisites. Independent cold initialization has not been demonstrated.

- Four non-cacheable DMA slots occupy 9,257,472 bytes followed by a 4 KiB guard. The writer receives physical DDR0 addresses from the ZVOS DMA arena.
- The output window spans 2016 × 574 pixels including padding. Each little-endian 16-bit word carries the observed sample in bits 13 through 2. The CPU copies all 2,314,368 bytes unchanged into a rolling 16-frame cacheable history (37,029,888 bytes). No SD or USB sink is attached.
- Four warmup transfers select the valid field. Path08 allows up to four additional blank fields before the first accepted image. Once capture begins the sensor counter must advance by two and the IFMT counter by one per frame, modulo 256. A blank field, duplicate sample grid, wrong DMA cursor, stalled transfer or discontinuity ends capture. A repeated grid is a heuristic. The driver retains the last accepted image for diagnosis.
- The original Live Bayer RAW and Bayer Probe entries remain separate. Mode 5 refuses already active hardware. The pipeline shuts down before the shell resets the allocators. Failure to stop AIF3 escalates to the runtime fault handler.

Mode 5 waits up to 50 ms for an idle path. On `PIPELINE BUSY` it displays the final sample used by the check. Earlier builds returned before filling the diagnostic buffer and displayed zeros. The first row shows SGC0 and its request/running bits masked by `0x10001`. SGC2 and SGC3 show enable and request words. AIF3 shows control and status. `ISP0 BUSY` is a separate check after sensor start and adds the CamHead and routing words.

ZVOS polls SyncSeq with local completion enabled and GIC interrupt 132 disabled. The Linux runner retains its existing masking strategy. The `SEQ I/T` row counts completed bursts and timeouts in hexadecimal. The first four bursts wake the sensor, the next two prepare Mode 1 and the seventh commits streaming.

The path01 camera test reached `FRAME TIMEOUT` with zero accepted frames. This confirms the sensor clock, SLVS lock and window checks passed on that run. The counter excludes warmup, so it cannot distinguish a stall before the first transfer from a stall during warmup.

Path02 issues the initial CamHead, SGC3, SGC2 and IFMT requests together as in the Senser runner. A falling AIF3 RUN edge triggers cursor and buffer checks even if the completion interrupt was missed. Error interrupts still stop capture. The following display values are hexadecimal and sampled before writer shutdown.

| Row | Meaning |
| --- | --- |
| ARM/DONE | IFMT request attempts and observed AIF3 RUN falling edges, including warmup |
| SEEN/NOW | Bitwise union of sampled states and last sampled state. Bits 0 through 5 represent receiver, link, FOPD at 0xfc0ad610, SGC2, SGC3 and CamHead requests. Bits 16 through 21 represent the corresponding running flags. Bit 6 represents AIF3 RUN. |
| AIF3 C/S | Writer control and status |
| IRQ/CUR | Accumulated ISP0 interrupt bits and physical DMA cursor |
| FIFO/MW | Writer register at +8 and 0xfc0a7044 |
| SNS/IFMT | Each word combines the initial frame count in the upper half and the final count in the lower half. Counters wrap at 256. |
| SLVS/ERR | Port 0 lane lock and error register |
| HEAD/END | First and last words in the expected slot. FFFFFFFF is the untouched marker. |

Path02 and Path03 both showed 12 requests, zero falling edges, `SEEN=0007003F` and unchanged DMA markers. Path03 found SGC1 already enabled with start status `00010101`, divider 8, IIF and ISP clocks `3F/7FCD` and sync routes `101/10101`. These match sa-live-05. The last Mwrap count alone cannot establish whether any data passed during a request.

Path04 adds a 20 ms delay before checking for a sensor frame change. On a stream error, PEAK/BOF shows the maximum observed Mwrap counter and accumulated link BOF bits. CORE/BRG shows DFE core and bridge enables, with reference values `172/11`. MIF 2/3 shows both bank controls. DIFF/S1 shows a mismatch mask indexed from bit zero in the order of the expected register table in `raw_stream_snapshot`, then SGC1 start status. ADDR/VAL identifies the first mismatch. The reference combines working standalone and stock Mode 1 observations. A difference alone does not establish causality.

Path04 reached Mwrap peak `4AA98` (508 × 602), BOF 0, core/bridge `172/11` and MIF controls `1/1`. It observed no IIF0 RUN pulse or AIF3 transfer. Only comparison bit 1 differed. Register `F3120010` read 2 versus 1 in stock preview.

Path05 tests the set/clear hypothesis after the writer idle check. PRE/MID and POST/END pack the low 16 bits of `F3120010` above those of `F3120014`. If both initially read 2, the probe writes 1 to +10. If both then read 3, it writes 2 to +14. The expected sequence is `00020002 → 00030003 → 00010001`. A failed probe reports IIF GATE CHECK before DMA. END is sampled before restoring the two bits. This hypothesis still requires hardware verification.

Path05 confirmed the IIF pair changed from 2 to 3 to 1 and stayed at 1. All 23 comparisons matched, but IIF0 still did not run. The fresh Senser capture `.local/out/sa-zvos-ref01` verified 300 frames at 29.9725 fps and recorded zero in both +10/+14 pairs at IIF0 and ISP0 after the last transfer drained. Stock preview's value of 1 was the wrong reference for this test.

Path06 tests whether the same zero state is needed before arm. I/P PRE and I/P POST show IIF0 on the left and ISP0 on the right, each packed as above. The driver retries the clear after the idle check only when the two aliases agree and only known bits are set. SYNC GATE CHECK stops capture if either readback remains nonzero. The mismatch mask now covers 32 words.

Path06 showed both pairs already zero. The timeout comparison differed at `F3120040` only, with `02000007` versus `02000006`. The DMA cursor matched ref01's last address and both markers were untouched.

Path07 samples 96 words in the same order immediately before the first paired request in both runtimes. The Senser logs in `.local/out/sa-zvos-ref02` (294 transfers before a stall, clean shutdown) and `sa-zvos-ref03` (300 verified frames at 29.9725 fps) agree on 95 words. The display excludes the variable IIF3 BOF word at `F312047C`. CUR A/B and I40 A/B show the DMA cursor and `F3120040` before the first request and after the capture loop. DIFF/PG shows the comparison count of differing words and the current page in hex. Each RG row lists address, Senser value and ZVOS value. RIGHT cycles through six differences per page. These are observations only. The driver does not copy the reference into hardware.

Path07 on ZVOS reported two preflight differences. IIF0 `F3120040` read `02000007` versus `02000006` and CRG0 `F2A00020` read `10110111` versus `90110111`. The cursor stayed at the previous Senser end address. Path08 adds a barrier, readback and one conditional retry between the existing bit 31 and bit 28 ComboPHY writes. It leaves IIF0 +40 untouched. Neither difference has been proven causal.

Path08 matched CRG0 but stalled at the same point. IIF0 +40 stayed at `02000007`. The `zvos-i40` Senser experiment briefly set the low bit on the idle input path before the first request. In runs `zvos-i40-03` and `zvos-i40-04` the bit cleared by the first poll. The former stopped on a blank field after a 30.49 ms copy, the latter accepted 32 frames. The experiment does not establish what clears the bit or whether it causes the ZVOS stall.

Path09 compares 143 of 144 preflight words, with the extra 48 from `zvos-i40-02`. It tries clearing bit 0 only on an exact `02000007` match, then restores it after idle if the register still reads `02000006`. I40/EDGE shows the original word and a hex trace. From right to left the digits record the first poll, nonzero Mwrap count, IIF2 or IIF3 RUN and AIF3 RUN. Zero means unseen, 1 means the bit was clear and 2 means set. I40 A/B gives the post-write and end-of-stream readings before restoration.

### Testing Mode 5 in Senser

With the camera in USB Mass Storage and preview stopped, use a fresh output directory for each test.

```powershell
uv run research/device/zve10_ram_boot/test_bayer_senser.py --mode zvos-sim --out .local/out/zvos-sim-next
```

This temporary Linux runner executes the shared `raw_run` sensor setup, AIF3 capture, frame checks, RAM copy and shutdown on the camera. It stops after 32 accepted frames and checks the two retained copies against DMA, saving their first and last words before replacing them with markers. The host saves timing, register differences and status in `report.json` and the console in `log.txt`. No loader installation is required. Power-cycle before returning to stock preview because preview after standalone operation has previously faulted.

Linux supplies a DMM lease, two cached history slots and masked SyncSeq polling. Since `zvos-sim07` the harness uses the same 2 MHz timer for delays as ZVOS. ZVOS uses its own physical memory, 16 history slots and local interrupt polling. Senser does not reproduce the boot handoff, interrupt controller state or memory attributes. Use a real ZVOS boot to verify those differences.

The scalar copy in `zvos-sim02` took 126.363 ms and the next frame failed continuity. The ARM burst copy in `zvos-sim05` peaked at 19.293 ms across 32 accepted frames at 29.9704 fps. Both final copies matched and the writer stopped cleanly. This run used four warmups and matched all 95 reference words.

Build and test from the repository root in PowerShell.

```powershell
$d = "research/device/zve10_ram_boot"
uv run "$d/build_rtos.py" --source "$d/os_shell.c" --display --out .local/out/zvos-aif3
uv run "$d/verify_os_shell.py" .local/out/zvos-aif3/rtos.bin
uv run "$d/verify_zvos_raw.py" .local/out/zvos-aif3
```

An optional second argument to `verify_zvos_raw.py` supplies a directory containing `frame0.raw` through `frame3.raw` for the final four simulated DMA writes. The test checks byte equality after both rings wrap. It models register transitions and cannot measure real DDR bandwidth or confirm that the DFE responds after takeover.

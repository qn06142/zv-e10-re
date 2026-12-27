# Sony ZV-E10 research

Reverse engineering, bare-metal OS runtime (`ZVOS`), standalone QEMU emulation, and tooling for the Sony ZV-E10 (firmware 2.02/2.03). The project goal is native Bayer RAW acquisition and USB delivery — achieved: **3840×2160 12-bit Bayer RAW at 23.976 fps over USB 3.0 (~398 MB/s) with live preview and lossless CinemaDNG export** ([showcase](docs/hardware/ZVE10_4K_12BIT_BAYER_USB3_SHOWCASE.md)), plus uncompressed YUY2 UVC streaming proofs and a bare-metal DWC3/UVC saturation harness measured at 432.81 MB/s.

**Read the saga:** the full narrative — message-bus naming, Code 43 → Code 10, three bricks and their recoveries, five-block pipeline archaeology, cadence gating, lens MF — lives in [chapters/](chapters/00_intro.md) (start at Chapter 0) and renders as a single page at [site/index.html](site/index.html) (`python work/build_site.py` regenerates it). Evidence dossiers and coverage are under [dossiers/](dossiers/01_camera_services.md) and [work/coverage.md](work/coverage.md).

Start with the [camera overview](docs/CAMERA_OVERVIEW.md), [current status](docs/CURRENT_STATUS.md), [hardware handoff](docs/hardware/HANDOFF.md), and [access and tools](docs/ACCESS_AND_TOOLS.md).

## Repository layout

| Directory | Contents |
| --- | --- |
| [docs](docs/README.md) | System overview, topic documentation and dated research history |
| [chapters](chapters/00_intro.md) / [site](site/index.html) | The 12-part narrative saga (Chapters 0–11) and its single-file HTML rendering |
| [dossiers](dossiers/01_camera_services.md) / [work](work/index.md) | Verbatim evidence dossiers, track index, coverage, and the log-mining pipeline (`work/blog_pipeline/`) |
| [research](research/README.md) | Camera diagnostics, firmware analysis, experimental recipes and evidence |
| [retool](docs/tools/RETOOL.md) | Binary-analysis CLI, configured by reconf.toml |
| scripts | Patch/build orchestration, host tools and staging kits |
| tests | Offline verification suites |
| pmca and updatershell | Upstream PMCA transport, shell and application components |

Camera analysis, symbol records, capture metadata and verification utilities are grouped under research. Firmware dumps, frame payloads, generated output, scratch and vendor checkouts live under the ignored .local directory. See the [layout guide](docs/tools/REPOSITORY_LAYOUT.md) for the full map.

The root batch_patch scripts and retool launchers are existing command entry points. Source and local inputs follow the [provenance rules](docs/reference/09-provenance.md).

## Verified checkpoint

- **Bare-metal ZVOS runtime (`research/device/zve10_ram_boot/`):** GUI-triggered takeover (`boot.ko` v3 + `crt0.S` + `zvrt_runtime.c`), self-owned 1 GiB DDR0 MMU takeover, platform quiesce, tear-free uncached 640×480 RGBA4444 double-buffered LCD scanout, animated fire, 5,258-frame 24 fps Bad Apple!! playback, and interactive button shell ([os_shell.c](research/device/zve10_ram_boot/os_shell.c), [ZVOS_SPEC.md](docs/hardware/ZVOS_SPEC.md)) verified on hardware/Unicorn.
- **Bayer RAW & UVC tracks:** Synthetic VGA colour bars (`2.4p`) were captured over the custom USB transport; bare-metal IMX284 + DFE RAW capture (`bayer_capture.h`, `senser_bayer_runner.c`, `cxd90057_hw.h`, `cxd90057_pipeline.h`, `imx284_sensor.h`) is documented in [SENSOR_PIPELINE.md](docs/hardware/SENSOR_PIPELINE.md) and [BAYER_HANDOFF.md](research/device/zve10_ram_boot/BAYER_HANDOFF.md).
- **4K 12-bit Bayer over USB 3.0 (`529bfd6e`):** 3840×2160 @ 23.976 fps (41.71 ms median, 101/101 unique CRCs), live debayered preview, 12-bit CinemaDNG export ([showcase](docs/hardware/ZVE10_4K_12BIT_BAYER_USB3_SHOWCASE.md), [pipeline](docs/hardware/BAYER_RAW_USB3_PIPELINE.md)); the four fixes that got there — sync-route bit `0xf3120038`, stock linearization LUT, seam register `0xf3000450 = 0x05ba0b0b`, and in-hardware ISP crop with two-slot ping-pong — are documented with measurements. The standalone Senser capture (300 frames, 2016×574 @ 29.97 fps, zero DMA errors) is in [AIF3_RAW_CAPTURE.md](docs/hardware/AIF3_RAW_CAPTURE.md); ZVOS standalone capture still stops at `SENSOR WAKE`.
- **USB transport & SuperSpeed (`853ca35c`):** bare-metal DWC3/UVC saturation harness measured 432.81 MB/s sustained ([SuperSpeed map](docs/usb/superspeed_map.md)); SuperSpeed streaming enumeration was fixed through DID/BOS descriptor corrections after Code 43/Code 10 failures.
- **QEMU 11.1.2 (`-M zve10`):** Standalone ARMv7 emulator boots stock `vmlinux.bin` + `initrd.img` to BusyBox `ash`, models OSD0/ADC/GPIO, and displays the adapted Sony menu (`emulator/`, [QEMU_EMULATOR.md](docs/hardware/QEMU_EMULATOR.md)).

Sony left an unusual amount of factory debug surface in production firmware — Senser service mode with `/dev/mem` access, the ISP0 test-pattern generator, factory scenarios and adjustment tools, a BootROM serial/fastboot recovery protocol, and kernel tracers — and credit (and complaints) for that surface are itemized in [Chapter 0](chapters/00_intro.md). Known open items: PR numbers for the showcase/saturation work are not recorded locally, the exact 4→16 November restoration step for the bricked USB library is unverified, and lens logic power in Senser mode remains open (see [work/todo.md](work/todo.md)).

See the [status page](docs/CURRENT_STATUS.md) and [hardware handoff](docs/hardware/HANDOFF.md) for evidence, hashes, and hardware vs. offline boundaries.

## Development

Run commands from the repository root.

```powershell
python -m pip install -r requirements.txt
python -m pytest
python -B research/firmware/check_docs.py
.\retool.cmd doctor
```

Some tests and analysis tools require locally dumped firmware or optional analysis dependencies. See [research setup](research/README.md) and [retool usage](docs/tools/RETOOL.md).

This repository builds on [ma1co/Sony-PMCA-RE](https://github.com/ma1co/Sony-PMCA-RE). See [credits](CREDITS.md), [license](LICENSE.txt) and [provenance](docs/reference/09-provenance.md). Earlier research claims and the former long README are preserved in the [archive](docs/archive/README.md).

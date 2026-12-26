# ZV-E10 diagnostic tools

## USB 3 video telemetry

Build the optional diagnostic version from the repository root.

```powershell
uv run research/firmware/yuy2_transport_v43_usb3_hd/recipe/build.py --telemetry --repo . --output .local/out/hd-telemetry --streaming-image .local/dumps/staged/uvc/encoder-workspace-fix/candidate-1080p/libInfraStreamingUsb.so --kernel .local/outputs/hd-v43/usbg_video.ko
```

The package in `.local/out/hd-telemetry` uses the v4.6 USB Streaming
producer and its guarded installer and rollback. It has not been deployed
or verified on hardware. The installer changes persistent files. It expects
the producer under its output name, the wrapper as libInfraStreamingUsb.v43.so
and the kernel as usbg_video.v43.ko under /log/yuy2_1080_v43chunk.
Use the generated installer with the matching hashes. The default build
without --telemetry retains the full picture.

After installation and cold boot, select USB Streaming. Find the DirectShow
video name and substitute it below. Close other webcam readers first.

```powershell
ffmpeg -list_devices true -f dshow -i dummy
uv run research/device/zve10_diagnostics/usb_telemetry.py "DEVICE NAME" --save session.txt
uv run research/device/zve10_diagnostics/movie_timeline.py session.txt
```

Add --preview with OpenCV and NumPy installed. Stop with Ctrl+C. The receiver
uses FFmpeg stream copy because color conversion destroys the telemetry row.
The last 3840 bytes contain ZVTM0001, four little-endian uint32 values
(video sequence, sample ID, status, text length), then selected profile
lines. The other 1079 rows contain video. Sample IDs identify windows,
not the sensor frame responsible for each event.

The diagnostic build takes exclusive control of /proc/tmonitor while
streaming. Preserve any existing trace and stop other collectors first.
All four CPUs are sampled for roughly 35 ms per window with gaps while
reading and waiting for video. The worker stops requesting samples when
frames stop. A process crash during sampling can leave tracing enabled.
An empty window can mean no matching markers. USB Streaming mode can
change the imaging path. These samples do not demonstrate simultaneous
stock 4K recording, physical USB link speed or complete frame coverage.

## Stock recording timeline

Run from the repository root or pipe a raw trace to the script on stdin.

```powershell
uv run research/device/zve10_diagnostics/movie_timeline.py research/firmware/evidence/zve10-20261117/additional-captures/rec_4k24_full_1.txt
```

CSV offsets start at the first profile event in a window. The parser splits
on backward timestamps or gaps over 10 ms between profile entries, and
suppresses exact duplicate markers within a boot. Use one boot per input.
Capture all CPUs to retain both setup and start. The CPU 2 filter misses
the CPU 3 SetCamCor and CPU 0 VD markers seen here.

In the first recording window, lines 2350, 2638 and 2929 mark SetCamCor.
The next StaCamCore S follows 14.593, 14.667 and 14.699 ms later.
SetImgRd precedes those starts by 97, 90 and 96 us. These are marker
separations. No frame ID ties the configuration to a particular start.
StaCamCor E is a software marker and cannot establish DMA completion.

In av-cam 2.03 the marker references are 0x6392fe4c (SetCamCor),
0x6392fb2c (SetImgRd) and 0x63931fb6 (StaCamCore S). Separate from
tmonitor, 0x63c586ee calls 0x63c5fe32, which initializes DebugMonitor
at 0x636494f4 and registers the rtos group via 0x636490a4. The command
table at 0x6459da74 includes tsk, sem, flg, mbx, mbf, mpf, mpl, cyc
and alm. No working host transport for that command group is established.

These source files were copied byte for byte from the 17 November session into the repository on 18 November 2026.

- [zve10-regs.c](zve10-regs.c) implements a small ARM Linux register snapshot using ptrace.
- [zve10-trace](zve10-trace) reads the existing LiRo trace buffer through /tmp/busybox.

The installed paths were /tmp/zve10-tools/zve10-regs and /tmp/zve10-tools/zve10-trace. Their availability on a later boot must be checked. The existing full BusyBox stays at /tmp/busybox.

The historical Windows build used Zig 0.15.2.

```powershell
$zig = 'PATH_TO_ZIG/zig.exe'
& $zig cc -target arm-linux-musleabi -mcpu=cortex_a9 -static -Oz -Wall -Wextra -Werror -s -o zve10-regs zve10-regs.c
```

The resulting tested file was 25,908 bytes, SHA-256 c53c7fc7f76c0dda2d7fd88dafea799c7f47238eb9f945f95062c579de01d568. The hardware inventory identifies Cortex-A5. The historical cortex_a9 build option is retained here as provenance. Check generated instructions against the camera architecture when rebuilding or extending it.

The hardware smoke test attached to a disposable sleep process, printed registers, detached and confirmed State S and TracerPid 0. No attach to im.elf was tested. Register capture pauses the selected thread and does not implement stack unwinding, breakpoints or a GDB server.

The trace reader alone can return a repeated or empty window. The [access guide](../../../docs/ACCESS_AND_TOOLS.md) documents the explicit rearm sequence verified on hardware. The last capture left tmonitor stopped.

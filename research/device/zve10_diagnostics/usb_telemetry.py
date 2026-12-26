"""Read ZVTM0001 from an unconverted 1920x1080 YUY2 USB stream."""
import argparse
import contextlib
import struct
import subprocess
import sys

FRAME = 1920 * 1080 * 2
ROW = 3840
HEADER = struct.Struct("<8s4I")
STATUS = {1: "arm failed", 2: "stop failed", 3: "open failed",
          4: "read failed", 8: "truncated", 16: "sampling", 32: "thread failed"}


def raw_frames(stream):
    while frame := stream.read(FRAME):
        yield frame


def directshow_frames(index):
    import cv2
    cap = cv2.VideoCapture(index, cv2.CAP_DSHOW)
    try:
        if not cap.isOpened():
            raise RuntimeError("Cannot open DirectShow camera")
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, 1920)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 1080)
        cap.set(cv2.CAP_PROP_CONVERT_RGB, 0)
        while True:
            ok, frame = cap.read()
            if not ok:
                raise RuntimeError("DirectShow failed to read a sample")
            if frame.nbytes != FRAME:
                raise RuntimeError(f"Expected raw YUY2, received {frame.shape} {frame.dtype}")
            yield frame.tobytes()
    finally:
        cap.release()


def receive(source, log, preview):
    if preview:
        import cv2
        import numpy as np
    previous = None
    frames = samples = empty = 0
    for frame in source:
        if len(frame) != FRAME:
            raise RuntimeError(f"Incomplete YUY2 frame ({len(frame)} bytes)")
        frames += 1
        magic, sequence, sample, status, length = HEADER.unpack_from(frame, FRAME - ROW)
        if magic != b"ZVTM0001" or length > ROW - HEADER.size:
            raise RuntimeError("Missing telemetry row. Check diagnostic build and raw YUY2 format.")
        if status != 16 and (status or sample):
            if sample:
                if previous is not None and sample != (previous + 1) % (1 << 32):
                    print(f"Trace sample gap {previous} -> {sample}", file=sys.stderr)
                previous = sample
                samples += 1
                empty += int(not length)
            flags = ", ".join(name for bit, name in STATUS.items() if status & bit)
            label = f"# video={sequence} window={sample} bytes={length} {flags}\n"
            start = FRAME - ROW + HEADER.size
            text = frame[start:start+length].decode("ascii", errors="replace")
            if log:
                log.write(label + text)
                log.flush()
            print(label + text, end="", flush=True)
            if status == 2:
                raise RuntimeError("Camera could not stop tmonitor. Check its state before rearming.")
        if frames % 48 == 0:
            print(f"{frames} video frames, {samples} trace windows, {empty} empty", file=sys.stderr)
        if preview:
            pixels = np.frombuffer(frame, dtype=np.uint8, count=FRAME-ROW).reshape(1079, 1920, 2)
            cv2.imshow("ZV-E10", cv2.cvtColor(pixels, cv2.COLOR_YUV2BGR_YUY2))
            if cv2.waitKey(1) & 255 in (27, ord("q")):
                return
    if not frames:
        raise RuntimeError("No video samples received")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("device", help="DirectShow name, cv:INDEX for native OpenCV, or - for raw stdin")
    p.add_argument("--save", help="New text log for movie_timeline.py")
    p.add_argument("--preview", action="store_true", help="Show video using OpenCV")
    args = p.parse_args()
    with contextlib.ExitStack() as stack:
        log = stack.enter_context(open(args.save, "x", encoding="utf-8")) if args.save else None
        if args.device == "-":
            receive(raw_frames(sys.stdin.buffer), log, args.preview)
            return
        if args.device.startswith("cv:"):
            with contextlib.closing(directshow_frames(int(args.device[3:]))) as source:
                receive(source, log, args.preview)
            return
        cmd = ["ffmpeg", "-nostdin", "-loglevel", "error", "-f", "dshow",
               "-rtbufsize", "64M", "-probesize", "32", "-analyzeduration", "1",
               "-video_size", "1920x1080", "-pixel_format", "yuyv422",
               "-i", "video=" + args.device, "-map", "0:v:0", "-c:v", "copy",
               "-flush_packets", "1", "-f", "rawvideo", "pipe:1"]
        with subprocess.Popen(cmd, stdout=subprocess.PIPE, bufsize=FRAME) as proc:
            try:
                receive(raw_frames(proc.stdout), log, args.preview)
                if proc.poll():
                    raise RuntimeError(f"FFmpeg exited with {proc.returncode}")
            finally:
                if proc.poll() is None:
                    proc.terminate()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
    except (OSError, RuntimeError) as exc:
        sys.exit(str(exc))

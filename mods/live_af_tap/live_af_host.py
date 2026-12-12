"""LiveAfTap Host Client: 30+ fps USB LiveView + Saliency-Ranked YOLO26n AF.

Requirements on ZV-E10:
  - mlv2 loaded + LiveAfTap enabled in MENU -> Mods
  - USB Connection = PC Remote
  - Focus Mode = AF-C, Focus Area = Flexible Spot / Expand Flexible Spot / Tracking

Controls in preview window:
  - 'a': toggle YOLO26n + saliency auto-AF ON/OFF (starts ON)
  - 's': toggle saliency heatmap overlay
  - Left-click: lock/move AF point manually
  - 'c': clear locked target
  - 'q' or ESC: quit
"""
from __future__ import annotations

import argparse
import math
import struct
import sys
import time
from pathlib import Path

import cv2
import numpy as np
from ultralytics import YOLO

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT))

from pmca.usb.driver.windows.wpd import MtpContext  # noqa: E402
from mods.live_af_tap.live_policy import LivePolicy, submit_policy_box  # noqa: E402

DEFAULT_WEIGHTS = REPO_ROOT / ".local/out/zve10-mods/live_af_tap/yolo26n.pt"


def set_af_point(drv, nx: float, ny: float) -> int:
    """Send normalized (0..1, 0..1) AF target to Sony 0xD2DC (640x480 space)."""
    x = max(0, min(639, int(round(nx * 639.0))))
    y = max(0, min(479, int(round(ny * 479.0))))
    return drv.sendWriteCommand(0x9207, [0xD2DC], struct.pack("<I", (x << 16) | y))


def set_detector_box(drv, x1: float, y1: float, x2: float, y2: float) -> int:
    """Inject normalized [0..1] detection box into ZV-E10 FaceInfo hook."""
    ix1 = max(0, min(1022, int(round(x1 * 1023.0))))
    iy1 = max(0, min(1022, int(round(y1 * 1023.0))))
    ix2 = max(ix1 + 1, min(1023, int(round(x2 * 1023.0))))
    iy2 = max(iy1 + 1, min(1023, int(round(y2 * 1023.0))))
    resp, _ = drv.sendReadCommand(0x1009, [0xAF100000 | (ix1 << 10) | iy1])
    if resp != 0x2001:
        return resp
    resp, _ = drv.sendReadCommand(0x1009, [0xAF200000 | (ix2 << 10) | iy2])
    return resp


def clear_detector_box(drv) -> int:
    """Disable external detector override and restore stock Sony detector."""
    resp, _ = drv.sendReadCommand(0x1009, [0xAF000005])
    return resp


def read_detector_telemetry(drv) -> dict[str, int] | None:
    """Read RTOS FaceInfo hook control block + live FaceInfo header."""
    resp, data = drv.sendReadCommand(0x1009, [0xAF000010])
    if resp != 0x2001 or len(data) < 64:
        return None
    off = 12 if len(data) >= 76 and data[:4] != b"LAFT" else 0
    vals = struct.unpack_from("<15I", data, off)
    return {
        "ctrl_magic": vals[4],
        "box_seq": vals[5],
        "fi_idx": vals[12],
        "fi_wh": vals[13],
        "fi_num": vals[14],
    }


def compute_saliency_map(frame_bgr: np.ndarray, size: tuple[int, int] = (160, 106)) -> np.ndarray:
    """Fast Hou & Zhang Spectral Residual visual saliency map normalized to [0, 1]."""
    gray = cv2.cvtColor(cv2.resize(frame_bgr, size, interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY)
    f = np.fft.fft2(gray.astype(np.float32))
    log_amp = np.log(np.abs(f) + 1e-6)
    phase = np.angle(f)
    residual = log_amp - cv2.blur(log_amp, (3, 3))
    sal = np.abs(np.fft.ifft2(np.exp(residual + 1j * phase))) ** 2
    sal = cv2.GaussianBlur(sal.astype(np.float32), (9, 9), 2.5)
    smax = float(sal.max())
    if smax > 1e-8:
        sal /= smax
    return sal


def pick_salient_object(
    boxes,
    sal_map: np.ndarray,
    gray_small: np.ndarray,
    prev_norm: tuple[float, float] | None,
    fw: int,
    fh: int,
):
    """Rank all detected objects (any class) by visual saliency, edge energy, center bias, and stickiness."""
    sh, sw = sal_map.shape[:2]
    dets = []
    for b in boxes:
        cls_id = int(b.cls[0])
        conf = float(b.conf[0])
        x1, y1, x2, y2 = [float(v) for v in b.xyxy[0]]
        bw = max(1.0, x2 - x1)
        bh = max(1.0, y2 - y1)
        area_frac = (bw * bh) / max(1.0, fw * fh)
        # Skip huge background boxes covering >65% of the frame
        if area_frac > 0.65:
            continue

        sx1 = max(0, min(sw - 1, int(x1 / fw * sw)))
        sy1 = max(0, min(sh - 1, int(y1 / fh * sh)))
        sx2 = max(sx1 + 1, min(sw, int(math.ceil(x2 / fw * sw))))
        sy2 = max(sy1 + 1, min(sh, int(math.ceil(y2 / fh * sh))))

        sal_score = float(sal_map[sy1:sy2, sx1:sx2].mean())
        roi_g = gray_small[sy1:sy2, sx1:sx2]
        edge_score = float(cv2.Laplacian(roi_g, cv2.CV_32F).var()) / 2500.0
        edge_score = min(1.0, edge_score)

        nx = (x1 + bw * 0.5) / fw
        ny = (y1 + bh * 0.42) / fh  # slight upper bias inside object box

        # Center bias (Gaussian around frame center)
        dist_c2 = (nx - 0.5) ** 2 + (ny - 0.5) ** 2
        center_w = math.exp(-dist_c2 / (2.0 * 0.38 * 0.38))

        # Moderate size preference (peaked around foreground subject sizes, not tiny specks)
        size_w = math.sqrt(area_frac) * (1.0 - 0.5 * area_frac)

        score = (0.55 * sal_score + 0.25 * edge_score + 0.20 * center_w) * (0.4 + 0.6 * conf) * (0.35 + size_w)
        if prev_norm is not None:
            d = math.hypot(nx - prev_norm[0], ny - prev_norm[1])
            if d < 0.22:
                score *= 1.8 - d * 2.5

        dets.append((score, x1, y1, x2, y2, cls_id, conf, nx, ny, sal_score))

    if not dets:
        return None, dets
    best = max(dets, key=lambda d: d[0])
    return best, dets


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--weights", type=Path, default=DEFAULT_WEIGHTS)
    p.add_argument("--conf", type=float, default=0.28)
    p.add_argument("--imgsz", type=int, default=320)
    p.add_argument("--policy", type=Path, help="hot-reload trusted local Python policy on each save")
    args = p.parse_args()
    policy = LivePolicy(args.policy) if args.policy is not None else None

    args.weights.parent.mkdir(parents=True, exist_ok=True)
    print(f"Loading {args.weights} ...")
    model = YOLO(str(args.weights))

    with MtpContext() as ctx:
        devs = list(ctx.listDevices(0x054C))
        if not devs:
            raise SystemExit("No Sony WPD device found (switch USB Connection -> PC Remote)")
        drv = ctx.openDevice(devs[0])

        resp, _ = drv.sendReadCommand(0x1009, [0xAF000003])
        print(f"Enable LiveView (0xAF000003) -> {resp:#x}")
        time.sleep(0.6)
        resp_hk, _ = drv.sendReadCommand(0x1009, [0xAF000011])
        print(f"Install FaceInfo hook (0xAF000011) -> {resp_hk:#x}")
        time.sleep(0.1)
        telem = read_detector_telemetry(drv)
        if telem:
            print(f"RTOS FaceInfo hook: magic={telem['ctrl_magic']:#x} seq={telem['box_seq']} fi_idx={telem['fi_idx']} fi_wh={telem['fi_wh']:#x} fi_num={telem['fi_num']}")
        last_telem_t = time.perf_counter()

        win = "ZV-E10 Saliency + YOLO26n AF (a=auto, s=saliency, click=lock, c=clear, q=quit)"
        cv2.namedWindow(win, cv2.WINDOW_NORMAL)

        state = {"click": None, "frame_wh": (1024, 680)}

        def on_mouse(event, mx, my, _flags, _param):
            if event == cv2.EVENT_LBUTTONDOWN:
                w, h = state["frame_wh"]
                state["click"] = (mx / max(1, w), my / max(1, h))

        cv2.setMouseCallback(win, on_mouse)

        auto_af = True
        show_sal = False
        target_norm: tuple[float, float] | None = None
        last_af_t = 0.0
        fps_t0 = time.perf_counter()
        fps_n = 0
        fps_val = 0.0

        while True:
            resp, data = drv.sendReadCommand(0x1009, [0xFFFFC002])
            if resp != 0x2001 or len(data) < 2000:
                time.sleep(0.004)
                if (cv2.waitKey(1) & 0xFF) in (ord("q"), 27):
                    break
                continue

            soi = data.find(b"\xff\xd8")
            eoi = data.rfind(b"\xff\xd9")
            if soi < 0 or eoi <= soi:
                continue
            jpg = np.frombuffer(data[soi : eoi + 2], dtype=np.uint8)
            frame = cv2.imdecode(jpg, cv2.IMREAD_COLOR)
            if frame is None:
                continue

            fh, fw = frame.shape[:2]
            state["frame_wh"] = (fw, fh)

            if state["click"] is not None:
                nx, ny = state["click"]
                state["click"] = None
                target_norm = (nx, ny)
                set_af_point(drv, nx, ny)
                last_af_t = time.perf_counter()

            if auto_af:
                sal_map = compute_saliency_map(frame)
                gray_small = cv2.cvtColor(
                    cv2.resize(frame, (sal_map.shape[1], sal_map.shape[0]), interpolation=cv2.INTER_AREA),
                    cv2.COLOR_BGR2GRAY,
                )
                res = model.predict(frame, imgsz=args.imgsz, conf=args.conf, verbose=False)[0]
                best, dets = pick_salient_object(res.boxes, sal_map, gray_small, target_norm, fw, fh)

                for det in dets:
                    score, x1, y1, x2, y2, cls_id, conf, _nx, _ny, sal_s = det
                    is_best = det is best
                    color = (0, 255, 0) if is_best else (170, 170, 170)
                    thick = 2 if is_best else 1
                    cv2.rectangle(frame, (int(x1), int(y1)), (int(x2), int(y2)), color, thick)
                    label = f"{res.names[cls_id]} s={score:.2f}"
                    cv2.putText(frame, label, (int(x1), max(16, int(y1) - 6)), cv2.FONT_HERSHEY_SIMPLEX, 0.52, color, thick)

                if policy is not None:
                    now = time.perf_counter()
                    if now - last_af_t >= .05:
                        candidates = tuple((d[1] / fw, d[2] / fh, d[3] / fw, d[4] / fh) for d in dets)
                        default = (best[1] / fw, best[2] / fh, best[3] / fw, best[4] / fh) if best is not None else None

                        def send_trial(box):
                            return set_detector_box(drv, *box) == 0x2001

                        box = submit_policy_box(policy, candidates, default, send_trial, lambda: clear_detector_box(drv))
                        target_norm = ((box[0] + box[2]) / 2, (box[1] + box[3]) / 2) if box is not None else None
                        last_af_t = now
                elif best is not None:
                    _, x1, y1, x2, y2, _, _, nx, ny, _ = best
                    if target_norm is not None:
                        nx = 0.65 * target_norm[0] + 0.35 * nx
                        ny = 0.65 * target_norm[1] + 0.35 * ny
                    target_norm = (nx, ny)
                    now = time.perf_counter()
                    if now - last_af_t >= 0.05:
                        set_detector_box(drv, x1 / fw, y1 / fh, x2 / fw, y2 / fh)
                        last_af_t = now
                else:
                    now = time.perf_counter()
                    if now - last_af_t >= 0.25:
                        clear_detector_box(drv)
                        last_af_t = now

                if show_sal:
                    hm = cv2.applyColorMap((sal_map * 255).astype(np.uint8), cv2.COLORMAP_INFERNO)
                    hm = cv2.resize(hm, (fw // 4, fh // 4))
                    frame[10 : 10 + fh // 4, fw - fw // 4 - 10 : fw - 10] = hm

            if target_norm is not None:
                tx = int(target_norm[0] * fw)
                ty = int(target_norm[1] * fh)
                cv2.drawMarker(frame, (tx, ty), (0, 255, 255), cv2.MARKER_CROSS, 22, 2)

            fps_n += 1
            dt = time.perf_counter() - fps_t0
            if dt >= 0.5:
                fps_val = fps_n / dt
                fps_n = 0
                fps_t0 = time.perf_counter()
                if time.perf_counter() - last_telem_t >= 1.0:
                    t2 = read_detector_telemetry(drv)
                    if t2:
                        print(f"[telem] seq={t2['box_seq']} fi_idx={t2['fi_idx']} fi_num={t2['fi_num']}")
                    last_telem_t = time.perf_counter()

            hud = f"{fw}x{fh} {fps_val:.1f} fps | {'SALIENCY+YOLO' if auto_af else 'MANUAL'}"
            cv2.putText(frame, hud, (14, 28), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 255, 0), 2)
            cv2.imshow(win, frame)

            key = cv2.waitKey(1) & 0xFF
            if key in (ord("q"), 27):
                break
            elif key == ord("a"):
                auto_af = not auto_af
                if not auto_af:
                    clear_detector_box(drv)
            elif key == ord("s"):
                show_sal = not show_sal
            elif key == ord("c"):
                target_norm = None
                clear_detector_box(drv)

        clear_detector_box(drv)
        cv2.destroyAllWindows()


if __name__ == "__main__":
    main()

"""Async multi-URB WinUSB bulk IN benchmark + live DWC3 GTXTHRCFG sweep for VID_1209&PID_5A30."""
import ctypes
from ctypes import wintypes
import struct
import sys
import time

VID = 0x1209
PID = 0x5A30
PIPE_ID = 0x81

DIGCF_PRESENT = 0x02
DIGCF_DEVICEINTERFACE = 0x10
GENERIC_READ = 0x80000000
GENERIC_WRITE = 0x40000000
FILE_SHARE_READ = 0x01
FILE_SHARE_WRITE = 0x02
OPEN_EXISTING = 3
FILE_FLAG_OVERLAPPED = 0x40000000
INVALID_HANDLE_VALUE = wintypes.HANDLE(-1).value
ERROR_IO_PENDING = 997
WAIT_OBJECT_0 = 0


class GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", wintypes.DWORD),
        ("Data2", wintypes.WORD),
        ("Data3", wintypes.WORD),
        ("Data4", ctypes.c_ubyte * 8),
    ]


GUID_DEVINTERFACE_USB_DEVICE = GUID(
    0xA5DCBF10, 0x6530, 0x11D2,
    (ctypes.c_ubyte * 8)(0x90, 0x1F, 0x00, 0xC0, 0x4F, 0xB9, 0x51, 0xED)
)


class SP_DEVICE_INTERFACE_DATA(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("InterfaceClassGuid", GUID),
        ("Flags", wintypes.DWORD),
        ("Reserved", ctypes.c_void_p),
    ]


class OVERLAPPED(ctypes.Structure):
    _fields_ = [
        ("Internal", ctypes.c_void_p),
        ("InternalHigh", ctypes.c_void_p),
        ("Offset", wintypes.DWORD),
        ("OffsetHigh", wintypes.DWORD),
        ("hEvent", wintypes.HANDLE),
    ]


class WINUSB_SETUP_PACKET(ctypes.Structure):
    _fields_ = [
        ("RequestType", ctypes.c_ubyte),
        ("Request", ctypes.c_ubyte),
        ("Value", wintypes.WORD),
        ("Index", wintypes.WORD),
        ("Length", wintypes.WORD),
    ]


setupapi = ctypes.WinDLL("setupapi", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
winusb = ctypes.WinDLL("winusb", use_last_error=True)

setupapi.SetupDiGetClassDevsW.restype = ctypes.c_void_p
setupapi.SetupDiEnumDeviceInterfaces.argtypes = [
    ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(GUID),
    wintypes.DWORD, ctypes.POINTER(SP_DEVICE_INTERFACE_DATA)
]
setupapi.SetupDiGetDeviceInterfaceDetailW.argtypes = [
    ctypes.c_void_p, ctypes.POINTER(SP_DEVICE_INTERFACE_DATA),
    ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p
]
setupapi.SetupDiDestroyDeviceInfoList.argtypes = [ctypes.c_void_p]

kernel32.CreateFileW.restype = wintypes.HANDLE
kernel32.CreateFileW.argtypes = [
    wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
    wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE
]
kernel32.CreateEventW.restype = wintypes.HANDLE
kernel32.WaitForMultipleObjects.argtypes = [
    wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE), wintypes.BOOL, wintypes.DWORD
]
kernel32.ResetEvent.argtypes = [wintypes.HANDLE]
kernel32.CloseHandle.argtypes = [wintypes.HANDLE]

winusb.WinUsb_Initialize.argtypes = [wintypes.HANDLE, ctypes.POINTER(ctypes.c_void_p)]
winusb.WinUsb_Free.argtypes = [ctypes.c_void_p]
winusb.WinUsb_SetPipePolicy.argtypes = [
    ctypes.c_void_p, ctypes.c_ubyte, wintypes.ULONG, wintypes.ULONG, ctypes.c_void_p
]
winusb.WinUsb_ControlTransfer.argtypes = [
    ctypes.c_void_p, WINUSB_SETUP_PACKET, ctypes.c_void_p, wintypes.ULONG,
    ctypes.POINTER(wintypes.ULONG), ctypes.c_void_p
]
winusb.WinUsb_ReadPipe.argtypes = [
    ctypes.c_void_p, ctypes.c_ubyte, ctypes.c_void_p, wintypes.ULONG,
    ctypes.POINTER(wintypes.ULONG), ctypes.POINTER(OVERLAPPED)
]
winusb.WinUsb_AbortPipe.argtypes = [ctypes.c_void_p, ctypes.c_ubyte]
winusb.WinUsb_GetOverlappedResult.argtypes = [
    ctypes.c_void_p, ctypes.POINTER(OVERLAPPED),
    ctypes.POINTER(wintypes.ULONG), wintypes.BOOL
]


def find_device_path(vid: int, pid: int) -> str | None:
    needle = f"vid_{vid:04x}&pid_{pid:04x}".lower()
    hdev = setupapi.SetupDiGetClassDevsW(
        ctypes.byref(GUID_DEVINTERFACE_USB_DEVICE), None, None,
        DIGCF_PRESENT | DIGCF_DEVICEINTERFACE
    )
    if not hdev or hdev == INVALID_HANDLE_VALUE:
        return None
    try:
        idx = 0
        did = SP_DEVICE_INTERFACE_DATA()
        did.cbSize = ctypes.sizeof(SP_DEVICE_INTERFACE_DATA)
        while setupapi.SetupDiEnumDeviceInterfaces(
            hdev, None, ctypes.byref(GUID_DEVINTERFACE_USB_DEVICE), idx, ctypes.byref(did)
        ):
            idx += 1
            req_size = wintypes.DWORD(0)
            setupapi.SetupDiGetDeviceInterfaceDetailW(
                hdev, ctypes.byref(did), None, 0, ctypes.byref(req_size), None
            )
            if req_size.value == 0:
                continue
            buf = ctypes.create_string_buffer(req_size.value)
            cb = 8 if ctypes.sizeof(ctypes.c_void_p) == 8 else 6
            ctypes.cast(buf, ctypes.POINTER(wintypes.DWORD))[0] = cb
            if setupapi.SetupDiGetDeviceInterfaceDetailW(
                hdev, ctypes.byref(did), buf, req_size.value, None, None
            ):
                path = ctypes.wstring_at(ctypes.addressof(buf) + 4)
                if needle in path.lower():
                    return path
    finally:
        setupapi.SetupDiDestroyDeviceInfoList(hdev)
    return None


def read_telemetry(hwusb):
    pkt = WINUSB_SETUP_PACKET(0xC0, 0x24, 0, 0, 32)
    buf = ctypes.create_string_buffer(32)
    xferred = wintypes.ULONG(0)
    if winusb.WinUsb_ControlTransfer(hwusb, pkt, buf, 32, ctypes.byref(xferred), None):
        vals = struct.unpack("<8I", buf.raw[:xferred.value])
        return vals
    return None


def set_gtxthrcfg(hwusb, val: int):
    pkt = WINUSB_SETUP_PACKET(0x40, 0x22, (val >> 16) & 0xFFFF, val & 0xFFFF, 0)
    xferred = wintypes.ULONG(0)
    return bool(winusb.WinUsb_ControlTransfer(hwusb, pkt, None, 0, ctypes.byref(xferred), None))


def set_fast_queue(hwusb, enabled: bool):
    pkt = WINUSB_SETUP_PACKET(0x40, 0x23, 1 if enabled else 0, 0, 0)
    xferred = wintypes.ULONG(0)
    return bool(winusb.WinUsb_ControlTransfer(hwusb, pkt, None, 0, ctypes.byref(xferred), None))


def run_burst_test(hwusb, duration: float, num_urbs: int, urb_size: int) -> float:
    bufs = [(ctypes.c_ubyte * urb_size)() for _ in range(num_urbs)]
    ovs = [OVERLAPPED() for _ in range(num_urbs)]
    events = (wintypes.HANDLE * num_urbs)()
    for i in range(num_urbs):
        ev = kernel32.CreateEventW(None, True, False, None)
        ovs[i].hEvent = ev
        events[i] = ev

    def submit(i: int):
        kernel32.ResetEvent(events[i])
        transferred = wintypes.ULONG(0)
        ok = winusb.WinUsb_ReadPipe(
            hwusb, PIPE_ID, bufs[i], urb_size, ctypes.byref(transferred), ctypes.byref(ovs[i])
        )
        if not ok and ctypes.get_last_error() != ERROR_IO_PENDING:
            raise OSError(f"WinUsb_ReadPipe[{i}] failed err={ctypes.get_last_error()}")

    for i in range(num_urbs):
        submit(i)

    total_bytes = 0
    total_urbs = 0
    t0 = time.perf_counter()
    try:
        while time.perf_counter() - t0 < duration:
            w = kernel32.WaitForMultipleObjects(num_urbs, events, False, 2000)
            if w < WAIT_OBJECT_0 or w >= WAIT_OBJECT_0 + num_urbs:
                break
            idx = w - WAIT_OBJECT_0
            xferred = wintypes.ULONG(0)
            if not winusb.WinUsb_GetOverlappedResult(hwusb, ctypes.byref(ovs[idx]), ctypes.byref(xferred), False):
                break
            total_bytes += xferred.value
            total_urbs += 1
            submit(idx)
    finally:
        dt = time.perf_counter() - t0
        winusb.WinUsb_AbortPipe(hwusb, PIPE_ID)
        tmp_xf = wintypes.ULONG(0)
        for i in range(num_urbs):
            winusb.WinUsb_GetOverlappedResult(hwusb, ctypes.byref(ovs[i]), ctypes.byref(tmp_xf), True)
            kernel32.CloseHandle(events[i])

    mbps = total_bytes / 1e6 / dt
    mibps = total_bytes / (1024 * 1024) / dt
    print(f"  -> {total_bytes/(1024*1024):.1f} MiB in {dt:.3f}s ({total_urbs} URBs) = {mibps:.2f} MiB/s ({mbps:.2f} MB/s)")
    return mbps


def main():
    duration = float(sys.argv[1]) if len(sys.argv) > 1 else 3.0
    wait_s = float(sys.argv[2]) if len(sys.argv) > 2 else 20.0

    deadline = time.monotonic() + wait_s
    path = None
    while time.monotonic() < deadline:
        path = find_device_path(VID, PID)
        if path:
            break
        time.sleep(0.25)
    if not path:
        print(f"ERROR: VID_{VID:04X}&PID_{PID:04X} not found within {wait_s}s")
        sys.exit(1)

    print(f"Found device: {path}")
    hfile = kernel32.CreateFileW(
        path, GENERIC_READ | GENERIC_WRITE, FILE_SHARE_READ | FILE_SHARE_WRITE,
        None, OPEN_EXISTING, FILE_FLAG_OVERLAPPED, None
    )
    hwusb = ctypes.c_void_p()
    if not winusb.WinUsb_Initialize(hfile, ctypes.byref(hwusb)):
        print(f"ERROR: WinUsb_Initialize failed err={ctypes.get_last_error()}")
        kernel32.CloseHandle(hfile)
        sys.exit(1)

    raw_io = ctypes.c_ubyte(1)
    winusb.WinUsb_SetPipePolicy(hwusb, PIPE_ID, 7, 1, ctypes.byref(raw_io))

    t = read_telemetry(hwusb)
    orig_thrcfg = 0
    if t:
        orig_thrcfg = t[5]
        print(
            f"Telemetry: urbs={t[0]} dev_buf={t[1]} dev_reqs={t[2]} "
            f"GSBUSCFG0={t[3]:#010x} GSBUSCFG1={t[4]:#010x} GTXTHRCFG={t[5]:#010x} "
            f"GUSB3PIPECTL={t[6]:#010x} GTXFIFOSIZ1={t[7]:#010x}"
        )

    try:
        print("[1] Normal map_request (fast_queue=0), 8x1MiB host URBs:")
        set_fast_queue(hwusb, False)
        run_burst_test(hwusb, duration, 8, 1024 * 1024)

        print("[2] Zero-cache-flush fast_ep_queue (fast_queue=1), 8x1MiB host URBs:")
        set_fast_queue(hwusb, True)
        run_burst_test(hwusb, duration, 8, 1024 * 1024)

        print("[3] fast_queue=1, 8x2MiB host URBs:")
        run_burst_test(hwusb, duration, 8, 2 * 1024 * 1024)

        for thrcfg in [0x21100000, 0x24100000, 0x28100000]:
            print(f"[4] fast_queue=1 + GTXTHRCFG={thrcfg:#010x}, 8x2MiB host URBs:")
            set_gtxthrcfg(hwusb, thrcfg)
            t2 = read_telemetry(hwusb)
            if t2:
                print(f"  readback GTXTHRCFG={t2[5]:#010x}")
            run_burst_test(hwusb, duration, 8, 2 * 1024 * 1024)

        if orig_thrcfg:
            set_gtxthrcfg(hwusb, orig_thrcfg)
    finally:
        winusb.WinUsb_Free(hwusb)
        kernel32.CloseHandle(hfile)


if __name__ == "__main__":
    main()

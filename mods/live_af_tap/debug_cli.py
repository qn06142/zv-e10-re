"""Bounded PC Remote controls for LiveAfTap debug protocol v1."""
import argparse
import json
import struct
import time

MAGIC = 0x5441464C
STATUS, PAUSE, RESUME, SNAPSHOT = range(0xAF000020, 0xAF000024)
HANDLES = {'status': STATUS, 'pause': PAUSE, 'resume': RESUME, 'snapshot': SNAPSHOT,
           'clear': 0xAF000005, 'install': 0xAF000011}


def request(driver, handle):
    rc, raw = driver.sendReadCommand(0x1009, [handle])
    if rc != 0x2001:
        raise ValueError(f'{handle:#010x}: camera returned {rc:#06x}')
    raw = bytes(raw)
    if len(raw) == 76 and struct.unpack_from('<IHH', raw) == (76, 2, 0x1009):
        raw = raw[12:]
    if len(raw) != 64:
        raise ValueError(f'{handle:#010x}: invalid response length {len(raw)}')
    v = struct.unpack('<16I', raw)
    if v[0] != MAGIC or v[3] != handle:
        raise ValueError(f'{handle:#010x}: unexpected response header')
    return v


def status(driver):
    v = request(driver, STATUS)
    if v[4] != 1:
        raise ValueError('LiveAfTap debug protocol v1 is not active')
    return dict(zip(('version','installed','hook_error','armed','width','height','submitted_seq','capabilities'), v[4:12]))


def read_slot(driver, index):
    if not 0 <= index < 8:
        raise ValueError('slot index must be in 0..7')
    v = request(driver, 0xAF000030 + index)
    flags, echo = v[4:6]
    if echo != index or flags not in (0, 1, 3):
        raise ValueError('invalid ring slot response')
    stable = flags == 3
    return dict(index=index, readable=bool(flags & 1), stable=stable,
                active_index=v[6] if flags & 1 else None,
                width=v[7] & 65535 if stable else None, height=v[7] >> 16 if stable else None,
                face_count=v[8] if stable else None, tag=v[9] if stable else None,
                box=v[10:14] if stable else None)


def snapshot(driver):
    v = request(driver, SNAPSHOT)
    flags = v[4]
    return dict(control_readable=bool(flags & 1), ring_readable=bool(flags & 2),
                slot_stable=bool(flags & 4), branch_matches=bool(flags & 8),
                stub_matches=bool(flags & 16), ring_index=v[5] if flags & 2 else None,
                slot_width=v[6] & 65535 if flags & 4 else None,
                slot_height=v[6] >> 16 if flags & 4 else None,
                face_count=v[7] if flags & 4 else None, slot_tag=v[8] if flags & 4 else None,
                slot_box=v[9:13] if flags & 4 else None,
                control_seq=v[14] if flags & 1 else None,
                accepted_seq=v[15] if flags & 1 else None)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest='cmd', required=True)
    for k in HANDLES:
        sub.add_parser(k)
    g = sub.add_parser('geometry', help='change scaling while paused')
    g.add_argument('width', type=int)
    g.add_argument('height', type=int)
    b = sub.add_parser('box', help='submit corners in 0..1023 normalized units')
    for k in ('x1','y1','x2','y2'):
        b.add_argument(k, type=int)
    r = sub.add_parser('ring', help='read all eight FaceInfo slots as JSON')
    r.add_argument('--slot', type=int, choices=range(8))
    w = sub.add_parser('watch', help='read bounded snapshots without modifying camera state')
    w.add_argument('--samples', type=int, default=10, choices=range(1, 61), metavar='1..60')
    a = p.parse_args()
    if a.cmd == 'geometry' and not all(16 <= n <= 1023 for n in (a.width,a.height)):
        p.error('geometry axes must be in 16..1023')
    if a.cmd == 'box' and not (0 <= a.x1 < a.x2 <= 1023 and 0 <= a.y1 < a.y2 <= 1023):
        p.error('box requires increasing corner coordinates in 0..1023')
    from pmca.usb.driver.windows.wpd import MtpContext
    try:
        with MtpContext() as ctx:
            devices = [d for d in ctx.listDevices(0x054c) if d.idProduct == 0x0d97]
            if len(devices) != 1:
                raise ValueError('Expected exactly one ZV-E10 in PC Remote mode')
            d = ctx.openDevice(devices[0])
            initial = status(d)
            if a.cmd == 'status':
                print(json.dumps(initial))
                return
            if a.cmd == 'ring':
                if not initial['capabilities'] & 1:
                    raise ValueError('This LiveAfTap build does not support indexed FaceInfo reads')
                indices = range(8) if a.slot is None else (a.slot,)
                print(json.dumps([read_slot(d, i) for i in indices]))
                return
            if a.cmd in ('watch','snapshot'):
                for i in range(getattr(a, 'samples', 1)):
                    if i:
                        time.sleep(.15)
                    print(json.dumps(snapshot(d)), flush=True)
                return
            if a.cmd == 'geometry':
                request(d, 0xAF300000 | a.width << 10 | a.height)
            elif a.cmd == 'box':
                request(d, 0xAF100000 | a.x1 << 10 | a.y1)
                request(d, 0xAF200000 | a.x2 << 10 | a.y2)
            else:
                request(d, HANDLES[a.cmd])
            print(json.dumps(status(d)))
    except ValueError as e:
        p.exit(1, f'{e}\n')


if __name__ == '__main__':
    main()

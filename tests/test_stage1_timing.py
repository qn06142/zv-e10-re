"""Check phase prediction using only preview counters and sampled controls."""
import csv
from hashlib import sha256
from itertools import islice
from pathlib import Path
import unittest

from research.device.zve10_ram_boot import check_stage1_timing as timing
from research.device.zve10_ram_boot import stage1_patterns as p


class Stage1Timing(unittest.TestCase):
    def test_period_and_reverse(self):
        period = 2**25 - 1
        self.assertEqual(period, 31 * 601 * 1801)
        self.assertEqual(p.advance(1, period), 1)
        for prime in (31, 601, 1801):
            self.assertNotEqual(p.advance(1, period // prime), 1)
        for steps in (0, 1, 24, 25, 521, 607492, 33 * 607492):
            self.assertEqual(p.advance(p.advance(1234567, steps), -steps), 1234567)
        for invalid in (-1, 0, 2**25):
            with self.assertRaises(ValueError):
                p.advance(invalid, 1)

    def test_random_access(self):
        stream = p.dither_offsets(p.preview_seed(30))
        offsets = list(islice(stream, 521 * 1122))
        for y in (0, 1, 1121):
            for x in (0, 1, 3, 4, 2015):
                seed = p.preview_seed(30, x, y)
                self.assertEqual(next(p.dither_offsets(seed)), offsets[y*521 + x//4])
        self.assertEqual(p.preview_seed(30, 4, 0, 0x1c), p.preview_seed(30))
        self.assertEqual(p.preview_seed(30, 0, 2, 0x1001a), p.preview_seed(30))

    def test_ambiguity_and_wrap(self):
        log = "S1T_GEOMETRY 5 0208048d\nS1T_FIRST 225 224 16373 16160 9286\nS1T_CURRENT 1\n"
        self.assertEqual(p.timed_seed(log), 30373055)
        self.assertIsNone(p.timed_seed("legacy capture"))
        for invalid in (log + log, log.split("S1T_FIRST")[0], log.replace("224", "225"),
                        log.replace("224", "480"), log.replace("16160", "0"),
                        log.replace("9286", "26000"), log.replace("048d", "048c")):
            with self.assertRaises(ValueError):
                p.timed_seed(invalid)
        with self.assertRaises(ValueError):
            p.timed_seed(log, 0x10018)

    def test_unreliable_capture_timing(self):
        # x-05 produced the exact disabled frame. y-06 was one frame ahead.
        for start, current, duration in (("51 50 7856 8049 622", 83, 7071),
                                         ("190 189 45015 6846 21166", 221, 13498)):
            log = (f"S1T_GEOMETRY 3 0208048d\nS1T_FIRST {start}\nS1T_CURRENT {current}\n"
                   f"S1T_P2_F0 dt_us=32559 xfer_us={duration} slot=0\n")
            with self.assertRaises(ValueError):
                p.timed_seed(log)

    def test_hardware_digests(self):
        with Path(p.__file__).with_name("stage1_timing.csv").open(encoding="ascii") as f:
            rows = list(csv.DictReader(f))
        self.assertEqual({r["origin"] for r in rows}, {"0001001c", "0000001c", "0001001a"})
        self.assertEqual({r["source"] for r in rows}, {"live", "0", "1"})
        for row in rows:
            with self.subTest(run=row["run"]):
                expected = row.pop("visible_sha256")
                phase = int(row.pop("seed"))
                self.assertEqual(p.timed_seed(timing.timing_log(row), int(row["origin"], 16)), phase)
                frame = timing.predict(row)
                self.assertEqual(len(frame), 4523904)
                data = timing.visible(frame, int(row["width"]))
                self.assertEqual(sha256(data).hexdigest(), expected)

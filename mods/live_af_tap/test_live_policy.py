import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mods.live_af_tap.live_policy import LivePolicy, submit_policy_box


class LivePolicyTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / 'policy.py'
        self.events = []
        self.policy = LivePolicy(self.path, log=self.events.append)
        self.moves = []

    def write_and_fire(self, body):
        self.path.write_text(body, encoding='utf-8')
        self.policy.reload()
        submit_policy_box(self.policy, ((.2,.2,.4,.4),(.6,.6,.8,.8)), (.2,.2,.4,.4),
                          lambda box: self.moves.append(box), lambda: self.moves.append(None))

    def test_code_edits_change_next_submission_without_reopening(self):
        self.write_and_fire('def choose_box(candidates, default): return candidates[-1]\n')
        self.write_and_fire('def choose_box(candidates, default): return (.1,.2,.3,.4)\n')
        self.assertEqual(self.moves, [(.6,.6,.8,.8), (.1,.2,.3,.4)])

    def test_broken_save_keeps_last_good_and_runtime_failure_clears(self):
        self.write_and_fire('def choose_box(candidates, default): return default\n')
        self.write_and_fire('def choose_box(candidates, default):\n')
        self.policy.reload()
        self.write_and_fire('def choose_box(candidates, default): return (float("nan"),.2,.3,.4)\n')
        self.write_and_fire('def choose_box(candidates, default): raise RuntimeError("bad trial")\n')
        self.write_and_fire('def choose_box(candidates, default): return None\n')
        self.assertEqual(self.moves, [(.2,.2,.4,.4), (.2,.2,.4,.4), None, None, None])
        self.assertEqual(sum('reload failed' in event for event in self.events), 1)

    def test_automatic_poll_notices_edit_without_explicit_reload(self):
        with patch('mods.live_af_tap.live_policy.time.monotonic', side_effect=(1, 1.1, 1.3)):
            self.path.write_text('def choose_box(candidates, default): return default\n', encoding='utf-8')
            default = (.2,.2,.4,.4)
            self.assertEqual(self.policy.choose((), default), default)
            self.path.write_text('def choose_box(candidates, default): return None\n', encoding='utf-8')
            self.assertEqual(self.policy.choose((), default), default)
            self.assertIsNone(self.policy.choose((), default))

    def test_bad_initial_file_does_not_send_default_box(self):
        self.write_and_fire('x = 1\n')
        self.assertEqual(self.moves, [None])


if __name__ == '__main__':
    unittest.main()

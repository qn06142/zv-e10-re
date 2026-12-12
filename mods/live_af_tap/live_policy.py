"""Opt-in hot reload of trusted, host-local autofocus policy code."""
from __future__ import annotations

import math
import time
from pathlib import Path

Box = tuple[float, float, float, float]


class LivePolicy:
    def __init__(self, path: Path, *, log=print):
        self.path = path.resolve(strict=True) if path.exists() else path.absolute()
        self.log = log
        self._next_poll = 0.0
        self._source = None
        self._function = None
        self._load_error = None
        self._run_error = None

    def reload(self):
        """Try the current file once per distinct edit; keep the last working import."""
        try:
            with self.path.open('rb') as stream:
                source = stream.read(65537)
            if source == self._source and (self._load_error is None or self._load_error[0] == 'code'):
                return
        except OSError as exc:
            self._report_load_error('io', exc)
            return
        self._source = source
        try:
            if len(source) > 65536:
                raise ValueError('policy file exceeds 64 KiB')
            scope = {'__name__': 'live_af_user_policy', '__file__': str(self.path)}
            exec(compile(source, str(self.path), 'exec'), scope)
            function = scope.get('choose_box')
            if not callable(function):
                raise ValueError('define choose_box(candidates, default)')
        except Exception as exc:
            self._report_load_error('code', exc)
            return
        self._function = function
        self._load_error = self._run_error = None
        self.log(f'[policy] loaded {self.path}')

    def _report_load_error(self, kind, exc):
        error = kind, f'{type(exc).__name__}: {exc}'
        if error != self._load_error:
            self.log(f'[policy] reload failed: {error[1]}')
        self._load_error = error

    def choose(self, candidates: tuple[Box, ...], default: Box | None) -> Box | None:
        now = time.monotonic()
        if now >= self._next_poll:
            self._next_poll = now + .25
            self.reload()
        if self._function is None:
            return None
        try:
            box = self._function(candidates, default)
            if box is None:
                return None
            if not isinstance(box, (tuple, list)) or len(box) != 4:
                raise ValueError('expected four normalized corners or None')
            x1, y1, x2, y2 = map(float, box)
            if not (all(map(math.isfinite, (x1,y1,x2,y2))) and
                    0 <= x1 < x2 <= 1 and 0 <= y1 < y2 <= 1):
                raise ValueError('box must be finite, increasing and inside [0, 1]')
        except Exception as exc:
            error = f'{type(exc).__name__}: {exc}'
            if error != self._run_error:
                self.log(f'[policy] trial suppressed: {error}')
            self._run_error = error
            return None
        self._run_error = None
        return x1, y1, x2, y2


def submit_policy_box(policy, candidates, default, submit, clear):
    box = policy.choose(candidates, default)
    if box is None:
        clear()
    elif submit(box) is False:
        clear()
        return None
    return box

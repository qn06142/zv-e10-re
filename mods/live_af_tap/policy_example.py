"""Copy this file and edit it while live_af_host.py is running.

Candidates and default are normalized (x1, y1, x2, y2) boxes. Return a
box or None to clear the override. This is trusted Python on the PC.
"""


def choose_box(candidates, default):
    # Edit this to test an alternative, e.g. prefer the rightmost detection:
    # return max(candidates, key=lambda box: box[2], default=None)
    return default

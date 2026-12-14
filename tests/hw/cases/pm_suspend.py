#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""L3: suspend and resume, then confirm the device still works.

From suspend_resume_test_plan.md. The device loses stream sync across suspend,
so the driver deliberately does not advertise SNDRV_PCM_INFO_RESUME -- an
application dying with -ESTRPIPE is the CORRECT outcome, and JT-PM-002 is the
case that checks that. Here the stream is idle, and what is checked is that
the machine comes back and the card is usable without reloading the driver.

This case suspends the machine it is running on. That is worth stating twice:
if the machine does not wake, the run ends here, and the evidence is on the
serial console.

Keyboard or mouse input around the suspend -- even releasing the Enter key
that started the run -- can abort it or wake the machine at once, so the case
waits for the operator's hands to come off first, and fails when the machine
was back before the alarm was due.
"""

import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.normpath(
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")))

from lib.case import Case          # noqa: E402
from lib import alsa, priv         # noqa: E402

# The time until the alarm also covers going down, which takes up to about
# three seconds on a debug kernel, so the machine sleeps less than it was asked
# to. A wake by anything but the alarm leaves far less than this.
MIN_SLEPT_FRACTION = 0.5


def asleep_s():
    """Seconds this boot has spent suspended.

    CLOCK_MONOTONIC stops during suspend and CLOCK_BOOTTIME does not. Wall time
    around the call cannot tell an early wake from a full sleep, because a slow
    resume makes up for the missing sleep.
    """
    return (time.clock_gettime(time.CLOCK_BOOTTIME)
            - time.clock_gettime(time.CLOCK_MONOTONIC))


def main():
    c = Case()
    ok, why = priv.available()
    if not ok:
        c.blocked(f"cannot suspend: {why}")
    c.require_card()

    sleep_s = int(c.params.get("sleep_seconds", 10))
    settle_s = float(c.params.get("settle_seconds", 5))

    before = alsa.substreams(c.card)

    c.progress(f"suspending in {settle_s:g}s -- keep off the keyboard and mouse "
               "until the machine is back")
    time.sleep(settle_s)

    asleep_before = asleep_s()
    t0 = time.time()
    rc, _out, err = priv.rtcwake_mem(sleep_s)
    elapsed = time.time() - t0
    slept = asleep_s() - asleep_before

    if rc == 124:
        c.fail(f"machine did not resume within {sleep_s + 180}s")
        c.done()
    if rc != 0:
        c.fail(f"rtcwake exited {rc}: {(err or '').strip()[:160]}")
        c.done()

    c.metric("cycle_s", round(elapsed, 1))
    c.metric("slept_s", round(slept, 1))

    woke_early = slept < sleep_s * MIN_SLEPT_FRACTION
    if woke_early:
        c.fail(f"machine slept {slept:.1f}s of {sleep_s}s: something other "
               "than the alarm woke it (keyboard or mouse?)")

    # rtcwake returns as soon as the kernel is back; give USB re-enumeration
    # a moment before deciding the card is gone.
    deadline = time.time() + 15
    idx = None
    while time.time() < deadline:
        idx, _ = alsa.find_card()
        if idx is not None:
            break
        time.sleep(0.5)

    if idx is None:
        c.fail("card did not come back after resume")
        c.done()

    # Measured from when the alarm was due, so it means nothing without one.
    if not woke_early:
        c.metric("resume_ms", round((time.time() - t0 - sleep_s) * 1000, 1))

    after = alsa.substreams(idx)
    for kind in ("playback", "capture", "rawmidi"):
        if len(after[kind]) != len(before[kind]):
            c.fail(f"{kind} substreams changed across suspend: "
                   f"{len(before[kind])} -> {len(after[kind])}")

    c.done()


if __name__ == "__main__":
    main()

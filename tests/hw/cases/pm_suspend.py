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

# The RTC alarm has a resolution of one second.
ALARM_TOLERANCE_S = 1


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

    t0 = time.time()
    rc, _out, err = priv.rtcwake_mem(sleep_s)
    elapsed = time.time() - t0

    if rc == 124:
        c.fail(f"machine did not resume within {sleep_s + 180}s")
        c.done()
    if rc != 0:
        c.fail(f"rtcwake exited {rc}: {(err or '').strip()[:160]}")
        c.done()

    c.metric("cycle_s", round(elapsed, 1))

    woke_early = elapsed < sleep_s - ALARM_TOLERANCE_S
    if woke_early:
        c.fail(f"machine was back after {elapsed:.1f}s of a {sleep_s}s sleep: "
               "something other than the alarm woke it (keyboard or mouse?)")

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

#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""L3: JT-RATE-005, an open stream follows the rate the other direction holds.

The device has one sample rate. While one direction holds it, the other may
only offer that rate. The claim comes and goes while both streams are open, so
what is offered has to follow it. Until v6 it was fixed when the stream was
opened: a stream opened while the other direction held a rate was left with no
usable rate once that direction moved on, and one opened earlier was offered
every rate and then refused with EBUSY.

Checked with each direction as the holder, on two streams that stay open
throughout. No data is transferred.
"""

import os
import sys

sys.path.insert(0, os.path.normpath(
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")))

from lib.case import Case          # noqa: E402
from lib import alsa, pcmlib       # noqa: E402

ALL = [44100, 48000, 88200, 96000]


def main():
    c = Case()
    c.require_card()
    device = c.device or alsa.device_name(c.card)
    checks = 0

    def expect(who, when, got, want):
        nonlocal checks
        checks += 1
        c.progress(f"  {when}: {who} is offered {got}")
        if got != want:
            c.fail(f"{when}: {who} is offered {got}, expected {want}")

    for holder_dir in (pcmlib.CAPTURE, pcmlib.PLAYBACK):
        other_dir = 1 - holder_dir
        holder_name, other_name = pcmlib.NAMES[holder_dir], pcmlib.NAMES[other_dir]
        try:
            # opened before the other direction claims a rate
            with pcmlib.Pcm(device, holder_dir) as holder, \
                 pcmlib.Pcm(device, other_dir) as other:
                expect(other_name, "nothing claimed", other.rates(), ALL)
                holder.setup(48000)
                expect(other_name, f"{holder_name} at 48000", other.rates(), [48000])
                holder.hw_free()
                holder.setup(96000)
                expect(other_name, f"{holder_name} moved to 96000",
                       other.rates(), [96000])
                other.setup(96000)
                expect(holder_name, f"{other_name} joined at 96000",
                       holder.rates(), [96000])
                other.hw_free()
                holder.hw_free()
                expect(other_name, f"{holder_name} released", other.rates(), ALL)

            # opened while the other direction holds one
            with pcmlib.Pcm(device, holder_dir) as holder:
                holder.setup(44100)
                with pcmlib.Pcm(device, other_dir) as other:
                    expect(other_name, f"opened with {holder_name} at 44100",
                           other.rates(), [44100])
                    holder.hw_free()
                    holder.setup(48000)
                    expect(other_name, f"{holder_name} moved to 48000",
                           other.rates(), [48000])
                    other.setup(48000)
        except pcmlib.AlsaError as e:
            c.fail(f"{holder_name} as the holder: {e}")

    c.metric("checks", checks)
    c.done()


if __name__ == "__main__":
    main()

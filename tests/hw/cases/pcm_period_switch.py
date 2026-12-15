#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""L3: JT-PCM-013, the hardware pointer keeps pace right after a period change.

jockey3_pcm_hw_params() picks the Ploytec packets per URB ("N") from the
period size, without stopping the URB ring. For up to eight completions the
ring then still holds URBs of the old N. A driver that moves the new N's worth
of data for each of those runs the pointer ahead of real time when N goes up
(playback can underrun within milliseconds of a start) and behind it when N
goes down (capture loses the frames it skips). The public Sashiko review of v6
reported it; see jockey3_urb_at_current_n().

Method: let the idle ring settle at one N, change the period size, start at
once, and compare the frames the pointer moved with the time that passed since
it first moved. The stream is allowed to begin late, as a driver may wait for
the old URBs to drain, but from then on it has to keep the pace.

The window is short: 8 x old N x 0.2 ms. So each switch is repeated, and the
time from hw_params to the running stream is recorded: a start that came after
the first quarter of it leaves too few old URBs to tell, and is not counted.
A host too slow to start within it for any switch tests nothing: the case then
reports blocked, with the fastest start it managed, and not a failure.
"""

import ctypes
import os
import sys
import time

sys.path.insert(0, os.path.normpath(
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")))

from lib.case import Case          # noqa: E402
from lib import alsa, pcmlib       # noqa: E402

BUFFER = 4096                      # frames; 93 ms at 44.1 kHz, so no xrun by itself
WATCH_S = 0.050
SETTLE_S = 0.050
# Frames a packet carries, and the period sizes that select each N.
PACKET = {pcmlib.PLAYBACK: 10, pcmlib.CAPTURE: 8}
PERIOD_FOR_N = {1: 16, 2: 32, 4: 64, 8: 256}
SWITCHES = ((1, 8), (2, 8), (4, 8), (8, 4), (8, 1))


def one_switch(pcm, rate, old_n, new_n, silence):
    """Returns (ms from hw_params to running, worst deviation in frames)."""
    pcm.setup(rate, PERIOD_FOR_N[old_n], BUFFER)
    time.sleep(SETTLE_S)

    t_params = time.monotonic()
    pcm.setup(rate, PERIOD_FOR_N[new_n], BUFFER)
    if pcm.stream == pcmlib.PLAYBACK:
        pcm.write(silence, BUFFER)          # starts by itself at the threshold
    else:
        pcm.start()
    t_start = time.monotonic()

    samples = []
    while time.monotonic() - t_start < WATCH_S:
        before = time.monotonic()
        frames = pcm.avail()
        after = time.monotonic()
        if after - before < 0.0005:         # preempted in between: no use
            samples.append((after, frames))
    pcm.drop()

    moved = [(t, f) for t, f in samples if f > samples[0][1]]
    if not moved:
        raise RuntimeError("the hardware pointer never moved")
    t0, f0 = moved[0]
    worst = max(((f - f0) - rate * (t - t0) for t, f in moved), key=abs)
    return (t_start - t_params) * 1000, worst


def main():
    c = Case()
    c.require_card()
    device = c.device or alsa.device_name(c.card)
    rate = int(c.params.get("rate", 44100))
    repeats = int(c.params.get("repeats", 20))
    silence = ctypes.create_string_buffer(BUFFER * 4 * 3)

    results = []
    for stream in (pcmlib.PLAYBACK, pcmlib.CAPTURE):
        pkt = PACKET[stream]
        for old_n, new_n in SWITCHES:
            # The pointer moves a URB at a time, so one URB either way is
            # normal; allow two for a late completion.
            limit = 2 * max(old_n, new_n) * pkt
            window_ms = 8 * old_n * pkt * 1000 / rate
            starts, devs, missed, tried = [], [], 0, []
            with pcmlib.Pcm(device, stream) as pcm:
                for _ in range(repeats):
                    start_ms, dev = one_switch(pcm, rate, old_n, new_n, silence)
                    tried.append(start_ms)
                    if start_ms > window_ms / 4:
                        missed += 1
                        continue
                    starts.append(start_ms)
                    devs.append(dev)
            over = [d for d in devs if abs(d) > limit]
            name = f"{pcmlib.NAMES[stream]} N {old_n}->{new_n}"
            results.append({
                "switch": name, "counted": len(devs), "missed_window": missed,
                "limit_frames": limit, "over_limit": len(over),
                "worst_frames": round(max(devs, key=abs), 1) if devs else None,
                "start_ms_max": round(max(starts), 2) if starts else None,
                "window_quarter_ms": round(window_ms / 4, 2),
                "fastest_start_ms": round(min(tried), 2) if tried else None})
            c.progress(f"  {name}: {len(devs)}/{repeats} in the window, "
                       f"worst {results[-1]['worst_frames']} frames (limit {limit})")
            # A single late wakeup is this host's business, not the driver's
            if len(over) > max(1, len(devs) // 10):
                c.fail(f"{name}: pointer off by up to "
                       f"{results[-1]['worst_frames']} frames in "
                       f"{len(over)}/{len(devs)} starts (limit {limit})")
            if c.stop_requested():
                break

    c.metric("results", results)
    c.metric("switches_never_in_window",
             sum(1 for r in results if not r["counted"]))
    c.metric("worst_frames", max((abs(r["worst_frames"]) for r in results
                                  if r["counted"]), default=None))
    if not any(r["counted"] for r in results):
        # The host, not the driver: a fast enough machine is what this needs
        fastest = min((r["fastest_start_ms"] for r in results
                       if r["fastest_start_ms"] is not None), default=None)
        widest = max((r["window_quarter_ms"] for r in results), default=0)
        c.metric("fastest_start_ms", fastest)
        c.blocked(f"this host is too slow to test it: no start came within "
                  f"the window (at most {widest:g} ms after hw_params; the "
                  f"fastest took {fastest} ms)")
    c.done()


if __name__ == "__main__":
    main()

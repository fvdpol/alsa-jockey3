# The core series: the driver without stall recovery

Started 2026-11-12. This document records why the driver was split, what the
core line contains, and how to work on it. `docs/patch_series.md` still
describes the series mechanics; only the differences are listed here.

## Why

v5 went out as 13 patches and 8055 lines. Two reviews by Sashiko followed: the
public one on v5 (28 findings) and a local one on v6 (12 findings).

| Patch | Public v5 | Local v6 |
|---|---|---|
| Recover a stalled stream | 9 | 6 |
| Watchdog for mid-stream stalls | 5 | 1 |
| Power management | 3 | 5 |
| Rate switching, MIDI | 6 | 0 |
| Everything else | 5 | 0 |

- 29 of the 40 findings are in the recovery ladder, the watchdog, or the way
  suspend has to work around them.
- Fixing the v5 findings added state (a reset work item, a backoff, a cap on
  futile resets, a wait helper). The next review found 12 new items in that
  added code.
- None of the findings is on the normal streaming path.
- The rate-change stall that recovery was first written for has since been
  root-caused and fixed (`5505b28`: 0 resets over 20,000 rate changes on
  x86_64, 4,000 on arm64). Recovery is no longer needed for rate switching.

Decision (Frank, 2026-11-12): land the driver first, with correctness and
robustness as the priority. Recovery is a reliability improvement for erratic
hardware and comes back later as a follow-up series.

## What changed

| | Full driver (`main`) | Core (`core`) |
|---|---|---|
| `jockey3.c`, lines | 4726 | 2914 |
| `jockey3.c`, code lines | 2153 | about 1480 |
| Series, lines added | 8055 | 6176 |
| Patches | 13 | 13 |

Removed:

- the recovery ladder (URB restart, then USB reset) and its three callers:
  `.prepare`, `.hw_params` after a rate change, and the watchdog;
- the reset work item, `reset_done`, `reset_rc`;
- the reset budget, the futile-reset cap, the watchdog backoff;
- the liveness timestamps and every `ktime_get_mono_fast_ns()` call;
- `start_grace_ms`, so the driver has no module parameter of its own;
- the `RESETTING` and `SUSPENDED` flags; `DISCONNECTED` is the only one left;
- `jockey3_start_urbs_failed()`; `jockey3_start_urbs()` logs its own failures.

Kept, in a smaller form:

- **Stall detection.** See the next section.
- **`pre_reset`/`post_reset`.** Reduced to "report an xrun, stop the URBs" and
  "bring the device up". They exist so a reset started from outside (usbfs)
  keeps the card instead of rebinding the driver. The driver never resets the
  device itself.
- **Suspend and resume.** D3hot/D0 around stop and bring-up. All the code that
  kept a ladder away from a suspended device is gone with the ladder.
- **`rate_mutex`.** It now arrives with rate switching, where its name fits.
  The rule is: every stop and start of the rings after probe runs under it.
  That also puts the probe error path under it, which was local finding PVF4.

One unrelated change rode along because the line was being rewritten anyway:
"Cannot change rate ... while the other stream holds" is `dev_dbg()` now. Any
PCM client could repeat it as a `dev_err()`.

## Stall detection

`jockey3_stall_work()` runs once a second for as long as the URBs are meant to
flow.

- Each completion handler counts the URBs that completed with data, under the
  stream lock it already takes.
- A tick that finds the count unchanged marks the direction stalled.
- On the first such tick the driver logs one `dev_err()` and reports an xrun
  on a running stream.
- `.prepare` returns `-EIO` while the direction is stalled.
- A tick that finds completions again clears the mark and logs one
  `dev_info()`. `jockey3_start_urbs()` clears it too.
- A direction that already gave up after 8 consecutive URB errors is marked
  stalled without a second log line. That is also what an unplug looks like
  until the hub notices.

The work takes only the stream spinlocks and the ALSA stream lock, never
`rate_mutex`. So `jockey3_stop_urbs()` cancels it synchronously, even with the
mutex held, and the work never sees a ring that was stopped on purpose. That
removes the non-sync cancel and the re-check rules the watchdog needed.

Detection takes one to two seconds. The old watchdog used 20 ms because it had
to recover before the ALSA core timed out; a check that only reports has no
such deadline.

## What the core driver does not do

| Situation | Full driver | Core |
|---|---|---|
| Device wedged, all endpoints dead (issue #26) | reset, usually recovers | logs the stall; replug |
| Stream stalls mid-performance | restart or reset within about 0.5 s | xrun, then `-EIO`; replug or change rate |
| A stream does not start after a rate change | ladder | reported within 2 s |
| Reset from usbfs | card kept | card kept |
| Suspend and resume | streams restart | streams restart |

What restarts a stalled ring in core: a rate change, a suspend and resume
cycle, a reset from usbfs, or a replug. Each goes through the full
initialization sequence.

## Branches

| Branch | Repository | What it is |
|---|---|---|
| `main` | this one | the full driver, with recovery. Base of the future follow-up series |
| `series/v6` | this one | the full driver as 13 patches. Frozen unless the core plan is dropped |
| `core` | this one | `main` plus the commits that slim the driver. Development happens here |
| `series/v6-core` | this one | the core driver as 13 patches, on the same setup commit `475e468` |
| `jockey3-v6-core` | `~/sound` | the export of `series/v6-core` on `origin/for-next` |

Patches 1 to 7 started as the same commits as in `series/v6`; folds 3 and 4
have changed them since.

| # | Patch | Compared with v6 |
|---|---|---|
| 1-7 | probe, streams, playback, capture, KUnit, codec, coalescing | cleanups only (folds 3 and 4) |
| 8 | Report a stalled stream | new; replaces "Recover a stalled stream" and the watchdog |
| 9 | Add sample rate switching | no check or recovery after the change; adds `rate_mutex` |
| 10 | Add MIDI support | two recovery re-arm calls dropped |
| 11 | Add power management | stop, bring-up, D3hot/D0 only |
| 12 | Keep the card across a device reset | new; the reduced `pre_reset`/`post_reset` |
| 13 | Add driver documentation | "Stall detection" replaces the recovery and watchdog sections |

## Working on it

The rules of `docs/patch_series.md` apply with `core` in the place of `main`:

```sh
# fix on core, one commit, then fold into the patch that introduces the code
python3 tests/build/series/fold-patch.py <core-commit> <k> --branch series/v6-core --dry-run
python3 tests/build/series/fold-patch.py <core-commit> <k> --branch series/v6-core
bash tests/build/export-series.sh --branch jockey3-v6-core --expect-repo core 475e468..series/v6-core
bash tests/build/gate-series.sh origin/for-next..jockey3-v6-core
SERIES=origin/for-next..jockey3-v6-core bash tests/build/build_module_series.sh <target> --patch 13 --manifest
```

- A fix to code both lines share goes on `main` and on `core`. Cherry-pick it;
  do not merge the branches.
- `tests/hw/lib/rules.yaml` on `core` fails a run on the new stall line and
  counts the "completing URBs again" line. The rules for the recovery messages
  are still there and simply never match.

## Open points

1. **Hardware.** Done on the prod and debug kernels, see "Hardware results".
   Still to run: the injection module on the debug kernel, a usbfs reset with
   a stream running, the manual cases.
2. **Cases that expect recovery.** Some catalog entries list the old recovery
   messages under `expect_dmesg`. They are allowances, never match on core,
   and are needed again when recovery returns, so they stay.
3. **`pre_reset`/`post_reset` or nothing.** Dropping both would save another
   50 lines; the USB core would then rebind the driver on a reset. Kept for
   now because the card surviving a reset is behavior users of v5 testing
   builds already have.
4. **The follow-up series.** Not designed yet. The review list
   (`hardening-review-1112.md` in the workspace, item B2) suggests that only
   one work item should run ladders, with the ioctls waiting on it. The stall
   check in core is the natural place for it to attach.
5. **The rest of the review list**, state on 2026-11-13:

   | Item | State |
   |---|---|
   | C1 `ktime_get_mono_fast_ns()` | gone with the recovery code |
   | C2 `xfer_buf` | done: the helpers use stack buffers |
   | C3 PM warning on resume | not seen in any run since 2026-10-20, with either driver; no change |
   | C4 unratelimited logs | done by the diet: the rate refusal is `dev_dbg()`, prepare logs nothing |
   | C5 `MODULE_SOFTDEP` | done |
   | C6 `runtime->delay` | left for a follow-up: the PCM core uses it in its pointer checks, so it wants a latency measurement on hardware |
   | C8 unused argument, forward declarations | done |
   | C9 duplicated callback code (about 150 lines) | open; a refactor of the hot path needs a full hardware regression |
   | C10 named frame sizes | done; the rest was in removed code |
   | D comments | policy (Frank, 2026-11-13): the comments stand in for the device specification that does not exist, so what explains the device or a decision stays; only repetition and history go. One pass done on that basis (14 places, 32 lines net). The `re/` references and the `dev_dbg()` traces stay |
   | "deferring recovery" | done; the rule on `core` and `main` matches both wordings |

## Decision: a stall is reported, not repaired (2026-11-13)

The debug-kernel run produced a real capture stall that lasted until the next
rate change (see "Hardware results"). Frank decided to keep this for the first
submission and not add even a small restart on prepare. A stalled stream stays
dead until a rate change, a suspend and resume cycle or a replug.

For the cover letter, addressed to Takashi and anyone who saw v1 to v5:

- The stall recovery of the earlier versions (watchdog, restart and reset
  ladder) is gone on purpose, to make the driver basic and reviewable. Most of
  the review findings on v5 were in that code.
- What remains is detection: a stall is reported once, the stream gets an
  xrun, and prepare fails with `-EIO`.
- The limitation is stated plainly, with the one stall seen in testing (debug
  kernel, KASAN, playback at one packet per URB) as the example.
- A recovery mechanism is intended as a follow-up series once this one is in.

The rst already says that the driver does not recover and what restarts the
streams. It makes no promise about a follow-up, which belongs in the cover
letter only.

## Hardware test plan

What changed is confined to stall handling, rate change, suspend and reset, so
those are the cases that matter. In order:

1. Load the tip module and run `smoke`. Probe, streaming and unload must be
   unchanged.
2. `functional`, watching the rate-change cases: with no check after the
   change, any stream that fails to start now shows as a stall line within two
   seconds instead of a silent recovery.
3. `JT-PM-001`: suspend and resume with streams open.
4. A usbfs reset with a stream running: the card must stay, the stream gets an
   xrun and plays again after re-prepare.
5. Unplug with a stream open: no stall line expected, only the give-up line.
6. Provoke a stall with the injection module (see below; a power cut is a
   disconnect, not a stall): one `dev_err()`, an xrun,
   then `-EIO` from prepare.

## Hardware results

All on the rig `alsa-test`, kernel `7.3.0-rc7-alsa-prod+ #11` (x86_64, prod
config), 2026-11-13.

| What | Module (build-id) | Result |
|---|---|---|
| `functional` profile | tip, `a87e6c1c` | 25 pass, 5 pending (manual cases), 5 skip. No stall line, nothing unclassified. Run `20261113T013112Z-functional`. |
| `JT-RATE-004` with a mains cut in cycle 3 | tip, `a87e6c1c` | The case failed only because the card did not reappear within 8 s. A mains cut is a USB disconnect, so it does not exercise stall detection. Run `20261113T022425Z-functional`. |
| Stall detection, playback and capture | injection, `54650a13` | Behaved as designed: stall line, xrun, `-EIO` from prepare, and the "completing URBs again" line when the stall ends. |

The injection module is `core` plus one commit on `test/core-stall-injection`
that adds an `inject_stall` module parameter. It is never part of a series. It
makes the completion handlers ignore or drop completions, so it proves the
detection code path but not how the device and host controller behave in a
real stall, which cannot be provoked on demand.

### Debug kernel

`functional` on `7.3.0-rc7-alsa-debug+ #5` (KASAN, lockdep, kmemleak), tip
module `ee3bc9b6`, run `x86_64-debug/20261113T225619Z-functional`: 17 pass,
4 pass with xruns, 4 fail, 4 pending, 6 skip. No KASAN, lockdep or
sleep-in-atomic report.

- **A real capture stall, the first one seen on core.** During `JT-PCM-010`,
  with playback at one packet per URB and hundreds of underruns, the capture
  ring stopped: one `Capture stream stalled` line at 1383.13 s and no
  "completing URBs again" line after it. Capture stayed dead for about four
  minutes, so every capture step of `JT-PCM-010` failed in `hw_params` with
  `-EIO`. That is the designed behavior, and it is why the case failed. The
  rate change at the start of the next cases restarted the rings and capture
  worked again. The full driver showed capture stalls of 2 to 16 s in the same
  case on this kernel (run `20261021T233958Z-functional`) and restarted its
  way out of them, so the trigger is not new; what is new is that nothing
  recovers it.
- `JT-RATE-001` failed on the capture clock at 88200 Hz (82452 Hz measured).
  The full driver failed the same way on this kernel (82550 Hz, same October
  run), so this is not from the core change.
- `JT-MIDI-001` and `JT-MIDI-002` failed for lack of an operator answer.
- kmemleak reported 133 suspected leaks. This is the known baseline of this
  machine (134 in the October runs with the full driver); an earlier analysis
  attributed it to the HP BIOS, not to the driver.

### Debug kernel, final tip

Module `fa896064` (after folds 3 and 4), same kernel, run
`x86_64-debug/20261114T010154Z-functional`: 18 pass, 4 pass with xruns, 3 fail,
4 pending, 6 skip, nothing unclassified. No KASAN or lockdep report and no
stall line during the run.

- `JT-PCM-010` passes this time, so the capture stall it showed before is
  intermittent.
- `JT-RATE-001` failed on the capture clock again, at 96000 Hz this time. It is
  the only failure not explained by a missing operator.

### An idle capture stall (2026-11-14)

The rig was left running after that run, module loaded, no stream open. At
06:07:11, about four and a half hours after the run ended, the driver logged
`Capture stream stalled`. Nothing else was logged around it: no URB error, no
USB event, no resume. There was no "completing URBs again" line up to
2026-12-13, so capture was dead for 29 days.

A passive two-second usbmon capture on 2026-12-13, still in that state:

| Endpoint | Traffic |
|---|---|
| `0x05` playback | 2246 URBs submitted and completed, all status 0 |
| `0x86` capture | none: no completion, no error, no submission |
| `0x83` MIDI in | none, which is normal with no controls moved |

An xHCI debugfs dump taken in the same state shows endpoint `0x86` in the
`running` state with no error count, and the enqueue and dequeue pointers of
its ring 8 TRBs apart: all 8 capture URBs are queued and waiting for data. The
driver and the host did not lose them. That points at the device, which stopped
answering on this endpoint only. It is not proof: a controller that stopped
scheduling the endpoint would look the same.

A rate change ended it. The first `arecord` at 44100 Hz after the dump ran at
once, and so did 48000, 88200 and 96000 Hz. usbmon showed `0x86` completing
again after that.

Seen once, on the debug kernel. What it changes: a stall does not need xrun
load or a running stream. A device that was left plugged in can have no capture
when it is next opened at the same rate, until one of the events listed above
restarts the rings.

### Notebook, rebased tip (2026-12-13)

Dell Latitude 5540, i7-1370P, Debian 13, docked, kernel `7.4.0-rc6`, series tip
`53eda022487b`. The firmware has no S3, so suspend here is s2idle. The manual
cases ran for the first time.

| Run | Module (build-id) | Result |
|---|---|---|
| `x86_64-prod/20261213T184941Z-functional` | `8f465e5f` | 30 pass, 5 skip, 0 fail. No stall line. |
| `x86_64-debug/20261213T205732Z-functional` | `e4ffaeb9` | 28 pass, 6 skip, 1 fail. No stall line, no KASAN or sleep-in-atomic report. **No lockdep coverage**, see below. |

- The one failure is `JT-MIDI-001`: the operator was not at the device in time.
- **Lockdep was already off when the driver was loaded.** It reported a
  possible circular dependency between `pci_rescan_remove_lock` and the pciehp
  `reset_lock` 20 s into boot, when a Thunderbolt port found no card after
  resume. That is PCI hotplug code (`pciehp` against `acpiphp`); the driver was
  loaded at 241 s. Lockdep turns itself off at its first report, so this run
  says nothing about the driver's locking.
- The lockdep result for this driver is therefore still the EliteDesk run
  `x86_64-debug/20261114T010154Z-functional`. Its module `fa896064` has the
  same `srcversion` as `e4ffaeb9` (`7B11D025BAF9A00A0A2CBAF`), so the driver
  source is the same, but the kernel was 7.3.0-rc7. The manual cases (suspend
  during playback, unplug, replug) have no lockdep coverage on either machine.
- kmemleak reported 6 suspected leaks (`kmemleak.txt` in the run folder). All
  six are ACPI parser objects allocated while `iwlwifi` probed at boot, not
  driver memory.
- The manual cases are in `dmesg-manual.txt`, since the run's own log ends at
  `JT-PM-001`. Suspend with playback running slept about 15 s in s2idle with no
  driver message. The unplug pulled the whole hub, gave only the expected -71
  and -108 URB lines, and the card came back on replug.
- `JT-PM-001` slept about 10 s of the 10 s asked, the first real use of its
  early-wake check.
- `JT-RATE-001` passes on this debug kernel: 100 changes, 0 xruns. The
  EliteDesk had 63 xruns and a capture clock failure there. `JT-PCM-010` still
  has xruns at short periods (up to 120 frames playback, 64 capture), far more
  than on the prod kernel. Playback had no audible glitches on the debug
  kernel (Frank), unlike on the EliteDesk.

#### Attempts to get lockdep coverage on the notebook

Booting with `acpiphp.disable=1` avoids the PCI hotplug report, and lockdep is
still on when the driver is loaded. The next limit is its dependency table
(`CONFIG_LOCKDEP_BITS=15`, 32768 entries): this machine uses 30930 of them
right after boot, before the driver is loaded.

| Run (debug, `e4ffaeb9`) | Covered by lockdep, no report | Table full |
|---|---|---|
| `20261213T220110Z-functional` | `JT-PROBE-001` x5, `JT-PROBE-002` (50 bind cycles) | in the first replug of `JT-PROBE-003`; the runner stopped there |
| `20261213T230407Z-functional` | module load and first probe | 0.2 s into the suspend of `JT-PM-002`, in the USB hub suspend code |

Neither run covered suspend, unplug or replug. That needed a kernel with larger
tables, see the next section.

The suspend in the second run was aborted: the xHCI controller returned -16
and the machine never slept. The Jockey was reset on resume without any driver
message, but the suspend result to rely on is the one in
`20261213T205732Z-functional`, which slept about 15 s. Unplug and replug in
the second run were clean.

#### Full run with lockdep (2026-12-13 evening, local time)

`x86_64-debug/20261214T003131Z-functional`, the same module `e4ffaeb9`, debug
kernel `#8`: same source and config as before except for lockdep tables four
times as large. Booted with `acpiphp.disable=1`.

**29 pass, 6 skip, 0 fail, and lockdep was still on after the last manual case**
(35942 of 131072 dependencies used) without a report. So this run covers the
driver's locking on 7.4.0-rc6 for every case in the profile that can run here,
including unplug, replug and suspend during playback.

- No stall line and no KASAN report, in the runner's log or in
  `dmesg-manual.txt`, the whole boot's kernel log up to shutdown, saved from the
  journal afterwards. That log covers the manual cases.
- It has one lockdep report, 13 minutes after the last test, on the way to
  shutdown with the dock already unplugged: `pciehp` removing the dock's PCI
  bridges (`reset_lock` against `pci_rescan_remove_lock`). The driver is not in
  it. It also shows that lockdep was on until then.
- `JT-RATE-001`: 100 changes, 0 xruns.
- `JT-PM-002` really slept, 14.5 s of 15 s.
- `JT-PM-001` passed but should not count as a sleep test: something woke the
  machine after 0.5 s. The case missed it because the resume was slow; it now
  measures the real sleep time. The driver did go through a complete suspend
  and resume.

The run before it, `20261213T233537Z-functional`, was cut off in `JT-RATE-001`.
The desktop suspended the notebook by itself while the test was writing to NFS,
and the suspend hung on that write with the network already down. The driver is
in none of the blocked tasks.

#### Raspberry Pi 4: 20,000 rate changes (night of 2026-12-13)

First run of the core driver on ARM. Raspberry Pi 4 Model B, kernel
`7.4.0-rc6-alsa-prod-rpi-v8`, series tip `53eda022487b`, module `fea2678f`.
`arm64-prod/20261214T024701Z-functional`, `JT-RATE-003` with
`iterations_per_run=5000`: all four rates in random order, 8.6 hours.

**Pass: 20,000 of 20,000 changes with both streams running afterwards.**

- No stall line, no xrun, no URB error; the driver logged nothing after probe.
- Capture delivered every requested frame after every change, and its startup
  time did not drift over the night (0.24 to 0.31 s).
- The case does not measure the sample rate itself, because it records only 1 s
  per change. The time each recording took rules out a mix-up with the
  neighboring rate on any single change: 44.1/48 or 88.2/96 kHz would shift it
  by at least 0.08 s, the largest deviation in that direction was 0.053 s.
  `JT-RATE-001` in the functional suite is the case that measures it.
- The change was always made by the capture stream.

#### Raspberry Pi 4: functional suite (2026-12-14)

`arm64-prod/20261214T160417Z-functional`, same kernel, module and boot as the
endurance run. Production config only, so no KASAN and no lockdep here. The
kernel log including the manual cases is in `dmesg-manual.txt`.

**27 pass, 7 skip, 1 fail, and the fail is not the driver's:** `JT-MIDI-001` saw
4 of the 5 button presses it wants because the operator was late at the device.
MIDI input worked.

- No stall line, no kernel warning, 0 xruns in `JT-RATE-001`.
- `JT-RATE-001`: 100 changes, the measured rate within 0.1% on both streams.
- Unplug during playback and replug: clean, the card came back.
- Skipped: suspend (2 cases, disabled on this target), the build cases and KUnit
  (this is not a build host).

Not yet run: the injection module on the debug kernel, a usbfs reset.

### v7 candidate on the Raspberry Pi 4 (2026-12-14)

Same kernel `7.4.0-rc6-alsa-prod-rpi-v8`, production config. Driver: `core` at
`262ae87` (the fixes for the public Sashiko review of v6, F1-F11, plus the
codec changes), build-id `1d71e6af`; injection module `ac1627bc`
(`test/core-v7-injection`).

| What | Module | Result |
|---|---|---|
| `JT-PCM-013`, `JT-RATE-005` on v6 | `fea2678f` | Both fail, as they should: the pointer off by up to 519 frames after an N switch (limit 160), and the open stream not following the held rate. Run `20261214T221114Z-functional`. |
| The same two on v7 | `1d71e6af` | Both pass: worst 88 frames playback, 65 capture; 14 rate checks. Run `20261214T225058Z-functional`. |
| `functional` profile | `1d71e6af` | 30 pass, 7 skip (suspend, build cases, KUnit), nothing unclassified. Run `20261214T225313Z-functional`. |
| `JT-RATE-004` | `1d71e6af` | 6 power-cut cycles, the card back each time. Run `20261214T235335Z-functional`. |
| F3: a direction that gave up | `ac1627bc` | 16 of 16 checks, see below. |

`JT-PCM-010` had 7 of 9 capture sizes free of xruns, against 8 on v6; this
machine has had 6 to 8 since August. The one here was at 16 frames per period.

The F3 check is `tests/codec/build/inject/giveup_test.py` in main's checkout,
git-ignored and not part of the suite: it makes every URB of one direction fail
with `-EPROTO` through `inject_stall`. For each direction:

- a running stream gets its xrun after 12 to 15 ms, when the direction gives up
  (v6 waited for the next tick, up to 2 s);
- prepare then fails with `EIO` at once, 3 s later, and 3 s after the fault is
  switched off again;
- a stream prepared before the fault cannot start (`EIO`); v6 started it, and
  it hung;
- a rate change brings the direction back.

A first run reported a failure for the start on playback; that was the script.
A write that starts the stream returns the frames it copied even when the start
fails (`__snd_pcm_lib_xfer()`), so the error never reached it. The stream did
not run.

**Found on the way: playback giving up takes capture with it.** In both runs,
1.8 s after playback gave up, the stall check reported `Capture stream stalled`,
although only playback had the fault. With a tick every second, capture stopped
within 0.8 s of the give-up. The device stops sending capture data
when the playback stream stops, which fits the earlier finding that the
playback stream drives the device's state machine for capture
(`re/jockey3_hardware.md`, the open hypothesis of 2026-10-21). That is what the stall check is
for, and a rate change restarted both. It means one more way to reach a capture
stall in the field: any playback failure that ends the playback ring.

Not run on v7: a debug kernel with lockdep, a usbfs reset, the Pi 1 and i386.

### v7 candidate on the Raspberry Pi 1B+ (2026-12-15)

Kernel `7.4.0-rc6-alsa-prod-rpi-v6` (armhf, dwc2 host controller), production
config, a small run. Driver: the same `262ae87`, build-id `448f8688`; injection
module `eeb87257`.

| What | Result |
|---|---|
| `smoke` profile, run `20261215T004113Z-smoke` | 12 pass, 1 fail. The fail is `JT-RATE-001`: one of 12 measurements read the playback clock at 38660 Hz. That measurement had 2 playback underruns, and the pointer stopped twice and restarted from zero; the other 11 were within 1.1%. The device can only run at its four rates, so this is the host: the single 700 MHz core feeds `aplay`, `arecord` and the case's own polling. The Pi 1 soak in September (driver `8967dbcc`) failed the same way in about 1 run in 7, always with underruns. Kernel log clean. |
| `JT-RATE-005`, run `20261215T005530Z-functional` | pass, 14 checks |
| `JT-PCM-013`, same run | Tested nothing: no start came within the first quarter of the drain window (0.45 to 3.6 ms) in 200 tries, because Python and libasound are too slow for it on this machine. Reported as a fail; it should be "blocked". |
| F3: a direction that gave up | 16 of 16 checks; xrun after 25 ms (playback) and 15 ms (capture). Capture stalled 1.6 s after playback gave up, as on the Pi 4. |

### v7 candidate on i386 (2026-12-15)

The i5-6500 booted 32-bit: kernel `7.4.0-rc6-alsa-prod+` (i686, xhci),
production config. Driver: `core` at `4a25765`, build-id `7a0e1d59`. Its code
is the same as `262ae87`: since then only comments in `ploytec_codec.c` have
changed. This is the 32-bit codec variant on x86. The suite came from main at
`a9a7708`, with both fixes made after the Pi 1 run.

| What | Result |
|---|---|
| `functional` profile, run `20261215T013225Z-functional` | 24 pass, 1 pass with xruns, 5 skip (build cases, KUnit), 7 left for a human. Nothing unclassified, and nothing unexpected in the kernel log. |
| `JT-PCM-013` | pass. Worst 81 frames playback and 65 capture (limit 160). Every switch counted 20 of 20 starts, and the fastest start took 0.11 to 0.13 ms. |
| `JT-RATE-005` | pass, 14 checks |
| `JT-RATE-001` | 100 rate changes, no stalls, no resets. Every judged measurement was within 0.7% (ratios 0.993 to 1.001). Two capture measurements, at 96 kHz and 88.2 kHz, each had one xrun in steady state. They were left unjudged, as the fix made after the Pi 1 run now does. |
| `JT-PCM-010` | 9 of 9 sizes free of xruns in each direction (the Pi 4 had 7 of 9 for capture) |
| `JT-PM-001` | Suspend to S3 and resume: pass. The kernel log shows nothing from the driver. This case is disabled on the Pis, so this was the first suspend test of v7. |
| `JT-AUDIO-005` | 3 power cycles while streaming, audio back each time. Each cut made all three directions give up after 8 `-EPROTO` errors before the disconnect arrived, as on the Pi 4. |

An earlier run, `20261215T012207Z-functional`, failed 15 cases at opening the
card. That was the host: the user was not in the `audio` group on the 32-bit
install, and the driver log was clean.

Still not run on v7: a debug kernel with lockdep, and a usbfs reset.

### v7 candidate on the notebook, debug kernel with lockdep (2026-12-15)

Dell Latitude 5540 (i7-1370P), docked, debug kernel `7.4.0-rc6-alsa-debug+ #8`
(KASAN, lockdep with the larger tables, kmemleak), booted with
`acpiphp.disable=1`. Driver: the same code as on the other machines, build-id
`c0602478`.

| What | Result |
|---|---|
| `functional` profile, run `20261215T194239Z-functional` | 30 pass, 6 skip, 1 fail. The fail is `JT-PM-001`: the mouse woke the machine after 1 s. |
| `JT-PM-001` again, run `20261215T201023Z-functional` | pass: slept 9.3 s in s2idle, no driver message on resume |
| Manual cases, `dmesg-manual.txt` in the first run's folder | Suspend during playback (`JT-PM-002`): 25 s in s2idle, no driver message. Unplug during playback (`JT-HOTPLUG-001`): the expected `-71` and `-108` URB lines, as in the 12-14 run. Replug (`JT-HOTPLUG-002`): the card came back. |
| lockdep | No report in the whole boot's log, and `debug_locks` was still 1 after the manual cases, so lockdep was on for all of it. |
| KASAN | No report. |
| kmemleak | 6 suspects, 56 bytes each: ACPI parser objects from the `_DSM` call in `iwlwifi`'s probe, which ran at 95 s, beside the driver's load. None mentions the driver. The same as in the 12-13 and 12-14 runs on this machine (`kmemleak.txt`). |

Within the profile:

- `JT-RATE-001`: 100 changes, no stall. `JT-RATE-005` passes.
- `JT-PCM-013` passes, but this kernel is too slow for the switches from N 1 and
  2 to 8: no start came within the window there (0 of 20 counted, both
  directions). The other switches were counted; i386 and the Pi 4 covered all
  ten.
- `JT-PCM-010` playback at 10 frames per period had 574 xruns, the debug
  kernel's speed at the smallest period. The case reports it as information.
- `JT-AUDIO-005`: 3 power cuts while streaming; every direction gave up after
  8 errors, and the audio came back each time.

An earlier start, `20261215T194215Z-functional`, stopped at `JT-PROBE-001`:
the module was in use, so it could not be unloaded. The first full run then
began with the driver unloaded, and the runner's device recovery loaded it
before the first hardware case. Every case reports `c0602478`.

**usbfs reset with a stream running** (same boot, lockdep on): `usbreset
200c:1037` while `aplay` played to `hw:RJ3,0`. The card stayed. The audio
paused for a fraction of a second and went on where it stopped; `aplay`
reported one underrun ("at least 0.155 ms long") and prepared the stream again
by itself. The kernel log has only the hub's `reset high-speed USB device`
line: the driver logs nothing on a reset that succeeds, and lockdep reported
nothing. This is what `pre_reset`/`post_reset` are for: an xrun, the URBs
stopped and the device brought up again, without rebinding the driver.

With this, every check in the hardware test plan above has run on v7. The
injection module has not run on a debug kernel; it is optional, since the
give-up path also ran for real on every power cut of `JT-AUDIO-005`.

### Sashiko fixes A and B on the notebook, debug kernel with lockdep (2026-12-15)

Two changes after the run above, both from the public Sashiko review of v6:
an idle playback URB is filled with silence after the stream lock is dropped
(38e9389, folded into patch 3), and `midi_lock` is taken once per playback URB
instead of once per packet, with `lockdep_assert_held()` in the byte helper
(3a44bf9, folded into patch 10). Driver at 3a44bf9, build-id `44eba37e`, built
through the kernel test branch commit `fa88d6c51e96`. Same machine and the same
boot of debug kernel #8 as the run above.

| What | Result |
|---|---|
| `functional` profile, attended, run `20261216T000814Z-functional` | 31 pass, 6 skip (build host cases, and `JT-AUDIO-003`, disabled on this target), no fail. The manual cases were done in the same run: `JT-AUDIO-001`, `JT-PM-002`, `JT-HOTPLUG-001`, `JT-HOTPLUG-002`. |
| `JT-MIDI-007`, run `20261216T003529Z-functional` | pass: 30 min of MIDI OUT, 4,045,824 bytes, 2247.5 B/s, no write failure, no URB stall. The 09-22 run gave 2247.6 B/s with the same byte count. |
| lockdep | No report in the whole boot's log, and `debug_locks` was still 1 at the end. The new `lockdep_assert_held()` ran on every MIDI byte sent. |
| KASAN | No report. |
| kmemleak | The same 6 `iwlwifi` ACPI suspects as in the run above, from 15:55, before either run. |

Within the profile:

- `JT-MIDI-004`: 2495 to 2497 B/s at all four rates, no write failure, no URB
  stall. The run above gave the same numbers.
- `JT-MIDI-001` and `JT-MIDI-002` pass: controller events came in, and the
  LEDs followed what was sent.
- `JT-RATE-001`: 100 changes, no failure.
- `JT-PCM-013` and `JT-PCM-010`: the same pattern as in the run above. This
  kernel is too slow for the switches from N 1 and 2 to 8 to be counted, and
  playback at 10 frames per period has xruns (944 this time).
- `JT-AUDIO-005`: 3 power cuts while streaming, and the audio came back each
  time. The `-71` URB lines in the log come from these cuts.

The manual unplug gave the expected `-71` and `-108` URB lines, and on replug
the card came back. Suspend during playback (`JT-PM-002`) left no driver
message. The `usb 3-2.1.3.1.2` enumeration errors in the log come from another
device on the dock.

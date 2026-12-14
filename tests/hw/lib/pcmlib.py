# SPDX-License-Identifier: GPL-2.0-or-later
"""A minimal libasound binding for cases that need exact hw_params and timing.

aplay and arecord round what they are asked for and take tens of milliseconds
to start; the cases that use this look at what happens in the first few
milliseconds, or at what a refinement offers. Nothing here rounds.
"""

import ctypes
import ctypes.util

PLAYBACK = 0
CAPTURE = 1
CHANNELS = {PLAYBACK: 4, CAPTURE: 6}
NAMES = {PLAYBACK: "playback", CAPTURE: "capture"}
RW_INTERLEAVED = 3

_ULONG = ctypes.c_ulong
_P = ctypes.c_void_p


class AlsaError(Exception):
    def __init__(self, what, rc, text):
        super().__init__(f"{what}: {text} ({rc})")
        self.rc = rc


def _load():
    lib = ctypes.CDLL(ctypes.util.find_library("asound") or "libasound.so.2")
    lib.snd_strerror.restype = ctypes.c_char_p
    for name, args, res in (
            ("snd_pcm_open", [ctypes.POINTER(_P), ctypes.c_char_p,
                              ctypes.c_int, ctypes.c_int], ctypes.c_int),
            ("snd_pcm_hw_params_set_access", [_P, _P, ctypes.c_int], ctypes.c_int),
            ("snd_pcm_hw_params_set_format", [_P, _P, ctypes.c_int], ctypes.c_int),
            ("snd_pcm_hw_params_set_channels", [_P, _P, ctypes.c_uint], ctypes.c_int),
            ("snd_pcm_hw_params_set_rate", [_P, _P, ctypes.c_uint, ctypes.c_int],
             ctypes.c_int),
            ("snd_pcm_hw_params_test_rate", [_P, _P, ctypes.c_uint, ctypes.c_int],
             ctypes.c_int),
            ("snd_pcm_hw_params_set_period_size", [_P, _P, _ULONG, ctypes.c_int],
             ctypes.c_int),
            ("snd_pcm_hw_params_set_buffer_size", [_P, _P, _ULONG], ctypes.c_int),
            ("snd_pcm_hw_params_malloc", [ctypes.POINTER(_P)], ctypes.c_int),
            ("snd_pcm_hw_params_any", [_P, _P], ctypes.c_int),
            ("snd_pcm_hw_params", [_P, _P], ctypes.c_int),
            ("snd_pcm_hw_params_free", [_P], None),
            ("snd_pcm_hw_free", [_P], ctypes.c_int),
            ("snd_pcm_start", [_P], ctypes.c_int),
            ("snd_pcm_drop", [_P], ctypes.c_int),
            ("snd_pcm_close", [_P], ctypes.c_int),
            ("snd_pcm_avail", [_P], ctypes.c_long),
            ("snd_pcm_writei", [_P, _P, _ULONG], ctypes.c_long),
            ("snd_pcm_format_value", [ctypes.c_char_p], ctypes.c_int)):
        fn = getattr(lib, name)
        fn.argtypes, fn.restype = args, res
    return lib


class Pcm:
    """One open substream. Use as a context manager."""

    _lib = None

    def __init__(self, device, stream):
        if Pcm._lib is None:
            Pcm._lib = _load()
        self.lib, self.stream = Pcm._lib, stream
        self.h = _P()
        self.check("open", self.lib.snd_pcm_open(
            ctypes.byref(self.h), device.encode(), stream, 0))

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.lib.snd_pcm_close(self.h)

    def check(self, what, rc):
        if rc < 0:
            raise AlsaError(f"{NAMES[self.stream]} {what}", rc,
                            self.lib.snd_strerror(rc).decode())
        return rc

    def _params(self):
        p = _P()
        self.check("hw_params_malloc",
                   self.lib.snd_pcm_hw_params_malloc(ctypes.byref(p)))
        self.check("hw_params_any", self.lib.snd_pcm_hw_params_any(self.h, p))
        return p

    def rates(self, candidates=(44100, 48000, 88200, 96000)):
        """The rates the driver offers this substream right now."""
        p = self._params()
        try:
            return [r for r in candidates
                    if self.lib.snd_pcm_hw_params_test_rate(self.h, p, r, 0) == 0]
        finally:
            self.lib.snd_pcm_hw_params_free(p)

    def setup(self, rate, period=256, buffer=4096):
        """Exact hw_params; libasound also prepares the stream."""
        p, lib, h = self._params(), self.lib, self.h
        try:
            self.check("access", lib.snd_pcm_hw_params_set_access(h, p, RW_INTERLEAVED))
            self.check("format", lib.snd_pcm_hw_params_set_format(
                h, p, lib.snd_pcm_format_value(b"S24_3LE")))
            self.check("channels", lib.snd_pcm_hw_params_set_channels(
                h, p, CHANNELS[self.stream]))
            self.check(f"rate {rate}", lib.snd_pcm_hw_params_set_rate(h, p, rate, 0))
            self.check(f"period {period}",
                       lib.snd_pcm_hw_params_set_period_size(h, p, period, 0))
            self.check(f"buffer {buffer}",
                       lib.snd_pcm_hw_params_set_buffer_size(h, p, buffer))
            self.check("hw_params", lib.snd_pcm_hw_params(h, p))
        finally:
            lib.snd_pcm_hw_params_free(p)

    def start(self):
        self.check("start", self.lib.snd_pcm_start(self.h))

    def drop(self):
        self.check("drop", self.lib.snd_pcm_drop(self.h))

    def hw_free(self):
        self.check("hw_free", self.lib.snd_pcm_hw_free(self.h))

    def avail(self):
        return self.check("avail", self.lib.snd_pcm_avail(self.h))

    def write(self, buf, frames):
        return self.check("writei", self.lib.snd_pcm_writei(self.h, buf, frames))

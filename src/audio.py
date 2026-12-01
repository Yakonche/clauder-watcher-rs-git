"""Sound output of the emulator server (volume 0 = off, the default; the window's slider sets it).

The emulator hands over the samples of every frame (`push`); a PortAudio stream (sounddevice) plays
them from a small queue. Commands run the game faster than real time: the queue then keeps only the
newest ~0.15 s, so the sound stays in sync with the picture (and comes out choppy while it fast-forwards).
"""
import threading
from collections import deque

MAX_QUEUED_S = 0.15


class AudioOut:
    def __init__(self):
        self.on = False
        self.volume = 0         # 0..100, what the window asked for (kept even when the device fails)
        self.rate = 0
        self.stream = None
        self.chunks = deque()   # int16 (n, 2) arrays, oldest first
        self.queued = 0         # sample frames in `chunks`
        self.lock = threading.Lock()
        self.error = ""

    def set(self, on, rate):
        """Turn the output on or off; `rate` = the emulator's sample rate (Hz)."""
        if on and (not self.stream or rate != self.rate):
            self.close()
            try:
                import sounddevice as sd
                self.stream = sd.OutputStream(samplerate=rate, channels=2, dtype="int16",
                                              latency="low", callback=self._callback)
                self.stream.start()
                self.rate, self.error = rate, ""
            except Exception as e:  # no audio device, PortAudio missing...: stay silent, say why
                self.stream, self.error = None, str(e)
                on = False
        elif not on:
            self.close()
        self.on = on
        return self.on

    def set_volume(self, volume, rate):
        """0 = off; 1..100 = on at that volume."""
        self.volume = max(0, min(100, int(volume)))
        return self.set(self.volume > 0, rate)

    def close(self):
        if self.stream:
            try:
                self.stream.stop()
                self.stream.close()
            except Exception:
                pass
        self.stream = None
        with self.lock:
            self.chunks.clear()
            self.queued = 0

    def push(self, samples):
        """Samples of one emulated frame (int16, shape (n, 2))."""
        if not self.on or samples is None or not len(samples):
            return
        if self.volume < 100:  # perceived loudness: a curve, not a straight line
            samples = (samples * ((self.volume / 100) ** 2)).astype(samples.dtype)
        with self.lock:
            self.chunks.append(samples)
            self.queued += len(samples)
            limit = int(self.rate * MAX_QUEUED_S)
            while self.queued > limit and len(self.chunks) > 1:
                self.queued -= len(self.chunks.popleft())

    def _callback(self, outdata, frames, _time, _status):
        filled = 0
        with self.lock:
            while filled < frames and self.chunks:
                chunk = self.chunks[0]
                take = min(frames - filled, len(chunk))
                outdata[filled:filled + take] = chunk[:take]
                filled += take
                if take == len(chunk):
                    self.chunks.popleft()
                else:
                    self.chunks[0] = chunk[take:]
                self.queued -= take
        if filled < frames:
            outdata[filled:] = 0

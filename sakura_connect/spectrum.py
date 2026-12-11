"""Stereo PCM spectrum for the dashboard."""
import cmath
import math
import struct
from collections import deque
from time import monotonic

SIZE = 4096
RATE = 48000
BARS = 80
PCM = struct.Struct(f"<{SIZE * 2}h")
WINDOW = [0.5 - 0.5 * math.cos(math.tau * i / SIZE) for i in range(SIZE)]
BITS = SIZE.bit_length() - 1
REVERSED = [int(f"{i:0{BITS}b}"[::-1], 2) for i in range(SIZE)]
TWIDDLES = [cmath.exp(-1j * math.tau * i / SIZE) for i in range(SIZE // 2)]
EDGES = [35 * (18000 / 35) ** (i / BARS) * SIZE / RATE for i in range(BARS + 1)]


def fft(samples):
    values = [samples[i] for i in REVERSED]
    span = 2
    while span <= SIZE:
        half = span // 2
        stride = SIZE // span
        for start in range(0, SIZE, span):
            for offset in range(half):
                left = start + offset
                right = left + half
                even = values[left]
                odd = values[right] * TWIDDLES[offset * stride]
                values[left], values[right] = even + odd, even - odd
        span *= 2
    return values


def spectrum(pcm):
    samples = PCM.unpack(pcm)
    # Pack L/R into the real/imaginary parts to compute both FFTs together.
    bins = fft([complex(samples[2*i], samples[2*i+1]) * window
                for i, window in enumerate(WINDOW)])
    magnitudes = [math.hypot(abs(bins[i]), abs(bins[-i])) / (SIZE * 8192)
                  for i in range(SIZE // 2)]
    bars = []
    for low, high in zip(EDGES, EDGES[1:]):
        start = round(low)
        peak = max(magnitudes[start:max(start + 1, round(high))])
        db = 20 * math.log10(max(peak, 1e-8))
        bars.append(max(0, min(1, (db + 65) / 60)))
    return bars


class LiveSpectrum:
    def __init__(self, delay_ms):
        self.delay = min(60000, max(0, delay_ms)) / 1000
        self.pending = deque(maxlen=1300)
        self.pcm = b""
        self.levels = [0] * BARS
        self.bars = self.levels

    def feed(self, data):
        self.pcm = (self.pcm + data)[-(PCM.size + 3):]

    def tick(self):
        now = monotonic()
        end = len(self.pcm) // 4 * 4
        if end >= PCM.size:
            levels = spectrum(self.pcm[end - PCM.size:end])
            self.pcm = self.pcm[end:]
        else:
            levels = [0] * BARS
        self.levels = [max(value, previous * 0.75)
                       for value, previous in zip(levels, self.levels)]
        self.pending.append((now + self.delay, self.levels))
        while self.pending and self.pending[0][0] <= now:
            _, self.bars = self.pending.popleft()
        return self.bars

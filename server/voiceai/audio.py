"""Audio conversion for phone calls, with numpy (the audioop module is gone in Python 3.13).

Twilio Media Streams carry 8 kHz G.711 mu-law in 20 ms frames (160 bytes). Mistral text-to-speech
sends 24 kHz float32 little-endian PCM. Mistral speech-to-text takes mu-law at 8 kHz as is."""
import numpy as np

PHONE_RATE = 8000
TTS_RATE = 24000
FRAME_BYTES = 160  # 20 ms of 8 kHz mu-law
MULAW_SILENCE = 0xFF


def mulaw_encode(x):
    """float samples in -1..1 -> G.711 mu-law bytes."""
    s = (np.clip(np.asarray(x, dtype=np.float64), -1.0, 1.0) * 32767).astype(np.int32)
    sign = np.where(s < 0, 0x80, 0)
    s = np.minimum(np.abs(s), 32635) + 0x84
    exp = np.clip(np.floor(np.log2(s)).astype(np.int32) - 7, 0, 7)
    mant = (s >> (exp + 3)) & 0x0F
    return (~(sign | (exp << 4) | mant) & 0xFF).astype(np.uint8).tobytes()


def mulaw_decode(b):
    """G.711 mu-law bytes -> float samples in -1..1."""
    u = ~np.frombuffer(bytes(b), dtype=np.uint8).astype(np.int32) & 0xFF
    sign = u & 0x80
    exp = (u >> 4) & 0x07
    mant = u & 0x0F
    s = (((mant << 3) + 0x84) << exp) - 0x84
    return np.where(sign != 0, -s, s).astype(np.float64) / 32768.0


def _lowpass(taps=63, cutoff=3400.0, rate=TTS_RATE):
    """Windowed-sinc low-pass filter, so 24 kHz audio can be cut to 8 kHz without aliasing."""
    n = np.arange(taps) - (taps - 1) / 2
    fc = cutoff / rate
    h = 2 * fc * np.sinc(2 * fc * n) * np.blackman(taps)
    return h / h.sum()


class Downsampler:
    """24 kHz float32 PCM chunks -> 8 kHz floats, keeping filter state between chunks so there
    are no clicks at chunk edges."""
    FACTOR = TTS_RATE // PHONE_RATE

    def __init__(self):
        self.h = _lowpass()
        self.tail = np.zeros(len(self.h) - 1)
        self.n = 0  # input samples seen, to keep the 1-in-3 phase across chunks

    def process(self, x):
        x = np.asarray(x, dtype=np.float64)
        if not len(x):
            return np.zeros(0)
        y = np.concatenate([self.tail, x])
        out = np.convolve(y, self.h, mode="valid")  # one output per new input sample
        self.tail = y[-(len(self.h) - 1):]
        start = (-self.n) % self.FACTOR
        self.n += len(out)
        return out[start::self.FACTOR]

    def reset(self):
        self.tail[:] = 0
        self.n = 0


def f32le(b):
    """bytes of float32 little-endian PCM -> numpy floats (an odd trailing byte count is dropped)."""
    b = bytes(b)
    return np.frombuffer(b[: len(b) - len(b) % 4], dtype="<f4")


class PhoneEncoder:
    """Mistral TTS PCM (24 kHz float32) -> Twilio frames (8 kHz mu-law, 160 bytes each).
    Bytes that don't fill a frame (or a float) wait for the next chunk."""

    def __init__(self):
        self.down = Downsampler()
        self.raw = b""
        self.out = b""

    def feed(self, pcm):
        self.raw += bytes(pcm)
        n = len(self.raw) - len(self.raw) % 4
        chunk, self.raw = self.raw[:n], self.raw[n:]
        self.out += mulaw_encode(self.down.process(f32le(chunk)))
        n = len(self.out) - len(self.out) % FRAME_BYTES
        frames = [self.out[i:i + FRAME_BYTES] for i in range(0, n, FRAME_BYTES)]
        self.out = self.out[n:]
        return frames

    def flush(self):
        """The rest, padded with silence to a whole frame."""
        rest, self.out = self.out, b""
        if not rest:
            return []
        return [rest + bytes([MULAW_SILENCE]) * (FRAME_BYTES - len(rest))]

    def reset(self):
        self.down.reset()
        self.raw = self.out = b""


def seconds_of_tts(nbytes):
    return nbytes / 4 / TTS_RATE

"""Makes sounds/shh.wav: breath-like noise, up quickly and slowly away. Run it again to change the sound."""
import wave
from pathlib import Path

import numpy as np

RATE, SECONDS = 22050, 0.9
n = int(RATE * SECONDS)
spectrum = np.fft.rfft(np.random.default_rng(1).standard_normal(n))
freq = np.fft.rfftfreq(n, 1 / RATE)
# "sh": most of it from 2 to 6 kHz
spectrum *= np.exp(-0.5 * (np.log2(np.maximum(freq, 1) / 3400) / 0.6) ** 2)
sound = np.fft.irfft(spectrum, n)
t = np.arange(n) / RATE
sound *= np.clip(t / 0.12, 0, 1) ** 1.5 * np.clip((SECONDS - t) / 0.55, 0, 1) ** 1.3
sound *= 0.35 / np.max(np.abs(sound))
with wave.open(str(Path(__file__).resolve().parents[1] / "sounds/shh.wav"), "wb") as f:
    f.setnchannels(1)
    f.setsampwidth(2)
    f.setframerate(RATE)
    f.writeframes((sound * 32767).astype("<i2").tobytes())

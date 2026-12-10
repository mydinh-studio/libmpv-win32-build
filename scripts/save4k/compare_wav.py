"""compare_wav.py make <out.wav> | compare <a.wav> <b.wav>

make: 4 s of 48 kHz mono 16-bit speech-like tone with white noise.
compare: both files must have the same format and length; prints the RMS of
the difference relative to the RMS of <a>, and fails above 1 %.
"""
import math
import random
import struct
import sys
import wave

if sys.argv[1] == 'make':
    rate, n = 48000, 48000 * 4
    random.seed(7)
    frames = bytearray()
    for i in range(n):
        t = i / rate
        tone = 0.3 * math.sin(2 * math.pi * 220 * t) * (0.5 + 0.5 * math.sin(2 * math.pi * 3 * t))
        noise = random.uniform(-0.15, 0.15)
        frames += struct.pack('<h', int(max(-1, min(1, tone + noise)) * 32767))
    with wave.open(sys.argv[2], 'wb') as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(bytes(frames))
    sys.exit(0)


def samples(path):
    with wave.open(path, 'rb') as w:
        fmt = (w.getnchannels(), w.getsampwidth(), w.getframerate())
        data = w.readframes(w.getnframes())
    if fmt[1] != 2:
        sys.exit(f'{path}: {fmt[1] * 8}-bit, expected 16-bit')
    return fmt, struct.unpack(f'<{len(data) // 2}h', data)


fa, a = samples(sys.argv[2])
fb, b = samples(sys.argv[3])
if fa != fb or len(a) != len(b):
    sys.exit(f'format/length differ: {fa} {len(a)} vs {fb} {len(b)}')
ref = math.sqrt(sum(x * x for x in a) / len(a)) or 1
diff = math.sqrt(sum((x - y) ** 2 for x, y in zip(a, b)) / len(a))
print(f'{len(a)} samples, rms {ref:.1f}, difference rms {diff:.2f} ({100 * diff / ref:.3f} %)')
if diff / ref > 0.01:
    sys.exit('outputs differ by more than 1 %')

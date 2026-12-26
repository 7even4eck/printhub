"""Короткие звуки, посчитанные кодом: без чужих записей. Играют только в Windows, негромко."""
import array
import logging
import math
import random
import sys
import tempfile
import threading
import wave
from pathlib import Path

log = logging.getLogger("printhub.sound")
RATE = 22050
_lock = threading.Lock()


def _hum(step):
    """Гул нагрева: чем дальше, тем выше и плотнее."""
    hz, n = 48 + step * 5, int(RATE * 0.55)
    loud = 0.10 + 0.012 * step
    return [loud * math.sin(math.pi * i / n) ** 0.6 * (math.sin(2 * math.pi * hz * i / RATE) + 0.5 * math.sin(4 * math.pi * hz * i / RATE) + 0.25 * math.sin(6.02 * math.pi * hz * i / RATE))
            for i in range(n)]


def _crack():
    """Плеть: свист и резкий щелчок."""
    rnd, out, low = random.Random(7), [], 0.0
    a, n = int(RATE * 0.16), int(RATE * 0.6)
    for i in range(n):
        x = rnd.uniform(-1, 1)
        if i < a:
            s = i / a
            low += (x - low) * (0.08 + 0.5 * s)
            out.append(0.16 * s * s * low)
        else:
            s = (i - a) / RATE
            out.append(0.32 * x * math.exp(-s * 260) + 0.1 * x * math.exp(-s * 24) + 0.12 * math.sin(2 * math.pi * 900 * math.exp(-s * 30) * s) * math.exp(-s * 40))
    return out


def _pluck(out, start, hz, loud, rnd):
    """Натянутая струна."""
    size = max(2, int(RATE / hz))
    ring = [rnd.uniform(-1, 1) for _ in range(size)]
    k = int(start * RATE)
    for i in range(len(out) - k):
        v = ring[i % size]
        ring[i % size] = 0.996 * 0.5 * (v + ring[(i + 1) % size])
        out[k + i] += loud * v


def _weave():
    """Нити оплетают окно."""
    rnd, out = random.Random(3), [0.0] * int(RATE * 2.6)
    for i, hz in enumerate((146.8, 174.6, 220, 261.6, 293.7, 349.2, 440)):
        _pluck(out, i * 0.2, hz, 0.16, rnd)
    return out


def _enter():
    """Её выход: медленный бас и мелодия, которую «поют» моторы принтера."""
    n = int(RATE * 5.2)
    out = [0.0] * n
    for i in range(n):
        t = i / RATE
        env = min(1, t / 0.5) * min(1, (5.2 - t) / 1.2)
        out[i] = 0.17 * env * (math.sin(2 * math.pi * 55 * t) + 0.45 * math.sin(2 * math.pi * 110.4 * t)) * (0.75 + 0.25 * math.sin(2 * math.pi * 1.1 * t))
    for k, hz in enumerate((220, 261.6, 329.6, 311.1, 261.6, 246.9, 220, 440)):
        a = int((0.5 + k * 0.45) * RATE)
        long = int(RATE * (0.4 if k < 7 else 1.3))
        for i in range(min(long, n - a)):
            t = i / RATE
            tone = math.tanh(2.2 * math.sin(2 * math.pi * hz * t))
            out[a + i] += 0.05 * tone * min(1, i / 300) * (1 - i / long)
    return out


MAKE = {"crack": _crack, "weave": _weave, "enter": _enter}


def _file(name):
    path = Path(tempfile.gettempdir()) / f"printhub_s2_{name}.wav"
    with _lock:
        if not path.exists():
            data = _hum(int(name[3:])) if name.startswith("hum") else MAKE[name]()
            part = path.with_suffix(".part")
            with wave.open(str(part), "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(RATE)
                w.writeframes(array.array("h", (int(max(-1, min(1, v)) * 30000) for v in data)).tobytes())
            part.replace(path)
    return path


def play(name: str, on=True):
    if not on or sys.platform != "win32":
        return

    def go():
        try:
            import winsound
            winsound.PlaySound(str(_file(name)), winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT)
        except Exception as e:
            log.debug("Звук не сыгран: %s", e)
    threading.Thread(target=go, daemon=True).start()


def prepare():
    """Посчитать заранее, чтобы звук не опаздывал."""
    if sys.platform == "win32":
        threading.Thread(target=lambda: [_file(n) for n in MAKE], daemon=True).start()

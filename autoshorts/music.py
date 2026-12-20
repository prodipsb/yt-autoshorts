"""Original background music, composed by code - no license or Content ID risk, because it is yours.

    python -m autoshorts music            # writes assets/music/original-*.mp3
"""
from __future__ import annotations

import random
import subprocess
from pathlib import Path

import numpy as np
import soundfile as sf

SR = 44100
MOODS = {  # bpm, root MIDI note, chord loop (scale degrees of the major key), bell/pluck mix
    "happy": (112, 60, [0, 5, 3, 4], 0.6),
    "bouncy": (126, 62, [0, 3, 4, 0], 0.4),
    "calm": (80, 57, [0, 3, 0, 4], 0.9),
    "playful": (118, 65, [0, 4, 5, 3], 0.5),
}
MAJOR = [0, 2, 4, 5, 7, 9, 11]
PENTA = [0, 2, 4, 7, 9]


def _hz(m):
    return 440.0 * 2 ** ((m - 69) / 12)


def _note(freq, dur, bell=0.6, amp=0.3):
    t = np.arange(int(dur * SR)) / SR
    tone = np.sin(2 * np.pi * freq * t) + 0.35 * np.sin(2 * np.pi * freq * 2 * t) + 0.15 * np.sin(2 * np.pi * freq * 3 * t)
    tone += bell * 0.4 * np.sin(2 * np.pi * freq * 4.2 * t) * np.exp(-t * 14)
    env = np.minimum(t / 0.005, 1) * np.exp(-t * (3.2 if bell > 0.5 else 6.0))
    return amp * tone * env / 1.5


def _add(buf, start, sig):
    i = int(start * SR)
    if i < len(buf):
        buf[i:i + len(sig)] += sig[: len(buf) - i]


def compose(mood: str, seed: int, seconds: int = 60) -> np.ndarray:
    bpm, root, chords, bell = MOODS[mood]
    rnd = random.Random(seed)
    beat = 60 / bpm
    bars = int(seconds / (beat * 4)) + 1
    buf = np.zeros(int((bars * 4 * beat + 3) * SR), dtype=np.float32)
    pos = 2  # index in pentatonic scale for the melody
    motif = [rnd.choice([-1, 0, 1, 2]) for _ in range(4)]
    for bar in range(bars):
        deg = chords[bar % len(chords)]
        triad = [MAJOR[(deg + k) % 7] + 12 * ((deg + k) // 7) for k in (0, 2, 4)]
        t0 = bar * 4 * beat
        for k, n in enumerate(triad):  # soft pad
            _add(buf, t0, _note(_hz(root - 12 + n), 4 * beat, 0.1, 0.10) * 2.2)
        for b in range(4):  # bass: root on 1 and 3, fifth on 2 and 4
            n = triad[0] if b % 2 == 0 else triad[2]
            _add(buf, t0 + b * beat, _note(_hz(root - 24 + n), beat * 0.9, 0.0, 0.22))
        step = 0
        while step < 8:  # melody in eighth notes; repeat a motif so it is memorable
            if rnd.random() < 0.15:
                step += 1
                continue
            move = motif[step % 4] if bar % 2 == 0 else rnd.choice([-2, -1, 0, 1, 2])
            pos = max(0, min(9, pos + move))
            note = root + 12 + PENTA[pos % 5] + 12 * (pos // 5)
            dur = beat * (1.0 if rnd.random() < 0.3 else 0.5)
            _add(buf, t0 + step * beat / 2, _note(_hz(note), dur * 1.6, bell, 0.34))
            step += 2 if dur >= beat else 1
        if bar % 2 == 1:  # light shaker on off-beats
            for b in range(8):
                n = np.random.default_rng(seed + bar * 8 + b).standard_normal(int(0.04 * SR))
                _add(buf, t0 + b * beat / 2 + (beat / 4 if b % 2 else 0), (n * np.exp(-np.arange(len(n)) / (0.01 * SR)) * 0.025).astype(np.float32))
    n = int(seconds * SR)
    out = buf[:n].copy()
    fade = int(2 * SR)
    out[-fade:] *= np.linspace(1, 0, fade)
    out[:int(0.05 * SR)] *= np.linspace(0, 1, int(0.05 * SR))
    return out / max(1e-6, np.abs(out).max()) * 0.8


def generate(dest: Path, tracks: int = 6, seconds: int = 60) -> list[Path]:
    dest.mkdir(parents=True, exist_ok=True)
    made = []
    for i in range(tracks):
        mood = list(MOODS)[i % len(MOODS)]
        wav = dest / f"original-{mood}-{i + 1}.wav"
        sf.write(str(wav), compose(mood, 1000 + i * 17, seconds), SR)
        mp3 = wav.with_suffix(".mp3")
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(wav), "-b:a", "160k", str(mp3)], check=True)
        wav.unlink()
        made.append(mp3)
    return made

"""Microsoft Edge online voices via the free `edge-tts` package.

Gives exact word timings. Needs internet; no API key.
"""
from __future__ import annotations

import asyncio
from pathlib import Path

from . import Speech, TTSProvider, probe_duration, to_wav


class EdgeTTS(TTSProvider):
    name = "edge"

    def synthesize(self, text: str, out_wav: Path) -> Speech:
        import edge_tts
        ec = self.cfg["tts"]["edge"]
        mp3 = out_wav.with_suffix(".mp3")
        words = []

        async def run():
            com = edge_tts.Communicate(text, ec["voice"], rate=ec.get("rate", "+0%"), boundary="WordBoundary")
            with open(mp3, "wb") as f:
                async for chunk in com.stream():
                    if chunk["type"] == "audio":
                        f.write(chunk["data"])
                    elif chunk["type"] == "WordBoundary":
                        s = chunk["offset"] / 1e7
                        words.append((chunk["text"], s, s + chunk["duration"] / 1e7))

        asyncio.run(run())
        to_wav(mp3, out_wav)
        mp3.unlink(missing_ok=True)
        return Speech(out_wav, probe_duration(out_wav), _attach_punct(text, words))

    def voices(self) -> list[str]:
        import edge_tts
        vs = asyncio.run(edge_tts.list_voices())
        return sorted(v["ShortName"] for v in vs if v["Locale"].startswith("en-"))


def _attach_punct(text: str, words):
    """Edge reports bare words; map them back onto the original tokens."""
    tokens = text.split()
    if len(tokens) != len(words):
        return words
    return [(tok, s, e) for tok, (_, s, e) in zip(tokens, words)]

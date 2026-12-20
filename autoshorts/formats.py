"""Video formats: each one gives the script writer a different structure, so Shorts are not clones."""
from __future__ import annotations

FORMATS: dict[str, str] = {
    "lesson": (
        "FORMAT = LESSON. Hook question, teach 3-4 items one per scene (name, one fact a child can check, "
        "a repeat-after-me line), then a 2-line recap."),
    "song": (
        "FORMAT = SONG. Write it as a rhyming sing-along: a 2-line CHORUS (rhymes, 6-8 words per line) that you "
        "repeat after every verse, and 3-4 short rhyming VERSES. Narrate with a steady beat. Every line must rhyme "
        "or repeat. End on the chorus."),
    "story": (
        "FORMAT = MINI STORY. Invent two named characters (for example Benny the Bear and Mimi the Monkey). "
        "Scene 1 sets up the place, then a small problem, then two tries, then a kind, happy ending with one gentle "
        "moral (sharing, patience, helping). Use dialogue lines: 'Hello!' said Benny."),
    "quiz": (
        "FORMAT = QUIZ. 4-5 rounds. Each round: scene A asks 'Which one is ...? Think!' (end with a short pause "
        "phrase like 'One, two, three...'), scene B reveals the answer with a cheer ('Yes! It is the ...!'). "
        "Finish with 'How many did you get right?'"),
    "counting": (
        "FORMAT = COUNTING GAME. Count up one scene at a time; in each scene tell the child to do an action per "
        "number (clap, jump, tap). Ask 'How many do you see?' before saying the number. Finish by counting all together."),
    "action": (
        "FORMAT = MOVE ALONG. Each scene gives one safe, slow action to copy (stretch, hop, wave, sleepy yawn) "
        "led by a character. Use 'Ready? Go!' energy and finish with a calm breath."),
}
ORDER = ["lesson", "song", "story", "quiz", "counting", "action"]


def pick(requested: str | None, recent: list[str]) -> str:
    """Use the requested format; with 'auto' or none, choose the one used least recently."""
    r = (requested or "auto").lower()
    if r in FORMATS:
        return r
    for f in ORDER:  # never used first, then the oldest-used
        if f not in recent:
            return f
    return min(ORDER, key=lambda f: len(recent) - 1 - max(i for i, x in enumerate(recent) if x == f))


def prompt(name: str) -> str:
    return FORMATS[name] + " Make this Short clearly different in structure from other formats."

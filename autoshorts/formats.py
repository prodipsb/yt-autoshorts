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
KIDS = ["lesson", "song", "story", "quiz", "counting", "action"]

# Formats for software / system-design channels. They lean on the diagram templates (flow, versus, list, stat, code).
FORMATS.update({
    "explainer": (
        "FORMAT = EXPLAINER. Hook with the one question this topic answers. Then: the plain-English definition in one "
        "scene, a small flow diagram showing how it works (2-5 nodes), one realistic example with numbers (stat scene), "
        "and the rule of thumb for when to use it. Teach one idea, not five."),
    "myth-vs-fact": (
        "FORMAT = MYTH VS FACT. Hook with a popular belief engineers repeat. Alternate 3 rounds: a scene stating the MYTH "
        "(use a versus or list scene with crosses), then a scene with the FACT and the real reason (check marks, a stat or "
        "a small diagram). Close with the one-line truth to remember."),
    "interview": (
        "FORMAT = INTERVIEW Q&A. Scene 1 is a chat scene: the interviewer asks the question. Then show a weak answer in one "
        "scene and why it fails, then the strong answer built up step by step (flow or list scenes), then the follow-up "
        "question an interviewer would ask next and a short answer to it."),
    "walkthrough": (
        "FORMAT = WALKTHROUGH. Follow one request or piece of data from start to finish, one step per scene, using the same "
        "flow diagram and lighting up the next node each time (packets, highlight). Narrate 'First... Then... Finally...'. "
        "End by naming the step where it usually breaks."),
    "mistakes": (
        "FORMAT = COMMON MISTAKES. Hook with the cost of getting it wrong. Then 3-4 mistakes, one per scene: the mistake "
        "(cross list or code with the bug), what goes wrong with a real number, and the fix in one line. End with a "
        "short checklist (list scene) of what to do instead."),
})
TECH = ["explainer", "myth-vs-fact", "interview", "walkthrough", "mistakes"]
ORDER = KIDS + TECH


def pick(requested: str | None, recent: list[str], kids: bool = True) -> str:
    """Use the requested format; with 'auto' or none, choose the one used least recently from this channel's own kind."""
    r = (requested or "auto").lower()
    if r in FORMATS:
        return r
    pool = KIDS if kids else TECH
    for f in pool:  # never used first, then the oldest-used
        if f not in recent:
            return f
    return min(pool, key=lambda f: len(recent) - 1 - max(i for i, x in enumerate(recent) if x == f))


def prompt(name: str) -> str:
    return FORMATS[name] + " Make this Short clearly different in structure from other formats."

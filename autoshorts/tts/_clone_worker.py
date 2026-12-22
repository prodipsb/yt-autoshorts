"""Runs inside the separate voice-cloning environment (.venv-clone), never inside the Studio's own one.

Protocol: one JSON object per line on stdin {"text", "out"}; one JSON line back {"ok": true} or {"error": "..."}.
Started as: python _clone_worker.py <reference.wav>
"""
import json
import sys


def main() -> None:
    reference = sys.argv[1]
    import torch
    import torchaudio as ta
    from chatterbox.tts import ChatterboxTTS

    torch.set_num_threads(max(1, __import__("os").cpu_count() or 4))
    model = ChatterboxTTS.from_pretrained(device="cpu")
    print(json.dumps({"ready": True}), flush=True)
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            job = json.loads(line)
            wav = model.generate(job["text"], audio_prompt_path=reference, exaggeration=0.5, cfg_weight=0.5)
            ta.save(job["out"], wav, model.sr)
            print(json.dumps({"ok": True}), flush=True)
        except Exception as exc:  # report and keep serving
            print(json.dumps({"error": str(exc)[:300]}), flush=True)


if __name__ == "__main__":
    main()

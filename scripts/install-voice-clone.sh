#!/usr/bin/env bash
# Free, offline voice cloning (Chatterbox, MIT licence) in its own environment, so it cannot disturb the Studio.
# About 2.5 GB of downloads (CPU build of PyTorch plus the model on first use). Needs Python 3.10 to 3.12.
set -euo pipefail
cd "$(dirname "$0")/.."
python3 -m venv .venv-clone
.venv-clone/bin/pip install --upgrade pip
.venv-clone/bin/pip install torch==2.6.0 torchaudio==2.6.0 --index-url https://download.pytorch.org/whl/cpu
.venv-clone/bin/pip install chatterbox-tts
echo "Done. Restart the Studio, then open Generate Video > Voice > Use my own voice."

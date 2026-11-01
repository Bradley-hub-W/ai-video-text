#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
PYTHON="${ROOT}/.venv/bin/python"
if [[ ! -x "${PYTHON}" ]]; then
  echo "Virtual environment not found. Create .venv and install dependencies first." >&2
  exit 1
fi

export PYTHONIOENCODING=utf-8
export QT_QPA_PLATFORM=offscreen

"${PYTHON}" -m ruff check src tests scripts
"${PYTHON}" -m ruff format --check src tests scripts
"${PYTHON}" -m mypy src/video_text_app
"${PYTHON}" -m pytest -q
"${PYTHON}" scripts/smoke_core.py

echo "All verification checks passed."

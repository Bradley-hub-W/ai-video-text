#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
PYTHON="${ROOT}/.venv/bin/python"

if [[ ! -x "${PYTHON}" ]]; then
  echo "Virtual environment not found. Create .venv and install -e '.[dev]' first." >&2
  exit 1
fi

"${PYTHON}" -m pip install -e ".[dev]"
"${PYTHON}" -m PyInstaller packaging/video_text_app.spec --noconfirm --clean

DIST="${ROOT}/dist/ai-video-text"
cp "${ROOT}/LICENSE" "${DIST}/LICENSE"
cp "${ROOT}/THIRD_PARTY_NOTICES.md" "${DIST}/THIRD_PARTY_NOTICES.md"
echo "Build complete: ${DIST}"
echo "FFmpeg must be on PATH or placed in ${DIST}/vendor/ffmpeg/bin/."

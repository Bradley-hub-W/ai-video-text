# Third-party notices

This file is a starting inventory for release review, not legal advice. Verify exact
versions and licenses from the lock file and the binaries actually shipped.

| Component | Typical license | Notes |
|---|---|---|
| AI Video Text application code | MIT | `LICENSE` |
| PySide6 / Qt | LGPL-3.0 (or GPL/commercial) | Dynamic Qt libraries; preserve notices and LGPL relinking rights. Review Qt plugins and deployment tool terms. |
| pydantic | MIT | Request/result validation |
| httpx | BSD-3-Clause | Direct HTTP adapter |
| platformdirs | MIT | OS data/config directories |
| yt-dlp | Unlicense | Public-page adapters; review bundled JS/runtime pieces, if any |
| pypdf | BSD-3-Clause | PDF parsing |
| python-docx | MIT | DOCX parsing/export |
| faster-whisper | MIT | Local transcription |
| CTranslate2 | MIT | Inference backend |
| PyAV (`av`) | BSD-3-Clause | Audio/video bindings used by faster-whisper, if bundled |
| tokenizers | Apache-2.0 | Whisper tokenizer |
| huggingface_hub | Apache-2.0 | Model download/cache |
| OpenAI Python client (optional) | Apache-2.0 | Not required for default build; future cloud adapter |
| PyInstaller | GPL-2.0-or-later with bootloader exception | Build tool; generated executables are not thereby GPL |
| FFmpeg / ffprobe | Build-specific: LGPL-2.1-or-later or GPL | **Must be verified for the exact binary.** If bundled, include license text, copyright notices, and source offer as required. The build used during development is a GPL Windows build. |
| pytest / pytest-qt / mypy / ruff | MIT | Development/test only |
| Python | PSF License | Runtime bundled by PyInstaller |

## Before shipping

1. Freeze exact dependency versions (`uv.lock` or equivalent).
2. Run a license scanner over the actual environment and bundled binaries.
3. Include required license texts and notices in the installer.
4. For PySide6/Qt, ensure users can replace/relink the LGPL libraries.
5. For FFmpeg, decide between a compliant LGPL build or a GPL build with full source
   offer; do not ship an unlicensed/unknown binary.
6. Record build OS, architecture, FFmpeg build, model source and license.

# Project test loop report

- Baseline commit: `19836702b92236d69c71cee7d0b89fe248e39f68`.
- The starting working tree contained numerous user changes and untracked files; these were preserved.
- Round 001 passed Ruff lint, Ruff format, mypy, pytest (106 passed), and deterministic core smoke. Pytest emitted one upstream AnyIO deprecation warning.
- Fixed P2 issue ISSUE-001 in `scripts/verify.ps1`: failed or unlaunchable native checks previously could be followed by a false “All verification checks passed.” The same broken-environment path now exits non-zero immediately.
- The post-fix harness regression passed. Round 003 used an isolated Python 3.11 environment: mypy and smoke passed, and 97 non-DPAPI tests passed. The full suite reported 7 DPAPI failures (CryptProtectData error 2) and 99 passes; the original Python 3.12 run passed all 106 tests. Ruff launchers could not execute in the sandbox.
- A second complete post-fix full-suite run remains BLOCKED because the sandbox cannot launch the Python 3.12 interpreter referenced by `.venv`; the escalation reviewer returned 403. The DPAPI differences are environment-specific evidence, not a verified application defect. No claim of two consecutive complete full-suite passes is made.
- Per the user's instruction, round 004 skipped the seven DPAPI test cases by name: the remaining 99 tests passed, mypy passed, and the deterministic core smoke passed. Ruff lint/format remain BLOCKED because the isolated Ruff launcher exits with Windows status `0xC0000142` before producing output.
- Residual coverage: live platform downloads, cloud API integrations, cross-platform packaging, and manual GUI acceptance were not exercised.

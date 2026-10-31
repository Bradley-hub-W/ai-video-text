# 代码审查报告

- 任务: 按需求规格设计并实现 ai-video-text 本地优先桌面应用
- 项目: ai-video-text
- 时间: 2026-10-31 23:20:52

## 改动文件
- .env.example
- .gitattributes
- .github/workflows/ci.yml
- .gitignore
- CHANGELOG.md
- LICENSE
- README.md
- SECURITY.md
- THIRD_PARTY_NOTICES.md
- docs/adr/0001-local-first-modular-monolith.md
- docs/adr/0002-process-isolated-transcription.md
- docs/adr/0003-grounded-extractive-analysis.md
- docs/adr/0004-export-path-authorization.md
- docs/adr/0005-retention-and-logging.md
- docs/api.md
- docs/architecture/overview.md
- docs/auto-review-report.md
- docs/design-system.md
- docs/packaging.md
- docs/requirements-traceability.md
- docs/review-summary.md
- docs/roadmap.md
- docs/screenshots/help.png
- docs/screenshots/library.png
- docs/screenshots/new-task.png
- docs/screenshots/reader-dark.png
- docs/screenshots/reader-light.png
- docs/screenshots/settings.png
- docs/screenshots/task-detail.png
- docs/screenshots/tasks.png
- docs/testing.md
- docs/user-guide/getting-started.md
- packaging/app.ico
- packaging/video_text_app.spec
- pyproject.toml
- scripts/build_unix.sh
- scripts/build_windows.ps1
- scripts/smoke_core.py
- scripts/smoke_ui.py
- src/video_text_app/__init__.py
- src/video_text_app/api.py
- src/video_text_app/application/__init__.py
- src/video_text_app/application/analysis.py
- src/video_text_app/application/events.py
- src/video_text_app/application/pipeline.py
- src/video_text_app/application/task_service.py
- src/video_text_app/config.py
- src/video_text_app/domain/__init__.py
- src/video_text_app/domain/constants.py
- src/video_text_app/domain/errors.py
- src/video_text_app/domain/models.py
- src/video_text_app/domain/ports.py
- src/video_text_app/domain/states.py
- src/video_text_app/domain/validators.py
- src/video_text_app/export/__init__.py
- src/video_text_app/export/renderers.py
- src/video_text_app/export/service.py
- src/video_text_app/infrastructure/__init__.py
- src/video_text_app/infrastructure/adapters/__init__.py
- src/video_text_app/infrastructure/adapters/base.py
- src/video_text_app/infrastructure/adapters/direct.py
- src/video_text_app/infrastructure/adapters/registry.py
- src/video_text_app/infrastructure/adapters/ytdlp.py
- src/video_text_app/infrastructure/database/__init__.py
- src/video_text_app/infrastructure/database/migrations/001_initial.sql
- src/video_text_app/infrastructure/database/repository.py
- src/video_text_app/infrastructure/ffmpeg/__init__.py
- src/video_text_app/infrastructure/ffmpeg/media.py
- src/video_text_app/infrastructure/parsers/__init__.py
- src/video_text_app/infrastructure/parsers/base.py
- src/video_text_app/infrastructure/parsers/csv_parser.py
- src/video_text_app/infrastructure/parsers/docx.py
- src/video_text_app/infrastructure/parsers/json_parser.py
- src/video_text_app/infrastructure/parsers/pdf.py
- src/video_text_app/infrastructure/parsers/registry.py
- src/video_text_app/infrastructure/parsers/text.py
- src/video_text_app/infrastructure/process.py
- src/video_text_app/infrastructure/storage/__init__.py
- src/video_text_app/infrastructure/storage/files.py
- src/video_text_app/infrastructure/transcription/__init__.py
- src/video_text_app/infrastructure/transcription/faster_whisper.py
- src/video_text_app/infrastructure/transcription/subprocess_engine.py
- src/video_text_app/integrations/__init__.py
- src/video_text_app/integrations/ai_skill/SKILL.md
- src/video_text_app/integrations/ai_skill/__init__.py
- src/video_text_app/integrations/ai_skill/manifest.json
- src/video_text_app/integrations/ai_skill/skill.py
- src/video_text_app/integrations/cli/__init__.py
- src/video_text_app/integrations/cli/main.py
- src/video_text_app/logging_config.py
- src/video_text_app/main.py
- src/video_text_app/paths.py
- src/video_text_app/ui/__init__.py
- src/video_text_app/ui/event_bridge.py
- src/video_text_app/ui/main_window.py
- src/video_text_app/ui/pages/__init__.py
- src/video_text_app/ui/pages/export_dialog.py
- src/video_text_app/ui/pages/help.py
- src/video_text_app/ui/pages/library.py
- src/video_text_app/ui/pages/new_task.py
- src/video_text_app/ui/pages/result_reader.py
- src/video_text_app/ui/pages/settings.py
- src/video_text_app/ui/pages/task_detail.py
- src/video_text_app/ui/pages/tasks.py
- src/video_text_app/ui/theme/__init__.py
- src/video_text_app/ui/theme/icons.py
- src/video_text_app/ui/theme/style.qss
- src/video_text_app/ui/theme/theme.py
- src/video_text_app/ui/theme/tokens.py
- src/video_text_app/ui/widgets/__init__.py
- src/video_text_app/ui/widgets/common.py
- src/video_text_app/ui/widgets/flow_layout.py
- src/video_text_app/utils.py
- src/video_text_app/workers/__init__.py
- src/video_text_app/workers/transcribe_worker.py
- tests/__init__.py
- tests/conftest.py
- tests/helpers.py
- tests/integration/test_api_skill.py
- tests/integration/test_pipeline_local.py
- tests/integration/test_ui_smoke.py
- tests/unit/test_adapters.py
- tests/unit/test_analysis.py
- tests/unit/test_cli.py
- tests/unit/test_config_logging.py
- tests/unit/test_export.py
- tests/unit/test_parsers.py
- tests/unit/test_process.py
- tests/unit/test_repository.py
- tests/unit/test_states.py
- tests/unit/test_theme_accessibility.py
- tests/unit/test_validators_models.py
- uv.lock

## 测试结果
命令: `python -m pytest -q`
结果: 通过
```
........................................................................ [ 92%]
......                                                                   [100%]
============================== warnings summary ===============================
C:\Users\wb\AppData\Local\Programs\Python\Python312\Lib\site-packages\anyio\pytest_plugin.py:14
  C:\Users\wb\AppData\Local\Programs\Python\Python312\Lib\site-packages\anyio\pytest_plugin.py:14: PytestRemovedIn10Warning: _pytest.python.CallSpec2 has been renamed to CallSpec.
  The CallSpec2 alias will be removed in pytest 10.
  Update imports to use CallSpec instead.
  See https://docs.pytest.org/en/stable/deprecations.html#callspec2-renamed
    from _pytest.python import CallSpec2

-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
78 passed, 1 warning in 15.66s

```

## 改动内容 (diff)
```diff
diff --git a/.env.example b/.env.example
new file mode 100644
index 0000000..f78f7ec
--- /dev/null
+++ b/.env.example
@@ -0,0 +1,38 @@
+# AI Video Text environment example. Copy to the app config directory as `.env`.
+# The settings page shows "打开配置目录"; environment variables override config.json.
+# Never put real secrets in this file if it is shared or committed.
+
+# Data root (restart required; existing data is not migrated automatically)
+# VIDEO_TEXT_DATA_DIR=D:\AI-Video-Text-Data
+
+# Local transcription
+VIDEO_TEXT_ENGINE=faster-whisper
+VIDEO_TEXT_WHISPER_MODEL=small
+VIDEO_TEXT_WHISPER_DEVICE=auto
+VIDEO_TEXT_WHISPER_COMPUTE=int8
+
+# Processing quotas
+VIDEO_TEXT_MAX_CONCURRENT_TASKS=2
+VIDEO_TEXT_MAX_VIDEOS=10
+VIDEO_TEXT_MAX_DURATION=7200
+VIDEO_TEXT_MAX_VIDEO_BYTES=4294967296
+VIDEO_TEXT_MAX_ATTACHMENT_BYTES=52428800
+VIDEO_TEXT_MAX_ATTACHMENT_CHARS=1000000
+VIDEO_TEXT_AUDIO_CHUNK_SECONDS=1800
+
+# FFmpeg (leave empty to use bundled vendor/ffmpeg or PATH)
+# VIDEO_TEXT_FFMPEG=D:\ffmpeg\bin\ffmpeg.exe
+# VIDEO_TEXT_FFPROBE=D:\ffmpeg\bin\ffprobe.exe
+
+# Storage and diagnostics
+VIDEO_TEXT_RETENTION_DAYS=7
+VIDEO_TEXT_CLEANUP_ON_START=true
+VIDEO_TEXT_LOG_LEVEL=INFO
+
+# Automated export callers may only write under these extra roots (os.pathsep separated).
+# Desktop and CLI explicit --output choices are still treated as user actions.
+# VIDEO_TEXT_EXPORT_ROOTS=D:\Exports;E:\SharedExports
+
+# Optional future cloud adapters. Do not put keys in config.json or logs.
+# OPENAI_API_KEY=
+# VIDEO_TEXT_CLOUD_API_KEY=
diff --git a/.gitattributes b/.gitattributes
new file mode 100644
index 0000000..325b2fb
--- /dev/null
+++ b/.gitattributes
@@ -0,0 +1,11 @@
+* text=auto eol=lf
+*.png binary
+*.ico binary
+*.jpg binary
+*.jpeg binary
+*.zip binary
+*.exe binary
+*.dll binary
+*.pyd binary
+*.so binary
+*.dylib binary
diff --git a/.github/workflows/ci.yml b/.github/workflows/ci.yml
new file mode 100644
index 0000000..d7e3127
--- /dev/null
+++ b/.github/workflows/ci.yml
@@ -0,0 +1,71 @@
+name: ci
+
+on:
+  push:
+    branches: [main]
+  pull_request:
+  workflow_dispatch:
+
+jobs:
+  verify:
+    strategy:
+      fail-fast: false
+      matrix:
+        include:
+          - os: ubuntu-latest
+            python: "3.12"
+          - os: windows-latest
+            python: "3.12"
+          - os: macos-latest
+            python: "3.12"
+
+    runs-on: ${{ matrix.os }}
+    env:
+      QT_QPA_PLATFORM: offscreen
+      PYTHONIOENCODING: utf-8
+
+    steps:
+      - uses: actions/checkout@v4
+
+      - uses: actions/setup-python@v5
+        with:
+          python-version: ${{ matrix.python }}
+          cache: pip
+
+      - name: Install FFmpeg (Ubuntu)
+        if: runner.os == 'Linux'
+        run: |
+          sudo apt-get update
+          sudo apt-get install -y ffmpeg fonts-noto-cjk libegl1 libgl1 libxkbcommon-x11-0 libdbus-1-3
+
+      - name: Install FFmpeg (macOS)
+        if: runner.os == 'macOS'
+        run: brew install ffmpeg
+
+      - name: Install FFmpeg (Windows)
+        if: runner.os == 'Windows'
+        shell: pwsh
+        run: |
+          if (-not (Get-Command ffmpeg -ErrorAction SilentlyContinue)) {
+            choco install ffmpeg -y --no-progress
+          }
+          ffmpeg -version
+
+      - name: Install project
+        run: |
+          python -m pip install --upgrade pip
+          python -m pip install -e ".[dev]"
+
+      - name: Lint
+        run: |
+          ruff check src tests scripts
+          ruff format --check src tests scripts
+
+      - name: Type check
+        run: mypy src/video_text_app
+
+      - name: Test
+        run: pytest -q
+
+      - name: Build smoke import
+        run: python -c "import video_text_app; import video_text_app.application.pipeline; print(video_text_app.__version__)"
diff --git a/.gitignore b/.gitignore
new file mode 100644
index 0000000..3e18ea9
--- /dev/null
+++ b/.gitignore
@@ -0,0 +1,42 @@
+# Python
+__pycache__/
+*.py[cod]
+*.pyd
+.venv/
+venv/
+env/
+*.egg-info/
+.eggs/
+
+# Tooling
+.pytest_cache/
+.mypy_cache/
+.ruff_cache/
+.coverage
+.coverage.*
+htmlcov/
+build/
+dist/
+dist-wheel/
+*.spec.bak
+
+# Runtime data
+data/
+outputs/
+out/
+*.db
+*.db-*
+*.sqlite
+*.sqlite3
+logs/
+models/
+*.log
+.env
+config.json
+
+# OS / IDE
+.DS_Store
+Thumbs.db
+.idea/
+.vscode/
+*.swp
diff --git a/CHANGELOG.md b/CHANGELOG.md
new file mode 100644
index 0000000..77a3c13
--- /dev/null
+++ b/CHANGELOG.md
@@ -0,0 +1,27 @@
+# Changelog
+
+## [0.1.0] — 2026-10-31
+
+### Added
+
+- 独立 PySide6 桌面工作台：新建任务、任务列表、结果库、设置、帮助。
+- 本地视频垂直切片：FFmpeg 音频提取/分片、faster-whisper 独立进程转写、时间戳、取消、错误和检查点重试。
+- 平台适配器：YouTube、抖音、快手、西瓜视频、小红书、直链、通用公开页面；不绕过访问控制。
+- 附件解析：TXT/MD/PDF/DOCX/JSON/CSV；位置保留、分块与超长保护。
+- 确定性证据关联：关键词、问答、摘要、结构化笔记、脚本、附件对照；证据完整性校验。
+- 三栏结果阅读器：搜索、高亮、编辑并保存修订、重点标记、复制引用、时间戳定位、导出。
+- 导出：JSON、Markdown、TXT、SRT、VTT、DOCX；自动导出与手动重导出。
+- SQLite 元数据 + 版本化迁移；任务/来源/片段/结论/导出/审计。
+- 主题系统：亮色、暗色、跟随系统；Design Tokens、QSS、对比度测试。
+- 结构化脱敏日志、7 天保留清理、中断恢复、路径/SSRF/大小/时长/磁盘配额。
+- Python API、CLI、AI Skill 薄适配器；共享同一应用服务。
+- PyInstaller spec、Windows/Unix 构建脚本、三平台 CI 骨架；Windows onedir 构建/启动冒烟通过。
+- 78 个单元/集成/UI 测试；Ruff、mypy 检查通过。
+
+### Known limitations
+
+- 当前环境只验证 Windows 11 + Python 3.12；macOS/Linux 安装包未在目标机验收。
+- 真实社交平台网络下载未纳入 CI；平台策略变化可能导致适配器失效。
+- 说话人分离、翻译、OCR/画面文字、云端转写/LLM 未启用；界面明确提示。
+- 跨任务内容哈希缓存、PDF/Notion/飞书导出未实现。
+- 安装器、代码签名与 FFmpeg 随包分发许可证审查尚未完成。
diff --git a/LICENSE b/LICENSE
new file mode 100644
index 0000000..5f8576b
--- /dev/null
+++ b/LICENSE
@@ -0,0 +1,21 @@
+MIT License
+
+Copyright (c) 2026 AI Video Text contributors
+
+Permission is hereby granted, free of charge, to any person obtaining a copy
+of this software and associated documentation files (the "Software"), to deal
+in the Software without restriction, including without limitation the rights
+to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
+copies of the Software, and to permit persons to whom the Software is
+furnished to do so, subject to the following c
```

## 自审清单
- [ ] diff 只包含任务所需的最小改动，无调试残留/死代码
- [ ] 每个改动点可对应一个需求或一个失败用例
- [ ] 改动前失败的用例现在通过，且未破坏已有测试
- [ ] 已处理至少 2 个边界情况
- [ ] 错误路径行为明确，不静默吞错
- [ ] 无明文密钥 / 硬编码路径 / 平台假设泄漏

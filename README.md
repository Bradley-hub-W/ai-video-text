# AI Video Text

**本地优先的视频文字提取工作台**：输入一个或多个视频链接或本地视频，附加 TXT / Markdown / PDF / DOCX / JSON / CSV 资料和任务说明，得到带时间戳、可追溯证据的转写与结构化结论。

![新建任务](docs/screenshots/new-task.png)

## 核心能力

- **一个任务组合多种输入**：公开视频链接、本地视频、附件与文字说明。
- **平台适配器**：YouTube、哔哩哔哩（B站）、抖音、快手、西瓜视频、小红书、直链与通用公开页面；遇到登录、验证码、DRM、地域限制时停止并说明原因，不绕过访问控制。
- **本地转写**：FFmpeg 音频提取/分片 + faster-whisper 独立进程；支持取消、超时、检查点与重试。
- **可选云端分析模型**：本地规则引擎负责离线抽取；也可在设置中接入任意 OpenAI 兼容大模型（DeepSeek、OpenAI、通义千问、智谱 GLM、Ollama 等），用于真正的摘要、问答与要点归纳。可保存多条配置但同一时刻只用一条，API Key 用 Windows DPAPI 按当前用户加密保存在本机。
- **附件关联**：TXT/MD/PDF/DOCX/JSON/CSV；保留页码、段落、行号、JSON 路径；关键词、问答、摘要、结构化笔记、脚本、对照分析。
- **证据可追溯**：每条结论都引用视频时间戳或附件位置；证据引文必须与原文一致；没有证据时明确“未找到”。
- **三栏结果阅读器**：搜索、高亮、编辑并保存修订、重点标记、复制引用、时间戳定位、导出。
- **导出**：JSON、Markdown、TXT、SRT、WebVTT、DOCX。
- **本地优先与隐私**：7 天保留、结构化脱敏日志、SSRF/路径/大小/时长/磁盘配额；云端分析默认关闭，只发送文本。
- **自动化接口**：Python API、`video-text` CLI、可选 AI Skill，全部复用同一应用服务。

![任务进度与结果入口](docs/screenshots/task-progress.png)

![结果阅读器](docs/screenshots/reader-light.png)

暗色主题：

![暗色结果阅读器](docs/screenshots/reader-dark.png)

## 快速开始

### 1. 安装

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"
video-text-gui
```

macOS / Linux：

```bash
python3.12 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
video-text-gui
```

需要 FFmpeg/ffprobe。可在设置中指定路径；打包版可将其放在 `vendor/ffmpeg/bin/`。

### 2. 首次运行

本地转写首次使用某模型时需要下载（默认 `small`）。不希望等待可先改用 `tiny`/`base`，或预置模型目录。之后可离线转写。

不想只看「原文摘句」、需要真正的摘要与问答时，打开 **设置 → 模型与 API**：选择分析引擎为「云端大模型」，挑选供应商（或自定义 Base URL），填入模型名与 API Key，点「保存并测试连接」即可。可以「新建」多条配置（不同供应商/模型/Key），但同一时刻只有一条「当前使用」。Key 用 Windows DPAPI 加密保存，不写入 `config.json`、结果或日志。

新建任务时**只有视频来源是必填**：一个链接或一个本地视频即可开始；附件、任务说明、输出格式全部可选，输出格式不勾选时自动使用 JSON + Markdown。

![模型与 API](docs/screenshots/settings.png)

### 3. CLI

```powershell
video-text extract --url "https://www.youtube.com/watch?v=..." --instruction "提炼 5 个观点" --format markdown,json --output .\out
video-text status TASK_ID
video-text batch --input urls.txt --output .\out --format json
video-text doctor
```

### 4. Python API

```python
from video_text_app.api import VideoTextClient

with VideoTextClient() as client:
    task = client.create_task({
        "local_video_paths": ["./demo.mp4"],
        "attachment_paths": ["./brief.pdf"],
        "task_instruction": "提取与登录、支付和退款有关的内容，引用时间戳。",
        "output_formats": ["json", "markdown", "srt"],
        "options": {"output_mode": "custom"},
    })
    result = client.wait_for_task(task.task_id).result
    print(result.items[0].related_content)
```

更多见 [开发者接口](docs/api.md) 和 [AI Skill](src/video_text_app/integrations/ai_skill/SKILL.md)。

### 5. 示例媒体与一键验证

仓库内置一段 21 秒中文 TTS 示例视频和规则附件：

- [examples/demo/demo.mp4](examples/demo/demo.mp4)
- [examples/demo/brief.txt](examples/demo/brief.txt)
- [示例使用说明](examples/demo/README.md)

一键检查代码质量与确定性本地流水线：

```powershell
.\scripts\verify.ps1
```

本机已用真实 `faster-whisper tiny` 模型对示例视频跑通完整任务：8 个阶段全部成功，生成 Markdown/JSON 与时间戳证据。首次模型下载较慢时，可在启动前设置 `HF_ENDPOINT=https://hf-mirror.com`。

## 单窗口界面（v0.3）

桌面端已从「侧边栏五页」改为单窗口流程：输入卡片 → 内联进度卡片 → 结果阅读器 / 导出。设置改为对话框；任务列表、结果库、帮助页与任务详情对话框已删除，后端、CLI、Python API 和 AI Skill 保持不变。

执行步骤与验收清单记录在 [REDESIGN_PLAN.md](REDESIGN_PLAN.md)。当前进度：

- [x] 后端新增 Bilibili 适配器（域名识别、平台标签、下载适配器）
- [x] 单窗口主界面与紧凑输入组件
- [x] 内联进度 / 完成摘要 / 查看、导出、新建任务
- [x] 设置页以对话框复用
- [x] 主入口切换到新窗口
- [x] ruff / mypy / pytest / offscreen UI 冒烟通过
- [x] 旧 UI 文件、过期截图、构建产物清理
- [ ] 真实平台链接手动验证（YouTube、B站、抖音、快手、小红书）

## 设计文档

- [界面重设计计划](REDESIGN_PLAN.md)
- [总体架构](docs/architecture/overview.md)
- [Design 设计系统](docs/design-system.md)
- [用户指南](docs/user-guide/getting-started.md)
- [需求追踪 / 验收对照](docs/requirements-traceability.md)
- [测试与验证](docs/testing.md)
- [代码审查结论](docs/review-summary.md)
- [开发路线](docs/roadmap.md)
- [打包发布](docs/packaging.md)
- [架构决策记录 ADR](docs/adr/)
- [第三方许可证清单](THIRD_PARTY_NOTICES.md)

## 工程结构

```text
src/video_text_app/
├── main.py                 # GUI 入口 + frozen worker 分派
├── api.py                  # 公开 Python API
├── application/            # TaskService、pipeline、分析、事件
├── domain/                 # Pydantic 模型、状态机、错误、端口
├── infrastructure/         # SQLite、存储、FFmpeg、适配器、解析器、转写
├── export/                 # JSON/Markdown/TXT/SRT/VTT/DOCX
├── integrations/           # CLI、AI Skill
├── ui/                     # PySide6 页面、组件、主题
└── workers/                # 独立转写进程
```

依赖方向：`UI / CLI / API / Skill → application → domain ← infrastructure`。UI 不直接下载视频或访问数据库；自动化接口不复制业务规则。

## 测试与质量

```powershell
.\scripts\verify.ps1
```

或分别执行：

```powershell
ruff check src tests scripts
ruff format --check src tests scripts
mypy src/video_text_app
pytest -q
```

当前本地结果（Windows 11 / Python 3.12 / PySide6 6.12）：

```text
ruff:   All checks passed
format: 97 files already formatted
mypy:   Success: no issues found in 74 source files
pytest: 108 passed
```

UI 截图可离线生成：

```powershell
$env:QT_QPA_PLATFORM = "offscreen"
$env:QT_QPA_FONTDIR = "C:\Windows\Fonts"
python scripts/smoke_ui.py
```

核心流水线无模型 smoke：

```powershell
python scripts/smoke_core.py
```

Windows 打包冒烟：`dist\ai-video-text\ai-video-text.exe --version`、`--transcribe-worker --help` 通过，offscreen GUI 启动并完成 SQLite 迁移。

## 安全边界

- 只处理用户有权访问和使用的公开内容；不绕过登录、验证码、付费墙、地域限制、DRM 或其他访问控制。
- 不自动发布到第三方平台；不把推断伪装成视频原话。
- 不默认永久保存原视频；任务数据默认 7 天保留，可配置。
- 本地视频原文件不被复制、修改或删除。
- 密钥可来自环境变量（`VIDEO_TEXT_LLM_API_KEY` / `OPENAI_API_KEY`）或设置页；保存到本机时使用 Windows DPAPI 加密，不写入源码、数据库、结果或日志；URL 查询参数/Cookie/Token 脱敏。
- 导出路径对自动化调用默认受限；桌面/CLI 的显式用户选择才允许外部目录。

## 当前状态

v0.3 将桌面端简化为单窗口流程，并新增 B站（哔哩哔哩）支持。

v0.2 在 v0.1 的本地骨架上补齐了模型选择与 API 接入：

- 桌面、CLI、API、Skill 已打通；本地视频/直链/通用页面路径完成。
- 转写仍完全本地；内容分析可选本地规则或云端大模型，云端只上传文本，失败自动回退并在结果中说明。
- Windows onedir 包已构建并通过启动冒烟；安装器、签名和 macOS/Linux 目标机验收待补。
- 真实平台下载未纳入 CI；平台策略变化可能导致适配器失效。
- 云端转写、说话人分离、翻译、OCR/画面文字未启用；界面会明确提示，而不是静默丢弃。
- 跨任务内容哈希缓存、PDF/Notion/飞书导出列入后续路线。

## License

应用代码 MIT。第三方组件与 FFmpeg 分发要求见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。

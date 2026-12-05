# 架构设计：AI Video Text

文档状态：实现基线（v0.1）  
关联需求：视频内容提取独立软件需求规格说明书 v2.1  
适用范围：Windows / macOS / Linux 桌面端；CLI、Python API 与 AI Skill 复用同一应用层。

## 1. 设计结论

第一版采用**本地优先的模块化单体桌面应用**：

- 一个可安装应用、一个代码仓库、一个 SQLite 元数据库。
- PySide6 只是入口之一；桌面 UI、CLI、Python API、AI Skill 都调用 `TaskService` 和同一条处理流水线。
- 下载、媒体、转写、附件解析、证据关联和导出通过端口/适配器隔离，不把供应商或平台写进核心。
- 所有耗时工作都在后台线程或独立进程执行，UI 线程只订阅进度事件。
- 默认保留任务数据 7 天；本地视频原文件只读引用，从不复制、修改或删除。

不引入微服务、消息队列、Redis 或 Kubernetes。只有未来出现多用户、浏览器访问或跨机器分发需求时，才在应用层之外增加 FastAPI 与任务队列，并复用现有领域流程。

## 2. 上下文与数据流

```mermaid
flowchart LR
    U[用户] --> UI[PySide6 桌面 UI]
    UI --> SVC[TaskService\n应用服务]
    CLI[CLI] --> SVC
    API[Python API] --> SVC
    SKILL[AI Skill] --> SVC
    SVC --> Q[有界线程池\n任务协调器]
    Q --> PIPE[ExtractionPipeline]
    PIPE --> ADAPTER[平台适配器\n公开页面/直链]
    PIPE --> MEDIA[FFmpeg / ffprobe]
    PIPE --> ENGINE[转写引擎\n独立进程]
    PIPE --> PARSER[附件解析器]
    PIPE --> ANALYZE[本地证据关联]
    PIPE --> EXPORT[结果导出器]
    ADAPTER --> FS[(任务文件夹)]
    MEDIA --> FS
    ENGINE --> FS
    PARSER --> FS
    ANALYZE --> DB[(SQLite)]
    EXPORT --> FS
    SVC <--> DB
    SVC -- ProgressEvent --> UI
    SVC -- ProgressEvent --> CLI
    SVC -- ProgressEvent --> API
```

### 2.1 一次任务的时序

```mermaid
sequenceDiagram
    participant UI as 桌面/CLI/API
    participant S as TaskService
    participant R as SQLite
    participant P as Pipeline
    participant A as Adapter
    participant M as FFmpeg
    participant T as 转写进程
    UI->>S: create_task(request)
    S->>S: Pydantic 校验 + 配额/路径检查
    S->>R: INSERT task + 8 个 stage(PENDING)
    S->>P: submit(task_id)（线程池）
    P->>R: stage=VALIDATE/RUNNING
    P->>A: resolve(url) / probe(local)
    A-->>P: metadata
    P->>A: download(metadata)
    A-->>P: media + sha256
    P->>M: probe + 提取/分片音频
    M-->>P: WAV chunks
    P->>T: JSON job（独立进程）
    T-->>P: transcript JSON + 进度行
    P->>P: 解析附件 + 证据关联
    P->>R: result + stages + exports
    S-->>UI: ProgressEvent（线程安全）
```

## 3. 分层与依赖

依赖方向：`UI/CLI/API/Skill -> application -> domain <- infrastructure`。

| 层 | 目录 | 职责 | 禁止事项 |
|---|---|---|---|
| 界面 | `ui/` | 页面、对话框、主题、Qt 事件桥 | 不启动下载、不运行 FFmpeg、不直接读写数据库 |
| 集成 | `integrations/` | CLI、AI Skill 薄适配 | 不复制业务规则 |
| 应用 | `application/` | 任务用例、流水线、事件、分析 | 不依赖 PySide6、不把平台逻辑写死 |
| 领域 | `domain/` | Pydantic 模型、状态机、错误、端口 | 不依赖基础设施 |
| 基础设施 | `infrastructure/` | SQLite、文件、FFmpeg、适配器、转写、解析 | 不决定产品流程 |
| 导出 | `export/` | JSON/Markdown/TXT/SRT/VTT/DOCX 渲染 | 不改变结果语义 |

`VideoTextClient` 是公开 Python API；`TaskService` 是唯一用例边界；`ExtractionPipeline` 只执行一个任务。UI、CLI、API、Skill 不共享任何隐式全局状态。

## 4. 核心模块

### 4.1 任务协调器

`TaskService` 负责：

- 请求校验、配额与路径预检。
- 任务创建、状态/阶段持久化、进度事件发布。
- 有界 `ThreadPoolExecutor`（默认并发 2，可配置 1–4）。
- 取消信号的登记与传播。
- 重试：保留任务 ID 与检查点，重置阶段后重新排队。
- 启动恢复：上次进程中断的活跃任务标记为可重试失败，不自动伪造成功。
- 保留期清理、任务删除、导出入口。

### 4.2 流水线

`ExtractionPipeline` 的 8 个阶段：

1. `VALIDATE`：输入/配额/FFmpeg/本地路径/附件预检。
2. `RESOLVE`：平台解析、本地媒体探测、来源检查点复用。
3. `DOWNLOAD`：网络下载或读取本地文件；逐来源容错。
4. `AUDIO`：FFprobe 校验、单声道 16 kHz WAV、音量归一化、长音频分片。
5. `TRANSCRIBE`：独立进程转写；按分片偏移合并时间戳。
6. `ATTACHMENTS`：TXT/MD/PDF/DOCX/JSON/CSV 解析，保留位置；长文分块。
7. `ANALYZE`：关键词/主题/问答/对照/脚本等确定性证据关联。
8. `GENERATE`：组装统一结果，自动导出请求的格式，写入最终状态。

每个阶段都有 `PENDING/RUNNING/SUCCEEDED/FAILED/CANCELLED` 状态、开始/结束时间、耗时、尝试次数、错误和产物列表。

### 4.3 状态机

```text
PENDING -> VALIDATING -> RESOLVING -> DOWNLOADING -> MEDIA_READY
MEDIA_READY -> TRANSCRIBING -> ENRICHING -> GENERATING -> COMPLETED
任意活动状态 -> FAILED
任意活动状态 -> CANCELLED
FAILED/CANCELLED -> PENDING（显式重试）
```

多视频任务采用“逐来源容错”：单个来源失败会记录在结果条目和 `errors` 中，其余来源继续；全部失败时任务失败。部分成功时任务仍为 `COMPLETED`，但结果包含失败条目和可读错误。

### 4.4 检查点与幂等

任务目录：

```text
<data_root>/tasks/<task_id>/
├── media/item_001/source.mp4     # 网络来源；本地视频不复制
├── audio/item_001/audio.wav      # 或 chunk_000.wav ...
├── audio/item_001/audio.json     # 分片清单与偏移
├── transcripts/item_001.json     # 转写检查点
├── documents/doc_001.json        # 附件解析检查点
└── result.json                   # 最终结果
```

- 重试时优先复用已下载媒体（探测有效性后）。
- 转写检查点存在则跳过音频提取和转写；`engine.calls` 不增加。
- 音频分片清单存在且文件齐全时复用。
- 平台适配器的下载器支持 HTTP Range/断点续传。
- 所有写 JSON 使用临时文件 + `os.replace` 原子替换。

### 4.5 事件与进度

`EventBus` 是线程安全的进程内发布/订阅。工作线程发布 `ProgressEvent`；Qt 桥接对象把事件转成 Qt queued signal，UI 在 GUI 线程消费。CLI 直接打印节流进度。事件不包含完整转写、附件内容或密钥。

### 4.6 数据实体

| 表 | 作用 |
|---|---|
| `tasks` | 请求、状态、进度、错误、结果 JSON、保留时间 |
| `task_stages` | 每阶段状态、尝试、耗时、错误、产物 |
| `video_sources` | 原始/解析 URL、平台、标题、时长、哈希、媒体路径 |
| `attachments` | 文件元信息、解析状态、内容块索引 |
| `segments` | 可编辑转写片段、原文、置信度、说话人、重点标记 |
| `findings` | 结论、证据 JSON、状态（found/not_found/inferred） |
| `exports` | 导出格式、路径、时间、schema 版本 |
| `task_events` | 状态审计；不含内容 |
| `schema_migrations` | 迁移版本 |

SQLite 使用 WAL、外键、30 秒 busy timeout；迁移按数字版本一次性应用。

## 5. 关键端口

```python
class PlatformAdapter(Protocol):
    name: str
    def can_handle(self, url: str) -> bool: ...
    def resolve(self, url, *, cancel=None) -> VideoMetadata: ...
    def download(self, metadata, output_dir, *, cancel=None, progress=None) -> DownloadedVideo: ...

class TranscriptionEngine(Protocol):
    name: str
    def transcribe(self, audio, *, language="auto", cancel=None, progress=None) -> Transcript: ...
```

附件解析器按扩展名注册；导出器按格式注册。新增平台不需要修改转写、附件或结果代码；新增转写引擎不需要修改 UI 或流水线调用点。

## 6. 安全与隐私边界

参照需求 §15，实现如下：

- **访问控制不绕过**：不做 Cookie 注入、登录模拟、验证码识别、DRM 解密；`PLATFORM_RESTRICTED` 终止自动处理并提示本地文件兜底。
- **URL/SSRF**：只允许 HTTP(S)，拒绝凭据内嵌、localhost、私有/保留 IP 和解析到私有地址的域名；直链重定向逐跳校验。
- **路径**：任务 ID 白名单、导出文件名去除路径分隔符、内部文件解析到任务目录；自动化导出的目标必须位于应用导出目录、当前工作目录或 `VIDEO_TEXT_EXPORT_ROOTS`，桌面/CLI 的用户显式选择才允许外部目录。
- **子进程**：参数数组、`shell=False`、超时、取消、输出截断；FFmpeg/转写进程均受控。
- **配额**：并发数、视频数量、视频/附件大小、时长、附件字符数、磁盘余量。
- **凭据**：密钥从环境变量读取，不出现在配置、数据库、结果、日志；UI 只显示是否配置。
- **日志**：结构化 JSON，URL 查询参数、Authorization、Cookie、Token、API key 脱敏；不记录完整转写/附件。
- **保留**：默认 7 天，启动和每 6 小时清理；删除任务同时清理数据库记录与任务目录。本地视频原文件从不删除。

## 7. 并发与性能

- 网络 I/O 与媒体处理在任务线程中；模型推理在独立 Python 进程，避免 GIL/内存崩溃影响 UI。
- `ThreadPoolExecutor` 有界并发（1–4，默认 2）。
- 音频 30 分钟分片；时间戳按分片偏移合并。
- 同任务重试复用检查点，避免重复下载/转写。
- SQLite 单写事务短小；进度事件节流到约 6–7 次/秒。
- 结果阅读器使用 Qt 表格与延迟内容加载，避免长转写阻塞界面。
- 相同视频的跨任务内容哈希缓存列为后续优化（schema 已保存 `media_hash`，当前未启用跨任务复用）。

## 8. 可扩展点

| 扩展 | 位置 | 约束 |
|---|---|---|
| 新平台 | `infrastructure/adapters/` + `registry.py` | 只解析公开内容；统一错误映射 |
| 云转写 | 实现 `TranscriptionEngine` | 密钥只从环境变量 |
| 翻译/说话人分离 | 扩展 `TranscriptSegment` 与引擎能力 | 不支持的选项必须显式警告，不能静默丢弃 |
| 新附件格式 | `DocumentParser` + registry | 保留位置；不得静默截断 |
| LLM 关联 | `application/llm_analysis.py` + `infrastructure/llm/` | 模型只返回片段编号；引文由本地填充并通过证据完整性校验；失败回退本地规则 |
| 服务器版 | 新 FastAPI 外壳 + 共享 application | 不复制业务逻辑 |
| 浏览器 UI | 新前端 + 本机 loopback 服务 | 短期令牌、仅 loopback、不绕过授权/配额 |

## 9. 部署与发布

- 源码运行：`pip install -e .`，`video-text-gui` / `video-text`。
- 打包：PyInstaller `packaging/video_text_app.spec`；Windows 使用 `scripts/build_windows.ps1`。
- FFmpeg 与模型不写入源码；安装包需要按目标 OS 审查 FFmpeg 二进制许可证。
- 发布前在目标 OS 验证：全新安装、升级数据库、模型/FFmpeg 路径、卸载与数据保留。
- 当前环境只验证了 Windows 11 + Python 3.12；macOS/Linux 安装包脚本已提供但未在目标机执行验收。

## 10. 设计取舍

详见 `docs/adr/`：

- ADR-0001：本地优先模块化单体。
- ADR-0002：转写使用独立进程。
- ADR-0003：默认确定性、可追溯的抽取式分析。
- ADR-0004：导出路径分级授权。
- ADR-0005：默认 7 天保留与最小化日志。

## 11. 已知边界

- 第一版不包含 OCR、画面文字识别、真实说话人分离和翻译；UI 明确提示而非静默忽略。
- 云端文本分析已可选（OpenAI 兼容接口，Key 用 DPAPI 加密）；云端转写仍未实现。
- 国内平台适配器通过 yt-dlp 的公开页面能力实现；平台策略变化可能使适配器失效，任务会返回可读错误并保留本地文件路径。
- 跨任务视频哈希缓存、PDF/Notion/飞书导出为后续阶段。
- 打包验收需要在 macOS/Linux 目标机补充。

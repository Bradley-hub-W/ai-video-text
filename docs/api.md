# 开发者接口：Python API、CLI 与 AI Skill

桌面 UI 是产品主体；以下接口是可选的自动化扩展，共享同一应用服务和业务规则。

## 1. Python API

```python
from video_text_app.api import VideoTextClient

with VideoTextClient() as client:
    task = client.create_task(
        {
            "video_urls": ["https://www.youtube.com/watch?v=..."],
            "attachment_paths": ["./brief.pdf"],
            "task_instruction": "只提取与登录、支付和退款有关的内容，引用时间戳。",
            "language": "auto",
            "output_formats": ["json", "markdown", "srt"],
            "options": {
                "include_timestamps": True,
                "output_mode": "custom",
                "remove_ads": False,
            },
        }
    )
    finished = client.wait_for_task(task.task_id, timeout=3600)
    print(finished.status, finished.progress)
    result = client.get_result(task.task_id)
    files = client.export_result(task.task_id, formats=["markdown"])
```

### 1.1 客户端方法

| 方法 | 说明 |
|---|---|
| `create_task(request, wait=False, timeout=None)` | 创建任务；`wait=True` 同步等待 |
| `create_and_wait(request, timeout=None)` | 创建并等待 |
| `get_task(task_id)` | 获取任务、阶段与结果 |
| `list_tasks(query, status, platform, limit)` | 查询任务 |
| `wait_for_task(task_id, timeout)` | 轮询直到终态 |
| `cancel_task(task_id)` | 请求取消 |
| `retry_task(task_id)` | 重试失败/取消任务，复用检查点 |
| `delete_task(task_id)` | 删除任务和文件 |
| `rename_task(task_id, name)` | 重命名 |
| `get_result(task_id)` | 获取 `TaskResult` |
| `export_result(task_id, formats, target_dir, allow_external=False)` | 导出 |
| `update_segment(task_id, item_index, segment_id, text, is_highlight)` | 编辑/标记转写 |
| `subscribe(listener)` | 订阅 `ProgressEvent`；返回取消订阅函数 |
| `cleanup_expired()` | 按保留策略清理 |
| `close()` | 关闭执行器 |

`allow_external=False` 时，`target_dir` 必须位于应用导出目录、当前工作目录或 `VIDEO_TEXT_EXPORT_ROOTS`；桌面/CLI 的用户显式选择通过 `allow_external=True`。

### 1.2 请求对象

```json
{
  "request_id": "optional-id",
  "video_urls": ["https://example.com/video/123"],
  "local_video_paths": [],
  "attachment_paths": [],
  "attachment_text": "可选规则或背景说明",
  "task_instruction": "提取与产品功能相关的内容，并输出五条要点",
  "language": "auto",
  "output_formats": ["json", "markdown", "txt"],
  "options": {
    "include_timestamps": true,
    "speaker_diarization": false,
    "translate_to": null,
    "summarize": true,
    "remove_ads": false,
    "max_duration_seconds": 7200,
    "output_mode": "summary"
  }
}
```

- `video_urls` 与 `local_video_paths` 至少一项；可同时提供。
- `output_mode`：`transcript`/`summary`/`qa`/`keyword_extract`/`structured_notes`/`script`/`comparison`/`custom`；省略时由说明自动决定。
- `language`：`auto` 或 ISO 639-1/639-3（可带地区后缀）。
- `speaker_diarization` 与 `translate_to` 当前会生成明确警告而不产生对应数据；在 UI 中对应项禁用。
- `output_formats` 支持 `json`、`markdown`、`txt`、`srt`、`vtt`、`docx`。

### 1.3 结果对象

```json
{
  "task_id": "task_20261031_120000_ab12cd",
  "status": "COMPLETED",
  "created_at": "2026-10-31T04:00:00+00:00",
  "completed_at": "2026-10-31T04:06:00+00:00",
  "items": [
    {
      "index": 1,
      "source": {
        "platform": "youtube",
        "original_url": "https://...",
        "title": "示例视频",
        "author": "作者",
        "duration_seconds": 600
      },
      "status": "completed",
      "transcript": {
        "full_text": "……",
        "language": "zh",
        "engine": "faster-whisper",
        "segments": [
          {
            "segment_id": "seg_...",
            "start": 32.4,
            "end": 51.2,
            "text": "原话",
            "confidence": 0.91,
            "edited": false
          }
        ]
      },
      "related_content": [
        {
          "finding_id": "find_...",
          "topic": "退款",
          "summary": "视频原话：……",
          "status": "found",
          "evidence": [
            {
              "segment_id": "seg_...",
              "start": 32.4,
              "end": 51.2,
              "quote": "原话"
            }
          ]
        }
      ],
      "warnings": []
    }
  ],
  "errors": [],
  "warnings": [],
  "schema_version": "1.0"
}
```

- `status`：`found` / `not_found` / `inferred`；当前本地分析器只产出前两种。
- 每条视频证据都带 `segment_id` 与时间戳；附件证据带 `document_id`、`file_name` 和 `location`。
- `TaskResult` 可直接 `model_dump_json()`；JSON 导出包含 `task_name` 扩展字段。

### 1.4 进度事件

```python
def on_event(event):
    print(event.task_id, event.stage, event.stage_status, event.progress)

unsubscribe = client.subscribe(on_event)
...
unsubscribe()
```

`ProgressEvent` 字段：`task_id`、`task_status`、`stage`、`stage_status`、`progress`、`stage_progress`、`message`、`timestamp`、`error`。

### 1.5 错误

所有应用错误包含：

```json
{
  "code": "PLATFORM_RESTRICTED",
  "message": "平台要求登录、验证码或其他访问限制。本软件不会绕过访问控制。",
  "retryable": false,
  "next_action": "请改用你有权处理的本地视频。",
  "stage": "RESOLVE",
  "details": {"platform": "douyin"}
}
```

| Code | 含义 | 默认可重试 |
|---|---|---|
| `INVALID_REQUEST` | 请求参数非法 | 否 |
| `INVALID_URL` | URL 格式/协议/地址非法 | 否 |
| `UNSUPPORTED_PLATFORM` | 不支持的平台/链接 | 否 |
| `PLATFORM_RESTRICTED` | 登录、验证码、访问控制、DRM | 否 |
| `VIDEO_NOT_FOUND` | 视频不存在或删除 | 否 |
| `DOWNLOAD_FAILED` | 网络/限流/下载失败 | 是 |
| `MEDIA_INVALID` | 文件损坏、无音轨、超限 | 否 |
| `AUDIO_EXTRACTION_FAILED` | FFmpeg/音频处理失败 | 是 |
| `TRANSCRIPTION_FAILED` | 转写失败 | 是 |
| `ATTACHMENT_UNREADABLE` | 附件无法读取 | 否 |
| `ATTACHMENT_UNSUPPORTED` | 附件格式不支持 | 否 |
| `CONTEXT_TOO_LARGE` | 超出上下文/字符限制 | 否 |
| `GENERATION_FAILED` | 关联/结果生成失败 | 是 |
| `TASK_CANCELLED` | 任务取消 | 否 |
| `INTERNAL_ERROR` | 未分类错误 | 是 |
| `TASK_NOT_FOUND` | 任务/片段不存在（应用扩展） | 否 |
| `EXPORT_FAILED` | 导出失败（应用扩展） | 是 |

## 2. CLI

安装后提供 `video-text`：

```bash
video-text extract \
  --url "https://example.com/video" \
  --attachment "./brief.pdf" \
  --instruction "提取与产品功能相关的内容" \
  --format markdown,json \
  --output ./outputs
```

批量：

```bash
video-text batch --input urls.txt --output ./outputs --format json
```

查看/取消/重试/导出：

```bash
video-text status TASK_ID
video-text cancel TASK_ID --wait
video-text retry TASK_ID
video-text list --status COMPLETED --limit 20
video-text export TASK_ID --format markdown,srt --output ./outputs
video-text cleanup --days 7
video-text doctor --json
```

- 进度写标准输出；诊断/错误写标准错误。
- 失败/部分失败返回非零退出码；成功为 0。
- `extract` 默认等待完成；CLI 进程退出后任务不会独立驻留，长任务请使用 Python API 或保持 CLI 运行。
- 用户显式 `--output` 允许外部目录；自动化调用默认只允许配置的导出根目录。
- `video-text doctor` 检查 FFmpeg/ffprobe、PySide6、yt-dlp、faster-whisper、SQLite 数据目录与写入权限。

## 3. AI Skill

`src/video_text_app/integrations/ai_skill/` 提供：

- `manifest.json`：工具描述与 JSON Schema。
- `skill.py`：`ExtractionSkill` 薄适配器。
- `SKILL.md`：Agent 使用说明。

```python
from video_text_app.integrations.ai_skill.skill import ExtractionSkill

with ExtractionSkill() as skill:
    created = skill.create_extraction_task(
        video_urls=["https://example.com/video"],
        task_instruction="提取退款相关内容",
    )
    task_id = created["task_id"]
```

工具：`create_extraction_task`、`get_extraction_task`、`cancel_extraction_task`、`get_extraction_result`、`export_extraction_result`。

边界：

- 只调用 `VideoTextClient`/应用服务；不直接访问 SQLite 或任务文件。
- 无内建网络监听；如需独立宿主，仅允许 loopback 与短期授权令牌，并复用同一授权、配额、删除和合规策略。
- 不提供绕过访问控制的能力。

## 4. 配置与环境变量

| 变量 | 默认 | 说明 |
|---|---|---|
| `VIDEO_TEXT_DATA_DIR` | 平台用户数据目录 | 数据根目录，重启生效 |
| `VIDEO_TEXT_ENGINE` | `faster-whisper` | 转写引擎 |
| `VIDEO_TEXT_WHISPER_MODEL` | `small` | 本地模型 |
| `VIDEO_TEXT_WHISPER_DEVICE` | `auto` | `auto`/`cpu`/`cuda` |
| `VIDEO_TEXT_WHISPER_COMPUTE` | `int8` | 计算精度 |
| `VIDEO_TEXT_MAX_CONCURRENT_TASKS` | `2` | 并发任务 |
| `VIDEO_TEXT_MAX_VIDEOS` | `10` | 单任务视频数 |
| `VIDEO_TEXT_MAX_DURATION` | `7200` | 单视频秒数 |
| `VIDEO_TEXT_MAX_VIDEO_BYTES` | 4 GiB | 单视频大小 |
| `VIDEO_TEXT_MAX_ATTACHMENT_BYTES` | 50 MiB | 单附件大小 |
| `VIDEO_TEXT_RETENTION_DAYS` | `7` | 保留天数 |
| `VIDEO_TEXT_FFMPEG` / `VIDEO_TEXT_FFPROBE` | PATH | 可执行文件 |
| `VIDEO_TEXT_EXPORT_ROOTS` | 空 | 自动化导出额外允许根目录（`os.pathsep` 分隔） |
| `VIDEO_TEXT_LOG_LEVEL` | `INFO` | 日志级别 |

云端分析模型通过设置页或环境变量配置：`VIDEO_TEXT_ANALYSIS_ENGINE`（`local`/`llm`）、`VIDEO_TEXT_LLM_BASE_URL`、`VIDEO_TEXT_LLM_MODEL`、`VIDEO_TEXT_LLM_API_KEY`。设置页可保存多条 `llm_profiles` 并用 `llm_active_profile` 单选当前使用的一条；API Key 按配置 id 存入同一个 DPAPI 加密文件，不写入 `config.json`、数据库、结果或日志；环境变量优先。云端转写仍未实现。

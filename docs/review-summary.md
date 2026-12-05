# 审查结论（提交前自审）

- 任务：按需求规格设计并实现 `ai-video-text` 本地优先桌面应用。
- 结论：**通过（MVP 基线）**。核心闭环、证据链、导出、取消/重试、UI 与自动化接口均有测试或 smoke 证据；已知限制已在 README/验收对照中披露。
- 审查工具：Ruff、mypy、pytest、`scripts/smoke_core.py`、`scripts/smoke_ui.py`、PyInstaller 启动冒烟。完整工具报告见 `docs/auto-review-report.md`。

## 改了什么

| 范围 | 内容 |
|---|---|
| 产品与架构 | 模块化单体、8 阶段流水线、SQLite 迁移、检查点、取消/重试、事件总线 |
| 输入/下载 | 本地视频、直链、YouTube/抖音/快手/西瓜/小红书适配器、SSRF/大小/时长/配额 |
| 媒体与转写 | FFmpeg 音频分片/归一化、faster-whisper 独立进程、超时/取消 |
| 附件与证据 | TXT/MD/PDF/DOCX/JSON/CSV；位置保留；关键词/问答/摘要/脚本/对照；证据完整性强校验 |
| 桌面 UI | 新建任务、任务列表（含日期筛选）、结果库、设置、帮助、任务详情、三栏阅读器、主题与窄屏 |
| 输出 | JSON/Markdown/TXT/SRT/VTT/DOCX、自动导出、手动重导出、导出路径分级授权 |
| 接口 | Python API、CLI、AI Skill 薄适配；全部复用应用层 |
| 交付 | README、架构、Design、用户指南、API、测试、验收对照、ADR、打包、CI、许可证清单、截图 |

## 验证证据

### 自动化测试

```text
pytest -q                    -> 106 passed
ruff check src tests scripts -> All checks passed
ruff format --check          -> 100 files already formatted
mypy src/video_text_app      -> Success: no issues found in 77 source files
uv lock --check              -> consistent
```

测试覆盖：

- URL/平台/私网拒绝、请求校验、状态机。
- 附件解析位置、长文分块、空/损坏/超长文件。
- 关键词/问答/对照/摘要、证据引文一致性、去广告。
- 本地完整流水线、多视频、取消、重试复用转写检查点、编辑与重点标记。
- 六种导出、外部目录授权、数据库迁移/保留期/中断标记。
- API/Skill、CLI 参数、进程超时/取消、主题对比度、日志脱敏。
- 主窗口页面、结果库、阅读器搜索/编辑/窄屏。

### 修复闭环（复现 → 修复 → 重跑）

| 问题 | 失败证据 | 修复 | 重跑 |
|---|---|---|---|
| 任务 `COMPLETED` 早于最后阶段落盘，导致阶段状态可能仍为 RUNNING | `test_local_pipeline_end_to_end` 的 `all(stage.status is SUCCEEDED)` 失败 | 生成阶段先保存成功，再在 `_finalize_completed` 中写最终 COMPLETED 状态 | 集成测试 4 passed；全量 78 passed |
| 问答问题被整句作为关键词，导致“退款怎么处理？”未命中“退款” | `test_qa_found_and_not_found` 失败 | 问题拆分为 2–4 字词项，并优先选择在转写中出现的词 | QA 测试通过 |
| 重试返回时 worker 已进入 VALIDATING，状态断言不稳定 | `test_retry_reuses_transcript_checkpoint` 失败 | 重试返回本地排队的 PENDING 快照 | 检查点测试通过，engine 只调用 1 次 |
| 设置表单控件铺满整行 | 人工截图 | QFormLayout `FieldsStayAtSizeHint` + 最大宽度 | 设置页截图复核 |

### Smoke 证据

```text
scripts/smoke_core.py
  status: COMPLETED, findings 登录/支付/退款, exports json+markdown+srt
  Script completed successfully, no errors.

scripts/smoke_ui.py
  Screenshots for new task, tasks, library, settings, help, task detail, reader light/dark
  Script completed successfully, no errors.

PyInstaller Windows onedir
  ai-video-text.exe --version -> AI Video Text 0.1.0
  ai-video-text.exe --transcribe-worker --help -> worker help
  offscreen GUI launch -> alive, SQLite migration logged
```

## 边界用例

已覆盖/考虑：

- 无来源、重复来源、非法 URL、私有/localhost、非 HTTP 协议、凭据内嵌。
- 0 字节/损坏/不受支持附件、扫描 PDF 无文本、超长附件、GB18030。
- 无音轨、超时长/大小、磁盘不足、FFmpeg/ffprobe 缺失。
- 取消中的 FFmpeg/转写子进程、重试时转写检查点复用、多视频部分失败逻辑。
- 空转写/无语音、搜索无结果、编辑为空回退、关闭/删除任务。
- 导出外部目录默认拒绝、显式授权通过；文件名路径分隔符清洗。
- 亮/暗主题文本、按钮、状态色对比度；窄屏阅读器与主导航。

## 已知限制

- 真实社交平台下载未纳入 CI；平台策略变化可能导致适配器失效。
- 真实 whisper 模型已用 `tiny` + CPU/int8 对 21 秒中文 TTS 示例跑通；多模型/GPU/长视频质量矩阵未覆盖。
- macOS/Linux 安装包、签名、安装器未在目标机验收。
- 说话人分离、翻译、OCR/画面文字、云端转写、跨任务哈希缓存未实现；云端文本分析可选接入。
- FFmpeg 未默认打入 Windows 产物；发布前必须确定合规的 FFmpeg 分发方式。

## 提交门禁

- [x] 无临时复现脚本/调试残留（保留的是可复用 smoke 脚本）
- [x] 改动可对应需求/测试
- [x] 改动前失败用例已通过，既有测试未破坏
- [x] 失败路径有明确错误/下一步
- [x] 无明文密钥/硬编码本机路径进入产品代码
- [x] 日志脱敏、导出路径、SSRF 边界已测试
- [x] README、验收对照、CHANGELOG、用户文档同步

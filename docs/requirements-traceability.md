# 第一版验收对照与需求追踪

文档基线：需求规格说明书 v2.1（§18 第一版验收标准、§21 待确认事项）。  
实现版本：0.1.0。

## 1. §18 验收标准

| # | 标准 | 实现证据 | 状态 |
|---|---|---|---|
| 1 | 无需编程即可创建、查看、取消和导出任务 | `ui/main_window.py`、`ui/widgets/task_input.py`、`ui/widgets/task_result.py`、`result_reader.py`、`export_dialog.py`；`tests/integration/test_ui_smoke.py` | ✅ |
| 2 | 同一任务支持链接、本地视频、附件和文字说明组合 | `ExtractionRequest` + `NewTaskPage` + `ExtractionPipeline`；`test_local_pipeline_end_to_end` | ✅ |
| 3 | 至少支持 YouTube、通用直链和本地视频；其他目标平台有独立适配器和明确状态 | `adapters/registry.py`、`YouTubeAdapter`、`DouyinAdapter`、`KuaishouAdapter`、`XiguaAdapter`、`XiaohongshuAdapter`、`GenericAdapter`、`DirectFileAdapter`；平台识别单元测试 | ✅ 代码路径；真实平台受网络/平台策略影响，未做 CI 真网测试 |
| 4 | 至少解析 TXT、PDF、DOCX，并支持按关键词/说明关联片段 | `infrastructure/parsers/`、`application/analysis.py`；`test_parsers.py`、`test_analysis.py` | ✅ |
| 5 | 结果含原始转写、时间戳、相关内容、证据引文、附件位置、警告 | `SourceItem`/`Finding`/`Evidence`/`Location`；导出与流水线测试 | ✅ |
| 6 | JSON、Markdown 和字幕格式中至少三种输出 | JSON/Markdown/TXT/SRT/VTT/DOCX；`test_exports_all_supported_formats` | ✅ 六种 |
| 7 | 阶段进度、取消、失败原因和适当重试 | 8 阶段时间线；`cancel_task`/`retry_task`；`test_cancel_running_task`、`test_retry_reuses_transcript_checkpoint` | ✅ |
| 8 | 基本亮/暗/系统主题、键盘操作、对比度、窄屏适配 | `ui/theme/`、快捷键、`test_theme_accessibility.py`、阅读器紧凑布局测试 | ✅ |
| 9 | API/CLI/Skill 可选，软件核心无需它们 | 桌面入口不依赖 `integrations/`；`video-text` 与 `ExtractionSkill` 是薄封装 | ✅ |
| 10 | 不绕过登录/验证码/DRM；密钥和敏感内容不写日志 | `PLATFORM_RESTRICTED` 映射；无 Cookie 注入；密钥仅环境变量；脱敏测试 | ✅ 设计/实现；未进行真实 DRM 绕过测试（明确禁止） |

## 2. 需求章节映射

| 需求 | 实现/文档 |
|---|---|
| §5 产品形态/信息架构/页面 | `ui/` 页面；`docs/design-system.md` |
| §6 总体流程 | `application/pipeline.py`；`docs/architecture/overview.md` §2 |
| §7 输入/校验 | `domain/models.py`、`validators.py`、`TaskService` |
| §8 平台适配 | `infrastructure/adapters/`；统一 `PlatformAdapter` |
| §9 音频/转写 | `ffmpeg/media.py`、`transcription/`；独立进程 |
| §10 附件/关联 | `parsers/`、`analysis.py` |
| §11 结果/输出 | `domain/models.py`、`export/` |
| §12 工程架构 | `docs/architecture/overview.md`；端口/DI |
| §13 CLI | `integrations/cli/main.py` |
| §14 状态/错误 | `domain/states.py`、`errors.py` |
| §15 非功能 | 日志/配额/路径/保留；见架构 §6 |
| §16 项目结构 | 与建议结构一致（`src/video_text_app/...`） |
| §17 测试 | `tests/`、`docs/testing.md` |
| §19 路线 | 阶段 0–4 已拆分；见 `docs/roadmap.md` |
| §20 工程约束 | 模块化单体、后台执行、迁移、参数数组、无 shell、Skill 仅调用应用层 |
| §21 待确认 | 见下节默认决策 |

## 3. §21 产品决策（默认实现）

| 待确认项 | 当前决策 | 影响 |
|---|---|---|
| 首发 OS | Windows 优先验证；代码/打包脚本覆盖三平台 | macOS/Linux 安装包需目标机验收 |
| 默认转写 | 本地 faster-whisper（默认 small） | 首次需下载模型；隐私/离线友好 |
| 说话人分离/翻译/OCR/画面文字 | 第一版不实现；UI 禁用并解释/流水线警告 | 不静默伪造能力；后续通过引擎扩展 |
| 国内平台 | 仅处理用户主动提供的公开链接 | 不绕过访问控制 |
| 额外输出 | DOCX 已实现；PDF/Notion/飞书未实现 | 后续导出器 |
| 保存/保留 | 默认保存 7 天；本地原视频不删除 | 启动 + 每 6 小时清理 |

## 4. 已知差距/后续阶段

| 项目 | 状态 | 说明 |
|---|---|---|
| 真实平台 CI | 未纳入 | 平台测试易失效；单元路由/mock 覆盖；真实测试允许手动 |
| 真实模型矩阵 | 部分验证 | 21 秒中文 TTS 示例已用 tiny CPU/int8 跑通；多模型/GPU/长视频质量矩阵未覆盖 |
| 云端 LLM 分析 | 已实现（可选） | 仅文本；片段编号引用、本地填引文、失败回退；Key 用 DPAPI 加密 |
| 云端转写 | 未实现 | 端口存在；保持显式提示 |
| 说话人分离 | 未实现 | 选项禁用/警告 |
| 翻译 | 未实现 | 选项禁用/警告 |
| OCR/画面文字 | 未实现 | 扫描 PDF 返回可读错误 |
| 跨任务视频哈希缓存 | schema 有 `media_hash`，未启用 | 性能优化 |
| macOS/Linux 包 | 脚本已提供，未验收 | 目标 OS 构建 |
| PyInstaller 包 | spec/脚本已提供；Windows onedir 构建与启动冒烟通过 | 安装器/签名/macOS/Linux 目标机验收待补 |
| 服务器/浏览器形态 | 非第一版 | 共享应用层后再引入 |

## 5. 非功能需求核对

| 需求 | 实现 |
|---|---|
| 模块化/可替换 | 端口 + adapter/parser/engine registry |
| 类型/文档/单测 | Pydantic、类型注解、mypy、64 测试 |
| 配置分离 | `config.json` + `.env`/环境变量；密钥仅环境 |
| 异步/进度 | 后台线程 + 进程 + EventBus |
| 并发/配额 | 1–4 并发、视频/时长/大小/字符限制 |
| 缓存/幂等 | 媒体/音频/转写检查点；重试复用 |
| 日志/重试 | JSON 日志、错误分类、指数退避（下载） |
| 恢复 | 中断任务标记失败并可重试 |
| 安全/路径/SSRF | URL 校验、私网拒绝、路径白名单、导出分级授权 |
| 凭据/日志 | 环境变量、脱敏 |
| 删除/保留 | 任务删除、过期清理 |
| 合规 | 首次提示、禁用绕过、错误说明 |
| 可观测 | 任务/阶段/耗时/平台/大小/时长/语言/错误/重试 |

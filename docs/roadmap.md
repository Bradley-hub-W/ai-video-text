# 开发路线与阶段门槛

对应需求 §19。当前代码已跨过阶段 0–3 的最小闭环，并完成阶段 4 的接口与打包骨架；仍需目标 OS 安装包验收。

## 阶段 0：项目骨架与技术验证 ✅

- 仓库、`pyproject.toml`、Python/依赖版本范围、`.venv` 开发环境。
- SQLite 迁移框架、日志配置、路径/设置加载。
- PySide6 窗口启动与打包可行性（PyInstaller spec）。
- FFmpeg 检测、模型/下载边界。
- ADR：本地优先模块化单体、独立进程转写、抽取式分析、导出路径授权、保留策略。

完成门槛：应用可启动；数据库可读写；FFmpeg 检测可诊断；日志不泄密。

## 阶段 1：本地视频垂直切片 ✅

- 本地视频 → 音频提取/分片 → 转写（fake/真实引擎可替换）→ 时间戳片段 → 结果阅读器 → Markdown/SRT 导出。
- 任务状态、阶段进度、取消、失败提示、检查点/重试。
- 验收：`test_local_pipeline_end_to_end`、`test_cancel_running_task`、UI smoke。

## 阶段 2：附件关联和结果审核 ✅

- TXT/PDF/DOCX/JSON/CSV 解析；位置保留。
- 关键词/主题/问答/对照/摘要/脚本。
- 证据完整性校验；结果编辑器、搜索、复制、重点标记、导出。
- 验收：`test_parsers.py`、`test_analysis.py`、`test_ui_smoke.py`。

## 阶段 3：平台下载适配器 ⏳

- 统一 Adapter 接口；YouTube/直链/通用 + 抖音/快手/西瓜/小红书适配器类。
- URL fixture、错误映射、超时、取消、大小/时长校验。
- 真实平台测试依赖公开样例，允许失效；CI 不依赖真实视频。
- 剩余：真实平台回归样例集、平台策略变化的监控和手动验收。

## 阶段 4：打包发布与自动化接口 ⏳

- Python API、CLI、AI Skill（已完成）。
- PyInstaller spec 与 Windows 构建脚本（已完成骨架）。
- macOS/Linux 构建脚本/安装包、代码签名、升级迁移、卸载和数据保留验证（待目标 OS 执行）。
- 依赖/许可证审查：见 `THIRD_PARTY_NOTICES.md`。
- 验收门槛：目标 OS 全新机器安装；FFmpeg/模型资源路径正确；升级迁移通过；日志无敏感信息。

## 后续候选（未排期）

1. 云端转写/LLM 分析：严格证据校验、密钥管理、成本/配额。
2. 说话人分离/翻译/OCR：引擎能力矩阵与 UI 状态。
3. 跨任务内容哈希缓存。
4. PDF/Notion/飞书导出。
5. 服务器/浏览器形态：FastAPI + 队列；共享应用层。
6. 平台适配器插件包与社区贡献流程。

## 每个阶段门槛

- `ruff check src tests scripts` 通过。
- `mypy src/video_text_app` 通过。
- `pytest -q` 通过；关键 UI 手动验收。
- 日志无敏感信息；用户文档/CHANGELOG 同步。
- 重大选型落 ADR。

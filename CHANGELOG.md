# Changelog

## [0.1.0] — 2026-10-31

### Added

- 独立 PySide6 桌面工作台：新建任务、任务列表、结果库、设置、帮助。
- 本地视频垂直切片：FFmpeg 音频提取/分片、faster-whisper 独立进程转写、时间戳、取消、错误和检查点重试。
- 平台适配器：YouTube、抖音、快手、西瓜视频、小红书、直链、通用公开页面；不绕过访问控制。
- 附件解析：TXT/MD/PDF/DOCX/JSON/CSV；位置保留、分块与超长保护。
- 确定性证据关联：关键词、问答、摘要、结构化笔记、脚本、附件对照；证据完整性校验。
- 三栏结果阅读器：搜索、高亮、编辑并保存修订、重点标记、复制引用、时间戳定位、导出。
- 导出：JSON、Markdown、TXT、SRT、VTT、DOCX；自动导出与手动重导出。
- SQLite 元数据 + 版本化迁移；任务/来源/片段/结论/导出/审计。
- 主题系统：亮色、暗色、跟随系统；Design Tokens、QSS、对比度测试。
- 结构化脱敏日志、7 天保留清理、中断恢复、路径/SSRF/大小/时长/磁盘配额。
- Python API、CLI、AI Skill 薄适配器；共享同一应用服务。
- PyInstaller spec、Windows/Unix 构建脚本、三平台 CI 骨架；Windows onedir 构建/启动冒烟通过。
- 真实 faster-whisper `tiny` + 21 秒中文 TTS 示例的本地端到端冒烟通过。
- 78 个单元/集成/UI 测试；Ruff、format、mypy 检查通过。

### Known limitations

- 当前环境只验证 Windows 11 + Python 3.12；macOS/Linux 安装包未在目标机验收。
- 真实社交平台网络下载未纳入 CI；平台策略变化可能导致适配器失效。
- 说话人分离、翻译、OCR/画面文字、云端转写/LLM 未启用；界面明确提示。
- 跨任务内容哈希缓存、PDF/Notion/飞书导出未实现。
- 安装器、代码签名与 FFmpeg 随包分发许可证审查尚未完成。

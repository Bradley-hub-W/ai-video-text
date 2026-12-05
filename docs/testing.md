# 测试与验证

## 1. 测试策略

| 层 | 目标 | 方式 |
|---|---|---|
| 单元 | 请求/URL/状态机、解析、分析、导出、配置、日志、主题对比度 | pytest；无网络、无模型 |
| 集成 | 本地视频完整流水线、检查点、取消、编辑、导出、API/Skill | 生成 5 秒 fixture 视频 + 确定性 FakeEngine |
| UI | 主导航、任务/结果/设置/帮助页、阅读器搜索/编辑/高亮/窄屏 | pytest-qt + `QT_QPA_PLATFORM=offscreen` |
| 平台 | URL 分类、适配器路由、错误映射 | mock/unit；真实平台测试允许失效 |
| 打包 | 安装、升级、资源路径、卸载 | 目标 OS 手动验收（当前只有 Windows 环境） |

核心测试不依赖真实社交平台，也不下载 whisper 模型；CI 可离线运行（FFmpeg fixture 除外，缺 FFmpeg 时该测试跳过）。

## 2. 运行

一键验证：

```powershell
.\scripts\verify.ps1
```

或分别执行：

```powershell
.\.venv\Scripts\Activate.ps1
ruff check src tests scripts
ruff format --check src tests scripts
mypy src/video_text_app
pytest -q
```

UI-only：

```powershell
$env:QT_QPA_PLATFORM = "offscreen"
$env:QT_QPA_FONTDIR = "C:\Windows\Fonts"
pytest tests/integration/test_ui_smoke.py -q -m gui
```

生成视觉截图：

```powershell
$env:QT_QPA_PLATFORM = "offscreen"
$env:QT_QPA_FONTDIR = "C:\Windows\Fonts"
python scripts/smoke_ui.py
```

输出到 `data/screenshots/`。脚本使用临时数据目录、生成 40 秒测试视频、创建已完成任务，并截取亮/暗主题的页面与对话框。

核心流水线无 UI：

```powershell
python scripts/smoke_core.py
```

该脚本使用确定性 FakeEngine，不下载模型，验证本地视频 → 音频 → 转写检查点 → 附件 → 关联 → 自动导出。

## 3. 覆盖范围

已覆盖：

- URL 协议/凭据/私网地址拒绝、平台识别。
- 请求至少一个来源、去重、附件扩展名、空格式、语言代码。
- 状态机合法/非法迁移、FAILED/CANCELLED 路径。
- TXT/MD/PDF/DOCX/JSON/CSV 解析、位置字段、GB18030、空文件、超长文件。
- 关键词/问答/对照/摘要/脚本、证据完整性、去广告。
- JSON/Markdown/TXT/SRT/VTT/DOCX 导出、外部目录授权。
- SQLite 建表/迁移、任务/阶段/来源/片段/导出、保留期、中断标记。
- 本地完整流水线（fixture + fake engine）、检查点复用、取消。
- Python API、AI Skill 薄适配。
- 主窗口页面、结果库、任务列表、阅读器搜索/编辑/重点/窄屏、主题。
- 日志脱敏、主题对比度、进程超时/取消、适配器错误映射、CLI 参数。
- 云端分析器的片段引用、证据校验、坏 JSON/网络失败回退；DPAPI 密钥存取与清除；LLM 配置项。
- 多条模型配置的增删切换、单选用、每配置独立 Key；旧单 Key 文件兼容；选填字段与格式回退。

未覆盖/需人工或目标机：

- 真实 YouTube/抖音/快手/西瓜/小红书网络下载（受平台策略、地域、网络影响）。
- 多模型/GPU 质量与性能矩阵；仅对 21 秒中文 TTS 示例做了 `tiny` CPU/int8 冒烟。
- 真实 PDF 扫描件 OCR、说话人分离、翻译、真实云端 API 调用（当前只用本地 mock 服务验证协议）。
- macOS/Linux 安装包；安装器/卸载/代码签名/升级。
- 大文件（>4 GB）和超长视频的实际吞吐。
- 多用户/服务器/浏览器形态（不在第一版范围）。

## 4. 关键 fixture

- `sample_video`：FFmpeg 生成 5 秒 320×240 视频 + 正弦音轨。
- `FakeEngine`：确定性 4 段中文转写，模拟时间戳和置信度。
- `SlowEngine`：用于取消测试，轮询取消信号。
- `pdf_factory`：无第三方 PDF 库生成可提取 ASCII 文本的最小 PDF。
- `make_task` / `make_result`：导出与数据库测试的固定对象。

## 5. 手动验收清单

1. 全新机器安装，启动 GUI；无 Python 控制台错误。
2. 新建任务：URL + 本地视频 + TXT/PDF/DOCX 附件 + 说明可同时提交。
3. 进度时间线：8 阶段状态、耗时、错误、取消/重试可见。
4. 结果阅读器：三栏、搜索、编辑、复制引用、时间戳定位、附件位置、导出。
5. 失败路径：无效 URL、无音轨、损坏 PDF、平台限制、取消；错误有原因/下一步。
6. 重启恢复：运行中任务被标记失败，重试复用检查点。
7. 保留期：7 天后清理任务目录/SQLite；本地原视频保留。
8. 键盘/对比度/主题/窄屏：见 `docs/design-system.md`。
9. 日志：不含 Cookie/Token/URL 查询；不包含完整内容。
10. 包：卸载后数据保留/删除行为符合文档，模型与 FFmpeg 路径可配置。

## 6. 当前结果

最近一次本地运行（Windows 11，Python 3.12，PySide6 6.12）：

```text
ruff check src tests scripts  -> All checks passed
ruff format --check          -> 100 files already formatted
mypy src/video_text_app      -> Success: no issues found in 77 source files
pytest -q                    -> 106 passed
```

打包冒烟（Windows onedir，PyInstaller 6.22.3，约 503 MB）：

```text
ai-video-text.exe --version                   -> AI Video Text 0.1.0
ai-video-text.exe --transcribe-worker --help  -> worker argparse help
offscreen GUI launch                         -> alive after 6s; SQLite migration logged
```

真实本地转写冒烟（21 秒中文 TTS 示例，`tiny`，CPU/int8）：

```text
VALIDATE/RESOLVE/DOWNLOAD/AUDIO/TRANSCRIBE/ATTACHMENTS/ANALYZE/GENERATE -> SUCCEEDED
Status: COMPLETED
Transcribe: 3.2s
Exports: Markdown + JSON
```

`tiny` 会把“登录”识别成“登陆”等同音字，属于模型精度问题；这正好验证了系统不会伪造证据，而是只引用实际转写内容。

FFmpeg 与模型未打入 Windows 产物；正式安装包需要按目标 OS 补齐资源与许可证。

测试数量会随文档/实现演进变化，以 CI 输出为准。

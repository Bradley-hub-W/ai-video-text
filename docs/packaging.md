# 打包与发布

## 1. 目标

构建一个无需用户安装 Python 的桌面安装包，在目标 OS 上验证：

- 首次启动、数据库迁移、日志目录。
- FFmpeg/ffprobe 可用（打包或系统安装）。
- 本地模型可下载或预置。
- 任务创建/取消/重试/导出。
- 升级保留旧数据；卸载与保留期行为。
- 依赖许可证与 FFmpeg 分发合规。

## 2. 当前构建方式

`packaging/video_text_app.spec` 使用 PyInstaller **onedir**：

```powershell
.\scripts\build_windows.ps1 -FfmpegDir "D:\ffmpeg\ffmpeg-master-latest-win64-gpl\bin"
```

输出：`dist\ai-video-text\ai-video-text.exe`。

macOS / Linux：

```bash
./scripts/build_unix.sh
```

onedir 比 onefile 更适合大模型/FFmpeg：启动快，资源容易替换。安装包外壳可用 Inno Setup（Windows）、pkg/dmg（macOS）或 AppImage/deb（Linux）再包装 `dist` 目录。

## 3. 资源

| 资源 | 位置 | 说明 |
|---|---|---|
| QSS | `video_text_app/ui/theme/style.qss` | 由 `collect_data_files` 收集 |
| SQL 迁移 | `video_text_app/infrastructure/database/migrations/*.sql` | 同上 |
| Skill manifest | `video_text_app/integrations/ai_skill/manifest.json` | 同上 |
| FFmpeg | `<exe_dir>/vendor/ffmpeg/bin/ffmpeg[.exe]` | `AppSettings._find_tool` 自动发现；也可 PATH/设置指定 |
| ffprobe | `<exe_dir>/vendor/ffmpeg/bin/ffprobe[.exe]` | 同上 |
| 模型 | `<data_root>/models/` 或配置的模型路径 | 首次自动下载，或离线预置 |

模型预置：在目标机把模型目录放入 `%LOCALAPPDATA%\ai-video-text\models`，并让 `whisper_model` 指向该模型目录（设置页模型可编辑）。或者先联网运行一次让 faster-whisper 下载。

## 4. 许可证与合规

- 应用代码 MIT。
- PySide6 为 LGPL；分发时保留许可证、允许替换/重链接的动态库条件。详见 `THIRD_PARTY_NOTICES.md`。
- FFmpeg 二进制可能是 LGPL 或 GPL 构建（本机安装为 GPL）。**随包分发 FFmpeg 时必须按对应许可证提供版权声明、许可证文本和必要的源码获取方式**。不要在不清楚许可证的情况下把任意 FFmpeg 二进制放入安装包。
- yt-dlp、pypdf、python-docx、pydantic、httpx、platformdirs、faster-whisper/CTranslate2 等的许可证需在发布时复核。
- 发布前执行依赖清单扫描（`pip-licenses` 或组织工具）并保留审查记录。

## 5. 目标 OS 验收

### Windows

- 全新 Windows Sandbox/VM 安装；无 Python、无 FFmpeg 时启动并看到可读错误/设置入口。
- 带 FFmpeg 重新启动；创建本地视频任务；转写、结果、导出。
- 安装升级版本；SQLite 迁移；任务数据保留。
- 卸载：程序文件删除；用户数据按保留策略保留（是否删除由安装器决定）。
- 检查 `%LOCALAPPDATA%\ai-video-text\logs\app.log` 无敏感信息。

### macOS

- 签名/公证策略；PySide6 架构（arm64/x86_64）；模型路径；沙盒外文件选择。
- FFmpeg 动态库依赖；`vendor` 路径。

### Linux

- 目标发行版 glibc/显卡驱动；Qt xcb/wayland；FFmpeg 包。
- AppImage 的 `LD_LIBRARY_PATH`/Qt 插件。

## 6. 当前状态

- **Windows onedir 构建已在本机执行并验证**（PyInstaller 6.22.3）：
  - `ai-video-text.exe --version` 输出 `AI Video Text 0.1.0`。
  - `--transcribe-worker --help` 正常分派到 worker。
  - offscreen 启动 GUI 后保持运行，创建 SQLite 数据库并应用迁移，日志无异常。
  - 产物约 503 MB（包含 PySide6、faster-whisper、yt-dlp 等依赖；不含 FFmpeg/模型）。
- **Python wheel 构建通过**：`uv build --wheel` 生成 `ai_video_text-0.1.0-py3-none-any.whl`，包含 QSS、SQL 迁移、Skill manifest 与 SKILL.md。
- FFmpeg 未默认打包进产物；如需真正“无需外部依赖”的安装包，使用 `-FfmpegDir` 复制合规二进制，或在安装器中声明依赖。
- 未做代码签名；正式发布前必须补齐签名、哈希与更新策略。
- macOS/Linux 安装包未在目标机验收。
- 安装器/卸载器/升级器尚未制作；当前只有 `dist` 目录形态。

## 7. 版本与依赖

- `pyproject.toml` 锁定 Python 与依赖范围；发布时冻结实际版本（可使用 `uv lock`/`pip freeze` 生成锁文件）。
- 数据库迁移编号递增；升级测试必须覆盖从上一发布版本迁移。
- 发布记录包含：应用版本、schema 版本、Python、PySide6、FFmpeg、模型、依赖清单、构建 OS。

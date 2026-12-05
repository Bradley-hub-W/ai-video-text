# AI Video Text UI 重新设计记录

## 用户需求

- 保留图形界面，去掉不必要的功能；界面简洁，不要太复杂。
- 保留 Skill / CLI 接口。
- 支持 YouTube、B站（哔哩哔哩）、抖音 / 快手 / 小红书与本地视频。
- 功能：转写 + AI 分析（摘要、问答等）。

## 已完成

### 1. 平台支持

- [x] `domain/states.py`：新增 `Platform.BILIBILI`。
- [x] `domain/constants.py`：新增「哔哩哔哩」平台标签。
- [x] `domain/validators.py`：识别 `bilibili.com`、`www.bilibili.com`、`m.bilibili.com`、`b23.tv`。
- [x] `infrastructure/adapters/ytdlp.py`：新增 `BilibiliAdapter`。
- [x] `infrastructure/adapters/registry.py`：注册适配器。

### 2. 单窗口界面

- [x] `ui/main_window.py`：顶部栏（品牌、主题切换、设置）+ 单列滚动内容区。
- [x] `ui/widgets/task_input.py`：链接/本地视频输入、平台 chip、说明、输出模式、语言、分析引擎。
- [x] `ui/widgets/task_result.py`：状态徽标、进度条、阶段文字、完成摘要，以及查看结果 / 导出 / 新建任务。
- [x] `main.py`：入口切换为 `MainWindow`。
- [x] 设置页以 `QDialog` 包裹复用，关闭时调用 `page.shutdown()`。
- [x] `Ctrl+N` 新建任务、`Ctrl+,` 打开设置、`Ctrl+Enter` 开始提取。

### 3. 清理

- [x] 删除旧五页 UI：`ui/main_window.py`（旧版）、`pages/tasks.py`、`library.py`、`help.py`、`task_detail.py`、`new_task.py`。
- [x] 组件命名去掉 `simple` 前缀，统一为 `MainWindow` / `TaskInputWidget` / `TaskResultWidget`。
- [x] 删除过期截图、`docs/auto-review-report.md` 与构建产物 `build/`、`dist/`、`dist-wheel/`。
- [x] 同步 README、CHANGELOG、docs 中的页面描述与文件清单。

## 验证

- [x] `ruff check` / `ruff format --check` 通过（97 个文件）。
- [x] `mypy src/video_text_app` 无问题（74 个源文件）。
- [x] `pytest -q` 全部通过（108 passed）。
- [x] `scripts/smoke_ui.py` offscreen 截图通过。
- [x] 本地视频任务流：输入 → 进度 100% → 摘要与操作按钮 → 新建任务清空。
- [ ] 真实平台链接手动验证：YouTube、B站、抖音、快手、小红书（需要网络与可访问内容）。

## 当前文件

```text
src/video_text_app/ui/
├── main_window.py          # 主窗口
├── event_bridge.py
├── pages/
│   ├── export_dialog.py
│   ├── result_reader.py
│   └── settings.py
├── widgets/
│   ├── common.py
│   ├── flow_layout.py
│   ├── task_input.py
│   └── task_result.py
└── theme/
```

## 回滚

旧 UI 文件已从工作区删除，但仍保留在 git 历史中：

```powershell
git checkout 62eaf28 -- src/video_text_app/ui
```

恢复后需同时把 `main.py`、测试与 `scripts/smoke_ui.py` 的导入改回旧类名。

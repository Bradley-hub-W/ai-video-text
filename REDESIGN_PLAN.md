# AI Video Text UI 重新设计计划

## 用户需求
- 保留图形界面，去掉不必要的功能
- 界面简洁美观，不要太复杂
- 保留 Skill / CLI 接口
- 支持平台：YouTube, B站（哔哩哔哩）, 抖音/快手/小红书, 本地视频
- 功能：转写 + AI 分析（摘要、问答等）

## 已完成的改动

### 1. 添加 Bilibili 支持 ✅
- [x] `src/video_text_app/domain/states.py` - 添加 `BILIBILI = "bilibili"` 枚举
- [x] `src/video_text_app/domain/constants.py` - 添加 `"bilibili": "哔哩哔哩"` 到 PLATFORM_LABELS
- [x] `src/video_text_app/domain/validators.py` - 添加 bilibili.com 域名到 `_PLATFORM_HOSTS`
- [x] `src/video_text_app/infrastructure/adapters/ytdlp.py` - 添加 `BilibiliAdapter` 类
- [x] `src/video_text_app/infrastructure/adapters/registry.py` - 注册 BilibiliAdapter 到适配器列表

### 2. 创建新的简化 UI 文件 ✅
- [x] `src/video_text_app/ui/main_window_simple.py` - 新的简化主窗口
- [x] `src/video_text_app/ui/widgets/simple_task_input.py` - 简化的输入组件

## 待完成的改动

### 3. 创建简化的结果显示组件 ✅
- [x] `src/video_text_app/ui/widgets/simple_task_result.py` - 创建新文件
  - 显示任务进度（进度条 + 阶段名称）
  - 显示任务状态（等待/处理中/完成/失败）
  - 任务完成后显示摘要和关键信息
  - 提供按钮：
    - "查看完整结果"（打开 ResultReaderDialog）
    - "导出"（打开 ExportDialog）
    - "新建任务"（返回输入界面）
  - 监听 ProgressEvent 更新进度

### 4. 修改 settings.py 适配对话框模式 ✅
- [x] 不改动 `settings.py` 内部逻辑；在 `main_window_simple.py` 中用 `QDialog` 包裹 `SettingsPage`，关闭时调用 `page.shutdown()`
  - 避免修改现有页面，复用其保存/测试连接/主题信号

### 5. 更新主入口文件 ✅
- [x] `src/video_text_app/main.py`
  - 将 `from video_text_app.ui.main_window import MainWindow` 
  - 改为 `from video_text_app.ui.main_window_simple import SimpleMainWindow`
  - 将 `window = MainWindow(context, theme)` 
  - 改为 `window = SimpleMainWindow(context, theme)`

### 6. 更新过滤器列表（可选，低优先级）
如果需要在未来保留任务列表功能：
- [ ] `src/video_text_app/ui/pages/tasks.py` - 添加 Bilibili 到 `PLATFORM_FILTERS`
- [ ] `src/video_text_app/ui/pages/library.py` - 添加 Bilibili 到 `PLATFORM_FILTERS`

### 7. 测试和验证
- [x] 启动应用，检查新 UI 是否正常显示（offscreen smoke + 截图）
- [x] 测试创建任务流程（本地视频，FakeEngine 全流程）
- [x] 测试平台链接识别（YouTube / Bilibili / 抖音 chips）
- [ ] 测试 Bilibili 真实链接下载（需要网络，本机手动验证）
- [ ] 测试 YouTube、抖音、快手、小红书真实链接下载（需要网络，本机手动验证）
- [x] 测试本地视频文件
- [x] 测试任务进度显示（创建 → 完成 → 100%，摘要与操作按钮出现）
- [x] 测试结果查看（ResultReaderDialog 在 smoke 中打开并截图）
- [ ] 测试导出对话框（复用原组件，未在 smoke 中打开）
- [ ] 测试设置对话框（QDialog 包裹，需手动点开确认保存）
- [x] 测试主题切换（浅色/深色截图）
- [x] 验证 Skill/CLI 接口仍然正常工作（pytest 108 通过）
- [x] GUI 集成测试已切换到新窗口：`tests/integration/test_ui_smoke.py::test_simple_window_task_flow`

### 8. 清理旧文件（可选，完成测试后）
如果确认新 UI 工作正常，可以备份或删除旧的 UI 文件：
- [ ] 备份 `src/video_text_app/ui/main_window.py` 为 `main_window_old.py`
- [ ] 将 `main_window_simple.py` 重命名为 `main_window.py`
- [ ] 可选：删除不再使用的页面文件
  - `src/video_text_app/ui/pages/tasks.py`
  - `src/video_text_app/ui/pages/library.py`
  - `src/video_text_app/ui/pages/help.py`
  - `src/video_text_app/ui/pages/task_detail.py`

## 新 UI 设计说明

### 布局结构
```
┌─────────────────────────────────────────────────┐
│  🎬 AI Video Text              🌙  设置         │  <- 顶部栏
├─────────────────────────────────────────────────┤
│  ┌─────────────────────────────────────────────┐│
│  │ 转写：small·本地  |  分析：本地规则        ││  <- 模型横幅
│  │                              [模型设置]      ││
│  └─────────────────────────────────────────────┘│
│                                                  │
│  ┌─────────────────────────────────────────────┐│
│  │ 视频文字提取                                 ││  <- 输入卡片
│  │                                             ││
│  │ 视频链接或本地文件路径                       ││
│  │ [文本框：粘贴链接]                          ││
│  │ [YouTube] [B站] [抖音]  <- 识别的平台标签   ││
│  │ [+ 选择本地视频文件]                        ││
│  │                                             ││
│  │ 分析说明（可选）                            ││
│  │ [文本框：分析说明]                          ││
│  │                                             ││
│  │ [输出模式▼] [识别语言▼] [分析引擎▼]        ││
│  │                                             ││
│  │                        [开始提取]           ││
│  └─────────────────────────────────────────────┘│
│                                                  │
│  ┌─────────────────────────────────────────────┐│
│  │ 任务进度                                     ││  <- 结果卡片
│  │ 进度：转写中...  ████████░░  65%            ││  （任务创建后显示）
│  │                                             ││
│  │ [查看完整结果] [导出] [新建任务]            ││
│  └─────────────────────────────────────────────┘│
└─────────────────────────────────────────────────┘
```

### 保留的功能
1. **核心功能**
   - 视频链接输入（多行）
   - 本地文件选择
   - 分析说明
   - 输出模式/语言/分析引擎选择
   - 任务创建和进度显示
   - 结果查看（使用现有的 ResultReaderDialog）
   - 结果导出（使用现有的 ExportDialog）
   - 设置（作为对话框打开）

2. **后端功能（完全保留）**
   - TaskService API
   - Skill 集成（无需修改）
   - CLI 命令（无需修改）
   - 所有业务逻辑和管道

### 移除的功能
1. 侧边栏多页导航
2. 任务历史列表页面（tasks.py）
3. 结果库页面（library.py）
4. 帮助页面（help.py）
5. 任务详情对话框（task_detail.py）- 被简化的内联进度替代
6. 复杂的附件上传功能（暂时移除，可后续添加）
7. 高级选项展开面板（简化为固定显示的核心选项）

### 技术实现要点

#### SimpleMainWindow
- 单一窗口，无导航栏
- 顶部：品牌标识 + 主题切换 + 设置按钮
- 中部：可滚动内容区
  - SimpleTaskInputWidget（输入组件）
  - SimpleTaskResultWidget（结果组件，初始隐藏）
- 事件桥接：监听 ProgressEvent 更新进度
- 任务创建后显示结果组件

#### SimpleTaskInputWidget
- 紧凑的输入表单
- URL 输入框（多行）
- 平台自动识别（显示标签）
- 本地文件选择按钮
- 分析说明（可选）
- 核心选项：输出模式、语言、分析引擎
- 模型横幅显示当前转写和分析配置
- 实时校验和状态更新

#### SimpleTaskResultWidget（待创建）
- 任务状态显示
- 进度条 + 阶段名称
- 任务完成后显示摘要
- 操作按钮：
  - 查看完整结果（打开 ResultReaderDialog）
  - 导出（打开 ExportDialog）
  - 新建任务（清空并返回输入）
- 错误处理和显示

## 文件清单

### 新创建的文件
1. `src/video_text_app/ui/main_window_simple.py` - 新主窗口
2. `src/video_text_app/ui/widgets/simple_task_input.py` - 输入组件
3. `src/video_text_app/ui/widgets/simple_task_result.py` - 结果组件（待创建）

### 修改的文件
1. `src/video_text_app/domain/states.py` - 添加 BILIBILI 平台
2. `src/video_text_app/domain/constants.py` - 添加 Bilibili 标签
3. `src/video_text_app/domain/validators.py` - 添加 Bilibili 域名
4. `src/video_text_app/infrastructure/adapters/ytdlp.py` - 添加 BilibiliAdapter
5. `src/video_text_app/infrastructure/adapters/registry.py` - 注册 Bilibili 适配器
6. `src/video_text_app/main.py` - 切换到新主窗口（待修改）

### 保持不变的文件（后端）
- `src/video_text_app/api.py` - Python API
- `src/video_text_app/application/*` - 应用服务层
- `src/video_text_app/domain/*` - 领域模型（除了上面列出的）
- `src/video_text_app/infrastructure/*` - 基础设施层（除了适配器）
- `src/video_text_app/export/*` - 导出服务
- `src/video_text_app/workers/*` - 转写工作进程
- `src/video_text_app/integrations/cli/*` - CLI 接口
- `src/video_text_app/integrations/ai_skill/*` - Skill 接口

### 保留但可能需微调的文件
- `src/video_text_app/ui/pages/settings.py` - 设置页（改为对话框）
- `src/video_text_app/ui/pages/result_reader.py` - 结果阅读器（保留）
- `src/video_text_app/ui/pages/export_dialog.py` - 导出对话框（保留）
- `src/video_text_app/ui/theme/*` - 主题系统（保留）
- `src/video_text_app/ui/widgets/common.py` - 通用组件（保留）

## 下一步行动

**已完成：**
1. ✅ 创建 `simple_task_result.py` 文件
2. ✅ 修改 `main.py` 切换到新窗口
3. ✅ 测试基本流程（ruff / mypy / pytest / offscreen smoke 全部通过）

**后续可以做的：**
1. 根据用户反馈微调 UI 样式
2. 添加更多便捷功能（如最近使用的链接历史）
3. 优化错误提示和用户引导
4. 添加快捷键提示
5. 完善无障碍支持

## 注意事项

1. **后端完全不动**：所有业务逻辑、TaskService、Pipeline、适配器（除了新增 Bilibili）都保持不变
2. **Skill/CLI 无需修改**：它们直接使用 TaskService，与 UI 无关
3. **现有对话框复用**：ResultReaderDialog 和 ExportDialog 保持原样，只是调用方式改变
4. **渐进式迁移**：先让新 UI 工作，再逐步清理旧代码
5. **保持兼容性**：如果需要，可以通过环境变量或配置切换新旧 UI

## 测试检查清单

### 功能测试
- [ ] 应用启动正常
- [ ] URL 输入和平台识别
- [ ] 本地文件选择
- [ ] 任务创建
- [ ] 进度显示实时更新
- [ ] 任务完成后显示结果
- [ ] 打开完整结果阅读器
- [ ] 导出功能
- [ ] 设置对话框打开和保存
- [ ] 主题切换
- [ ] 键盘快捷键

### 平台测试
- [ ] YouTube 链接
- [ ] Bilibili 链接（新增）
- [ ] 抖音链接
- [ ] 快手链接
- [ ] 小红书链接
- [ ] 本地 MP4 文件
- [ ] 本地 MOV 文件

### 边界测试
- [ ] 空输入提示
- [ ] 无效 URL 提示
- [ ] 超长视频警告
- [ ] 任务失败错误显示
- [ ] 网络错误处理
- [ ] 取消任务
- [ ] 多个任务并发

### 集成测试
- [ ] CLI 命令 `video-text extract` 正常工作
- [ ] Python API `VideoTextClient` 正常工作
- [ ] AI Skill 调用正常工作

## 回滚方案

如果新 UI 出现问题，可以快速回滚：
1. 在 `main.py` 中将导入改回 `from video_text_app.ui.main_window import MainWindow`
2. 将初始化改回 `window = MainWindow(context, theme)`
3. 重启应用

Bilibili 支持已经添加到后端，无需回滚。

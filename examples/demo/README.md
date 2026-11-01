# Demo media

`demo.mp4` 是 21 秒的中文 TTS 合成视频，内容包含登录、支付、退款三个主题；`brief.txt` 是对应的关键词/规则附件。它用于验证 GUI 输入、附件关联、结果阅读器和导出，不用于评测转写准确率。

## 在 GUI 中验证

1. 启动应用：

```powershell
.\.venv\Scripts\video-text-gui.exe
```

2. 新建任务，拖入或选择：

```text
examples/demo/demo.mp4
examples/demo/brief.txt
```

3. 输入任务说明：

```text
只提取与登录、支付和退款有关的内容，按主题整理并引用时间戳。
```

4. 选择“自定义说明”，点击开始提取。完成后打开结果阅读器，检查：
   - 时间轴转写与时间戳；
   - 右侧“相关结论/证据”；
   - 点击时间戳定位；
   - 复制引用、标记重点；
   - 导出 Markdown/JSON/SRT。

## 首次转写模型下载较慢

如果模型下载卡住，可在启动应用前设置 Hugging Face 镜像：

```powershell
$env:HF_ENDPOINT = "https://hf-mirror.com"
video-text-gui
```

也可以预先下载模型并在设置页把“模型”改成模型目录的绝对路径。模型下载完成后可离线使用。

## 不依赖模型的自动验证

```powershell
.\scripts\verify.ps1
```

或只跑确定性本地流水线：

```powershell
python scripts/smoke_core.py
```

Demo 使用 `tiny` 模型时，“登录”可能被识别成“登陆”等同音字，这是模型精度问题；结果阅读器仍会保留原始转写与证据。

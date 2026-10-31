"""Help, error reference, keyboard shortcuts and compliance information."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QPushButton,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from video_text_app import APP_DISPLAY_NAME, __version__
from video_text_app.config import AppSettings
from video_text_app.domain.errors import ERROR_CATALOG
from video_text_app.paths import RuntimePaths
from video_text_app.ui.widgets.common import PageHeader, make_label

_HELP_HTML = """
<h2>三步完成一次提取</h2>
<ol>
  <li><b>选择来源</b>：粘贴一个或多个公开视频链接，或拖放本地视频。链接与本地视频可以同时提交。</li>
  <li><b>补充资料</b>：添加 TXT、Markdown、PDF、DOCX、JSON、CSV，或直接输入需要保留、排除、分类的规则。</li>
  <li><b>开始提取</b>：任务在后台处理。完成后打开结果，搜索转写、编辑文字、复制带时间戳的引用并导出。</li>
</ol>

<h2>支持的输入与输出</h2>
<table cellspacing="0" cellpadding="6">
<tr><td><b>平台</b></td><td>YouTube、抖音、快手、西瓜视频、小红书、通用直链和其他公开页面；无法解析时可改用本地文件。</td></tr>
<tr><td><b>本地视频</b></td><td>MP4、MOV、M4V、WEBM、MKV、AVI。</td></tr>
<tr><td><b>附件</b></td><td>TXT、MD、PDF、DOCX、JSON、CSV；保留页码、段落、行号或 JSON 路径。</td></tr>
<tr><td><b>结果</b></td><td>JSON、Markdown、TXT、SRT、WebVTT、DOCX。</td></tr>
<tr><td><b>输出模式</b></td><td>完整转写、摘要、关键词、问答、结构化笔记、脚本整理、附件对照、自定义说明。</td></tr>
</table>

<h2>证据与隐私</h2>
<ul>
  <li>每条关联结论都保留视频时间戳或附件位置；证据引文来自原始转写，不由系统改写。</li>
  <li>摘要和关联结论是派生数据，不会覆盖原始转写；用户编辑会记录原文并标记为已修订。</li>
  <li>平台链接下载和可选云端功能需要联网；本地视频转写在模型就绪后可离线运行。</li>
  <li>日志不写入完整视频、完整附件或密钥；URL 查询参数、Cookie、Token 会脱敏。</li>
  <li>默认保留任务数据 7 天；可在设置中调整或立即清理。本地视频原文件不会被删除。</li>
</ul>

<h2>遇到访问限制</h2>
<p>系统不绕过登录、验证码、付费墙、地域限制或 DRM。遇到这些限制时会返回
<code>PLATFORM_RESTRICTED</code> 并说明原因。请改用你有权处理的本地视频文件，或通过平台提供的合法方式获取内容。</p>

<h2>常用快捷键</h2>
<table cellspacing="0" cellpadding="6">
<tr><td><b>Ctrl + 1</b></td><td>新建任务</td></tr>
<tr><td><b>Ctrl + 2</b></td><td>任务列表</td></tr>
<tr><td><b>Ctrl + 3</b></td><td>结果库</td></tr>
<tr><td><b>Ctrl + 4</b></td><td>设置</td></tr>
<tr><td><b>Ctrl + Enter</b></td><td>在新建任务页开始提取</td></tr>
<tr><td><b>Ctrl + F</b></td><td>在结果阅读器搜索转写</td></tr>
<tr><td><b>Ctrl + E</b></td><td>在结果阅读器导出</td></tr>
</table>

<h2>故障排查</h2>
<ul>
  <li><b>找不到 FFmpeg</b>：安装 FFmpeg 并在设置中指定 ffmpeg.exe 与 ffprobe.exe 的路径。</li>
  <li><b>首次转写很慢</b>：本地模型需要下载并加载。检查网络、磁盘空间和模型大小设置。</li>
  <li><b>没有识别到语音</b>：检查音轨是否存在、音量是否过低，或尝试更小的分片长度。</li>
  <li><b>平台解析失败</b>：链接可能失效、需要登录或被平台限流；可稍后重试或改用本地文件。</li>
  <li><b>任务被中断</b>：重新启动应用后，在任务详情中点击“重试任务”，已下载的媒体和转写检查点会被复用。</li>
</ul>

<h2>关于</h2>
<p>{name} v{version} · 本地优先的模块化单体桌面应用<br>
Python + PySide6 + SQLite + FFmpeg + faster-whisper，平台下载通过可替换适配器接入。</p>
"""


class HelpPage(QWidget):
    def __init__(
        self, settings: AppSettings, paths: RuntimePaths, parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        self.settings = settings
        self.paths = paths
        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(28, 22, 28, 18)
        root.setSpacing(14)
        root.addWidget(
            PageHeader(
                "帮助与合规",
                "使用说明、能力边界、错误码索引和诊断入口。",
                eyebrow="支持",
            )
        )
        bar = QFrame()
        bar.setObjectName("Panel")
        bar_layout = QHBoxLayout(bar)
        bar_layout.setContentsMargins(10, 8, 10, 8)
        bar_layout.setSpacing(8)
        open_data = QPushButton("打开数据目录")
        open_data.clicked.connect(lambda: self._open(self.paths.root))
        open_logs = QPushButton("打开日志目录")
        open_logs.clicked.connect(lambda: self._open(self.paths.logs))
        open_config = QPushButton("打开配置目录")
        open_config.clicked.connect(lambda: self._open(self.paths.config_dir))
        for button in (open_data, open_logs, open_config):
            bar_layout.addWidget(button)
        bar_layout.addStretch(1)
        bar_layout.addWidget(
            make_label(f"数据保留：{self.settings.retention_days} 天", role="caption")
        )
        root.addWidget(bar)

        browser = QTextBrowser()
        browser.setObjectName("HelpBrowser")
        browser.setOpenExternalLinks(True)
        browser.setFrameShape(QFrame.Shape.NoFrame)
        browser.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        browser.setHtml(
            _HELP_HTML.format(name=APP_DISPLAY_NAME, version=__version__) + self._error_table()
        )
        browser.setAccessibleName("帮助内容")
        root.addWidget(browser, 1)

    def _error_table(self) -> str:
        rows = []
        for code, info in ERROR_CATALOG.items():
            retry = "可重试" if info.retryable else "不可重试"
            rows.append(
                f"<tr><td><code>{code.value}</code></td><td>{info.title}</td>"
                f"<td>{retry}</td><td>{info.next_action}</td></tr>"
            )
        return (
            "<h2>错误码</h2>"
            "<table cellspacing='0' cellpadding='6' width='100%'>"
            "<tr><th align='left'>代码</th><th align='left'>含义</th>"
            "<th align='left'>重试</th><th align='left'>下一步</th></tr>"
            + "".join(rows)
            + "</table>"
        )

    def _open(self, path: Path) -> None:
        path.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

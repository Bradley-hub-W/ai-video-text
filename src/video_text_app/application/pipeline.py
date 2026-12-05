"""Application pipeline orchestrating download, media, transcription and analysis."""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path

from video_text_app.application.analysis import LocalGroundedAnalyzer
from video_text_app.application.events import EventBus
from video_text_app.application.llm_analysis import LLMAnalyzer
from video_text_app.config import AppSettings, llm_runtime, resolve_llm_api_key
from video_text_app.domain.constants import SCHEMA_VERSION
from video_text_app.domain.errors import AppError, ErrorCode, TaskCancelled, as_app_error
from video_text_app.domain.models import (
    AudioBundle,
    ItemStatus,
    ParsedDocument,
    ProgressEvent,
    SourceInfo,
    SourceItem,
    TaskError,
    TaskRecord,
    TaskResult,
    TaskStage,
    Transcript,
)
from video_text_app.domain.ports import TranscriptionEngine
from video_text_app.domain.states import (
    STAGE_LABELS,
    STAGE_ORDER,
    STAGE_TO_STATUS,
    OutputMode,
    Platform,
    StageName,
    StageStatus,
    TaskStatus,
    require_transition,
)
from video_text_app.export.service import ExportService
from video_text_app.infrastructure.adapters.registry import AdapterRegistry
from video_text_app.infrastructure.database.repository import TaskRepository
from video_text_app.infrastructure.ffmpeg.media import MediaInfo, MediaService
from video_text_app.infrastructure.llm.client import ChatClient
from video_text_app.infrastructure.parsers.base import (
    build_chunks,
    line_index,
    location_for_offsets,
    normalize_text,
)
from video_text_app.infrastructure.parsers.registry import AttachmentParserRegistry
from video_text_app.infrastructure.storage.files import TaskStorage
from video_text_app.logging_config import get_logger
from video_text_app.paths import RuntimePaths
from video_text_app.utils import new_id, sha256_file, utc_now

logger = get_logger(__name__)


def _is_local_endpoint(base_url: str) -> bool:
    host = base_url.split("//", 1)[-1].split("/", 1)[0].lower()
    return host.startswith(("localhost", "127.0.0.1", "[::1]"))


STAGE_WEIGHTS: dict[StageName, int] = {
    StageName.VALIDATE: 4,
    StageName.RESOLVE: 8,
    StageName.DOWNLOAD: 20,
    StageName.AUDIO: 10,
    StageName.TRANSCRIBE: 30,
    StageName.ATTACHMENTS: 6,
    StageName.ANALYZE: 12,
    StageName.GENERATE: 10,
}


def _stage_ranges() -> dict[StageName, tuple[float, float]]:
    ranges: dict[StageName, tuple[float, float]] = {}
    cursor = 0.0
    for stage in STAGE_ORDER:
        weight = STAGE_WEIGHTS[stage]
        ranges[stage] = (cursor, cursor + weight)
        cursor += weight
    return ranges


STAGE_RANGES = _stage_ranges()


@dataclass
class PreparedSource:
    source: SourceInfo
    media_path: Path
    media_info: MediaInfo
    transcript: Transcript | None = None
    audio: AudioBundle | None = None
    findings: list = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


class ExtractionPipeline:
    def __init__(
        self,
        *,
        settings: AppSettings,
        paths: RuntimePaths,
        repository: TaskRepository,
        storage: TaskStorage,
        engine: TranscriptionEngine,
        event_bus: EventBus | None = None,
        cancel_event: threading.Event | None = None,
    ) -> None:
        self.settings = settings
        self.paths = paths
        self.repository = repository
        self.storage = storage
        self.engine = engine
        self.events = event_bus or EventBus()
        self.cancel_event = cancel_event or threading.Event()
        self.media = MediaService(settings)
        self.adapters = AdapterRegistry(settings)
        self.parsers = AttachmentParserRegistry(settings)
        self.analyzer: LocalGroundedAnalyzer | LLMAnalyzer = LocalGroundedAnalyzer()
        self.exporter = ExportService(repository, storage)

        self.task: TaskRecord | None = None
        self._stage: StageName | None = None
        self._prepared: dict[int, PreparedSource] = {}
        self._base_sources: dict[int, SourceInfo] = {}
        self._resolved_metadata: dict[int, object] = {}
        self._item_errors: dict[int, TaskError] = {}
        self._item_warnings: dict[int, list[str]] = {}
        self._documents: list[ParsedDocument] = []
        self._task_warnings: list[str] = []
        self._progress_lock = threading.RLock()
        self._last_event_at = 0.0
        self._effective_max_duration = settings.max_video_duration_seconds

    # ------------------------------------------------------------------ entry
    def run(self, task_id: str) -> TaskRecord:
        self.task = self.repository.get_task(task_id)
        if self.task.status in {TaskStatus.COMPLETED, TaskStatus.FAILED, TaskStatus.CANCELLED}:
            return self.task
        self.task.started_at = self.task.started_at or utc_now()
        self.task.current_stage = None
        self._effective_max_duration = min(
            self.settings.max_video_duration_seconds,
            self.task.request.options.max_duration_seconds,
        )
        self._configure_analyzer()
        self._prepare_base_sources()
        actions = [
            (StageName.VALIDATE, self._do_validate),
            (StageName.RESOLVE, self._do_resolve),
            (StageName.DOWNLOAD, self._do_download),
            (StageName.AUDIO, self._do_audio),
            (StageName.TRANSCRIBE, self._do_transcribe),
            (StageName.ATTACHMENTS, self._do_attachments),
            (StageName.ANALYZE, self._do_analyze),
            (StageName.GENERATE, self._do_generate),
        ]
        try:
            for stage, action in actions:
                self._begin_stage(stage)
                message = action()
                self._complete_stage(message)
            self._finalize_completed()
        except TaskCancelled:
            self._finish_cancelled()
        except AppError as exc:
            self._finish_failed(exc)
        except Exception as exc:
            logger.exception(
                "Unexpected pipeline failure",
                extra={"task_id": self.task.task_id, "event": "pipeline_error"},
            )
            self._finish_failed(
                AppError(
                    ErrorCode.INTERNAL_ERROR,
                    "任务处理过程中发生未预期错误。",
                    details={"exception": type(exc).__name__},
                )
            )
        return self.task

    # ------------------------------------------------------------- preparation
    def _configure_analyzer(self) -> None:
        """Pick local rules or the configured OpenAI-compatible model."""

        assert self.task is not None
        requested = self.task.request.options.analysis_engine
        engine = self.settings.analysis_engine if requested == "auto" else requested
        if engine != "llm":
            self.analyzer = LocalGroundedAnalyzer()
            return
        runtime = llm_runtime(self.settings)
        base_url = runtime.base_url.strip()
        model = runtime.model.strip()
        if not base_url or not model:
            self._task_warnings.append("云端分析模型缺少接口地址或模型名，本次改用本地规则分析。")
            self.analyzer = LocalGroundedAnalyzer()
            return
        api_key = resolve_llm_api_key(self.paths.config_dir, profile_id=runtime.profile_id)
        client = ChatClient(
            base_url=base_url,
            model=model,
            api_key=api_key,
            timeout_seconds=float(runtime.timeout_seconds),
            temperature=runtime.temperature,
        )
        self.analyzer = LLMAnalyzer(
            client,
            model_label=model,
            max_input_chars=self.settings.llm_max_input_chars,
        )
        self._task_warnings.append(
            f"关联分析使用云端模型 {runtime.label}（{model}）；语音转写仍在本机完成，"
            "上传给模型的只有转写文本与附件片段。"
        )
        if not api_key and not _is_local_endpoint(base_url):
            self._task_warnings.append(
                "未检测到 API Key，模型服务可能拒绝请求；失败时会自动回退本地规则分析。"
            )

    def _prepare_base_sources(self) -> None:
        assert self.task is not None
        index = 0
        for url in self.task.request.video_urls:
            index += 1
            self._base_sources[index] = SourceInfo(
                index=index,
                kind="url",
                original_url=url,
                platform=self.adapters.platform_for(url),
                title=url,
            )
        for local_path in self.task.request.local_video_paths:
            index += 1
            path = Path(local_path)
            self._base_sources[index] = SourceInfo(
                index=index,
                kind="local",
                local_path=local_path,
                platform=Platform.LOCAL_FILE,
                title=path.stem,
            )
        if self.task.request.options.speaker_diarization:
            self._task_warnings.append(
                "当前本地转写引擎不提供说话人分离，已跳过该选项；转写文本仍完整保留。"
            )
        if self.task.request.options.translate_to:
            self._task_warnings.append("本版本未启用翻译引擎，已保留原语言转写，未生成译文。")

    # ------------------------------------------------------------------ stages
    def _begin_stage(self, stage: StageName) -> None:
        self._check_cancel()
        assert self.task is not None
        target = STAGE_TO_STATUS[stage]
        if self.task.status != target:
            require_transition(self.task.status, target)
            self.task.status = target
        self._stage = stage
        self.task.current_stage = stage
        self.task.updated_at = utc_now()
        base, _end = STAGE_RANGES[stage]
        self.task.progress = max(self.task.progress, base)
        stage_record = self._stage_record(stage)
        stage_record.status = StageStatus.RUNNING
        stage_record.progress = 0
        stage_record.started_at = utc_now()
        stage_record.finished_at = None
        stage_record.duration_ms = None
        stage_record.message = ""
        stage_record.error = None
        self._save()
        self._emit(StageStatus.RUNNING, 0, f"开始：{STAGE_LABELS[stage]}")

    def _complete_stage(self, message: str = "") -> None:
        if self._stage is None or self.task is None:
            return
        stage_record = self._stage_record(self._stage)
        stage_record.status = StageStatus.SUCCEEDED
        stage_record.progress = 100
        stage_record.message = message
        stage_record.finished_at = utc_now()
        if stage_record.started_at:
            stage_record.duration_ms = int(
                (stage_record.finished_at - stage_record.started_at).total_seconds() * 1000
            )
        _base, end = STAGE_RANGES[self._stage]
        self.task.progress = max(self.task.progress, end)
        if self.task.status is not TaskStatus.COMPLETED:
            self.task.status = STAGE_TO_STATUS[self._stage]
        self.task.updated_at = utc_now()
        self._save()
        self._emit(StageStatus.SUCCEEDED, 100, message or f"完成：{STAGE_LABELS[self._stage]}")
        self._stage = None

    def _stage_progress(self, value: float, message: str = "") -> None:
        if self._stage is None or self.task is None:
            return
        stage = self._stage
        base, end = STAGE_RANGES[stage]
        percent = max(0.0, min(100.0, value))
        self.task.progress = base + (end - base) * percent / 100
        stage_record = self._stage_record(stage)
        stage_record.progress = percent
        if message:
            stage_record.message = message
        self._emit(StageStatus.RUNNING, percent, message, force=False)

    def _download_progress(
        self,
        value: float,
        message: str,
        *,
        item_index: int,
        completed: int,
        total: int,
    ) -> None:
        base_progress = (completed / total) * 100
        item_fraction = max(0.0, min(1.0, value / 100)) * (100 / total)
        self._stage_progress(
            min(99.0, base_progress + item_fraction),
            f"视频 {item_index}：{message}",
        )

    def _audio_progress(
        self,
        value: float,
        message: str,
        *,
        position: int,
        total: int,
    ) -> None:
        self._stage_progress(
            ((position - 1) / total) * 100 + (100 / total) * value / 100,
            message,
        )

    def _transcribe_progress(
        self,
        value: float,
        message: str,
        *,
        item_index: int,
        done: int,
        total: int,
    ) -> None:
        self._stage_progress(
            min(99.0, ((done + value / 100) / total) * 100),
            f"视频 {item_index}：{message}",
        )

    def _emit(
        self,
        stage_status: StageStatus,
        stage_progress: float,
        message: str,
        *,
        force: bool = True,
        error: TaskError | None = None,
    ) -> None:
        if self.task is None:
            return
        now = time.monotonic()
        if not force and now - self._last_event_at < 0.15:
            return
        self._last_event_at = now
        self.events.publish(
            ProgressEvent(
                task_id=self.task.task_id,
                task_status=self.task.status,
                stage=self._stage,
                stage_status=stage_status,
                progress=round(min(100.0, max(0.0, self.task.progress)), 2),
                stage_progress=round(min(100.0, max(0.0, stage_progress)), 2),
                message=message,
                error=error,
            )
        )

    # --------------------------------------------------------------- actions
    def _do_validate(self) -> str:
        assert self.task is not None
        request = self.task.request
        if request.total_sources > self.settings.max_videos_per_task:
            raise AppError(
                ErrorCode.INVALID_REQUEST,
                f"单个任务最多处理 {self.settings.max_videos_per_task} 个视频。",
            )
        if not self.settings.ffmpeg_available:
            raise AppError(
                ErrorCode.AUDIO_EXTRACTION_FAILED,
                "未找到 FFmpeg。请安装 FFmpeg，或在设置中指定可执行文件路径。",
                retryable=False,
            )
        if not self.settings.ffprobe_available:
            raise AppError(
                ErrorCode.AUDIO_EXTRACTION_FAILED,
                "未找到 ffprobe。请安装完整的 FFmpeg，或在设置中指定可执行文件路径。",
                retryable=False,
            )
        for raw_path in request.local_video_paths:
            self.storage.validate_local_video(raw_path)
        for raw_path in request.attachment_paths:
            self.storage.validate_attachment(raw_path)
        self._stage_progress(30, "输入参数校验通过")
        return "输入校验通过"

    def _do_resolve(self) -> str:
        assert self.task is not None
        request = self.task.request
        existing = self.repository.load_sources(self.task.task_id)
        total = max(1, len(self._base_sources))
        complete = 0
        for index, base in self._base_sources.items():
            self._check_cancel()
            if index in self._item_errors:
                continue
            existing_source = existing.get(index)
            if existing_source is not None:
                reused = self._try_reuse_source(index, existing_source)
                if reused is not None:
                    self._prepared[index] = reused
                    complete += 1
                    self._stage_progress(complete / total * 100, f"复用已下载视频 {index}")
                    continue
            if base.kind == "local":
                try:
                    path = self.storage.validate_local_video(base.local_path or "")
                    media_info = self.media.probe(path)
                    self._check_media(media_info, path)
                    base.title = base.title or path.stem
                    base.duration_seconds = media_info.duration_seconds
                    base.size_bytes = media_info.size_bytes
                    base.media_hash = sha256_file(path)
                    self._prepared[index] = PreparedSource(
                        source=base, media_path=path, media_info=media_info
                    )
                    self.repository.upsert_source(self.task.task_id, base)
                except AppError as exc:
                    self._record_item_error(index, exc)
                complete += 1
                self._stage_progress(complete / total * 100, f"读取本地视频 {index}")
                continue
            url = base.original_url or ""
            adapter = self.adapters.for_url(url)
            try:
                metadata = adapter.resolve(url, cancel=self.cancel_event)
                self._resolved_metadata[index] = metadata
                base.title = metadata.title or base.title
                base.author = metadata.author
                base.duration_seconds = metadata.duration_seconds
                base.thumbnail_url = metadata.thumbnail_url
                base.resolved_url = metadata.resolved_url
                base.platform = metadata.platform
                self.repository.upsert_source(self.task.task_id, base)
            except AppError as exc:
                self._record_item_error(index, exc)
            complete += 1
            self._stage_progress(complete / total * 100, f"解析平台链接 {index}")
        _ = request
        if not self._prepared and not self._resolved_metadata:
            self._raise_all_failed("平台解析")
        failed = len(self._item_errors)
        return f"解析完成：{len(self._resolved_metadata)} 个链接，{len(self._prepared)} 个本地视频，{failed} 个失败"

    def _try_reuse_source(self, index: int, existing: SourceInfo) -> PreparedSource | None:
        assert self.task is not None
        path: Path | None = None
        if existing.kind == "local" and existing.local_path:
            path = Path(existing.local_path)
        elif existing.media_path:
            path = Path(existing.media_path)
        if path is None or not path.is_file():
            return None
        try:
            media_info = self.media.probe(path)
            self._check_media(media_info, path)
            source = existing.model_copy(
                update={
                    "index": index,
                    "duration_seconds": existing.duration_seconds or media_info.duration_seconds,
                    "size_bytes": existing.size_bytes or media_info.size_bytes,
                    "media_path": str(path) if existing.kind == "url" else None,
                }
            )
            self.repository.upsert_source(self.task.task_id, source)
            return PreparedSource(source=source, media_path=path, media_info=media_info)
        except AppError:
            return None

    def _do_download(self) -> str:
        assert self.task is not None
        total = max(1, len(self._base_sources))
        complete = len(self._prepared)
        for index, base in self._base_sources.items():
            self._check_cancel()
            if index in self._prepared or index in self._item_errors:
                continue
            metadata = self._resolved_metadata.get(index)
            if metadata is None:
                continue
            url = base.original_url or ""
            adapter = self.adapters.for_url(url)
            item_dir = self.storage.workspace(self.task.task_id) / "media" / f"item_{index:03d}"
            item_dir.mkdir(parents=True, exist_ok=True)
            self.storage.ensure_disk_space()
            try:
                downloaded = adapter.download(
                    metadata,  # type: ignore[arg-type]
                    item_dir,
                    cancel=self.cancel_event,
                    progress=partial(
                        self._download_progress,
                        item_index=index,
                        completed=complete,
                        total=total,
                    ),
                )
                media_info = self.media.probe(Path(downloaded.path))
                self._check_media(media_info, Path(downloaded.path))
                source = base.model_copy(
                    update={
                        "platform": downloaded.metadata.platform,
                        "title": downloaded.metadata.title or base.title,
                        "author": downloaded.metadata.author,
                        "duration_seconds": media_info.duration_seconds,
                        "thumbnail_url": downloaded.metadata.thumbnail_url,
                        "resolved_url": downloaded.metadata.resolved_url,
                        "media_path": downloaded.path,
                        "media_hash": downloaded.media_hash,
                        "size_bytes": downloaded.size_bytes,
                    }
                )
                self._base_sources[index] = source
                self._prepared[index] = PreparedSource(
                    source=source,
                    media_path=Path(downloaded.path),
                    media_info=media_info,
                )
                self.repository.upsert_source(self.task.task_id, source)
            except TaskCancelled:
                raise
            except AppError as exc:
                self._record_item_error(index, exc)
            complete += 1
            self._stage_progress(complete / total * 100, f"已处理 {complete}/{total} 个视频")
        if not self._prepared:
            self._raise_all_failed("视频下载")
        return f"媒体就绪：{len(self._prepared)} 个"

    def _do_audio(self) -> str:
        assert self.task is not None
        candidates = list(self._prepared.values())
        total = max(1, len(candidates))
        for position, prepared in enumerate(candidates, start=1):
            self._check_cancel()
            index = prepared.source.index
            if prepared.transcript is not None:
                self._stage_progress(position / total * 100, f"转写检查点已存在 {index}")
                continue
            transcript_path = self.storage.transcript_path(self.task.task_id, index)
            loaded = self._load_transcript(transcript_path)
            if loaded is not None:
                prepared.transcript = loaded
                self._stage_progress(position / total * 100, f"复用转写检查点 {index}")
                continue
            audio_dir = self.storage.audio_dir(self.task.task_id) / f"item_{index:03d}"
            manifest = audio_dir / "audio.json"
            bundle = self._load_audio_bundle(manifest)
            if bundle is None:
                try:
                    bundle = self.media.extract_audio(
                        prepared.media_path,
                        audio_dir,
                        duration_seconds=prepared.media_info.duration_seconds,
                        cancel=self.cancel_event,
                        progress=partial(self._audio_progress, position=position, total=total),
                    )
                    self.storage.write_json(manifest, bundle.model_dump(mode="json"))
                except TaskCancelled:
                    raise
                except AppError as exc:
                    self._record_item_error(index, exc)
                    self._stage_progress(position / total * 100, f"音频提取失败 {index}")
                    continue
            prepared.audio = bundle
            self._stage_progress(position / total * 100, f"音频就绪 {index}")
        available = [
            p for p in self._prepared.values() if p.transcript is not None or p.audio is not None
        ]
        if not available:
            self._raise_all_failed("音频处理")
        return f"音频就绪：{len(available)} 个"

    def _do_transcribe(self) -> str:
        assert self.task is not None
        candidates = list(self._prepared.values())
        total = max(1, sum(1 for item in candidates if item.transcript is None))
        done = 0
        for prepared in candidates:
            self._check_cancel()
            if prepared.transcript is not None:
                continue
            if prepared.audio is None:
                self._record_item_error(
                    prepared.source.index,
                    AppError(ErrorCode.TRANSCRIPTION_FAILED, "缺少可转写的音频。"),
                )
                continue
            index = prepared.source.index
            try:
                transcript = self.engine.transcribe(
                    prepared.audio,
                    language=self.task.request.language,
                    cancel=self.cancel_event,
                    progress=partial(
                        self._transcribe_progress,
                        item_index=index,
                        done=done,
                        total=total,
                    ),
                )
                transcript = self._normalise_transcript(transcript, prepared.media_info)
                prepared.transcript = transcript
                for warning in transcript.warnings:
                    self._item_warning(index, warning)
                self.storage.write_json(
                    self.storage.transcript_path(self.task.task_id, index),
                    transcript.model_dump(mode="json"),
                )
            except TaskCancelled:
                raise
            except AppError as exc:
                self._record_item_error(index, exc)
            done += 1
            self._stage_progress(done / total * 100, f"转写完成 {done}/{total}")
        if not any(item.transcript is not None for item in self._prepared.values()):
            self._raise_all_failed("语音转写")
        return f"转写就绪：{sum(1 for item in self._prepared.values() if item.transcript)} 个"

    def _do_attachments(self) -> str:
        assert self.task is not None
        documents: list[ParsedDocument] = []
        total = len(self.task.request.attachment_paths) + (
            1 if self.task.request.attachment_text else 0
        )
        processed = 0
        for index, raw_path in enumerate(self.task.request.attachment_paths, start=1):
            self._check_cancel()
            path = self.storage.validate_attachment(raw_path)
            document_id = f"doc_{index:03d}"
            try:
                document = self.parsers.parse(path, document_id=document_id)
            except AppError as exc:
                self.repository.save_document_error(
                    self.task.task_id, document_id, str(path), TaskError.from_app_error(exc)
                )
                raise
            documents.append(document)
            self._documents.append(document)
            self.repository.save_document(self.task.task_id, document)
            self.storage.write_json(
                self.storage.document_path(self.task.task_id, document_id),
                document.model_dump(mode="json"),
            )
            processed += 1
            if total:
                self._stage_progress(processed / total * 100, f"已解析附件 {index}")
        if self.task.request.attachment_text.strip():
            document = self._build_notes_document()
            documents.append(document)
            self._documents.append(document)
            self.repository.save_document(self.task.task_id, document)
            processed += 1
        _ = documents
        if not self._documents:
            return "没有附加文件"
        return f"已解析 {len(self._documents)} 份附件"

    def _do_analyze(self) -> str:
        assert self.task is not None
        candidates = [p for p in self._prepared.values() if p.transcript is not None]
        total = max(1, len(candidates))
        for position, prepared in enumerate(candidates, start=1):
            self._check_cancel()
            index = prepared.source.index
            if index in self._item_errors:
                continue
            warnings: list[str] = []
            try:
                findings = self.analyzer.analyze(
                    transcript=prepared.transcript,  # type: ignore[arg-type]
                    documents=self._documents,
                    instruction=self.task.request.task_instruction,
                    mode=self.task.request.effective_output_mode.value,
                    remove_ads=self.task.request.options.remove_ads,
                    max_findings=self.settings.analysis_max_findings,
                    warnings=warnings,
                )
                prepared.findings = findings
                for warning in warnings:
                    self._item_warning(index, warning)
                if (
                    not findings
                    and self.task.request.effective_output_mode is not OutputMode.TRANSCRIPT
                ):
                    self._item_warning(index, "没有生成关联结论。")
            except TaskCancelled:
                raise
            except AppError as exc:
                self._record_item_error(index, exc)
            except Exception as exc:
                self._record_item_error(
                    index,
                    AppError(
                        ErrorCode.GENERATION_FAILED,
                        "关联分析失败。",
                        retryable=True,
                        details={"exception": type(exc).__name__},
                    ),
                )
            self._stage_progress(position / total * 100, f"已分析 {position}/{total}")
        if not any(p.findings for p in candidates) and candidates:
            self._task_warnings.append("本次任务没有生成可展示的关联结论，完整转写仍可查看。")
        return f"关联分析完成：{len(candidates)} 个视频"

    def _do_generate(self) -> str:
        assert self.task is not None
        items: list[SourceItem] = []
        for index, base in sorted(self._base_sources.items()):
            prepared = self._prepared.get(index)
            error = self._item_errors.get(index)
            warnings = self._item_warnings.get(index, [])
            if prepared is None or prepared.transcript is None:
                item_error = error or TaskError(
                    code=ErrorCode.TRANSCRIPTION_FAILED,
                    message="该视频未能生成转写。",
                    retryable=True,
                )
                items.append(
                    SourceItem(
                        index=index,
                        source=base,
                        status=ItemStatus.FAILED,
                        warnings=warnings,
                        error=item_error,
                    )
                )
                continue
            status = ItemStatus.PARTIAL if error else ItemStatus.COMPLETED
            items.append(
                SourceItem(
                    index=index,
                    source=prepared.source,
                    status=status,
                    transcript=prepared.transcript,
                    related_content=prepared.findings,
                    warnings=warnings,
                    error=error,
                )
            )
        errors = [error for _, error in sorted(self._item_errors.items())]
        if not any(item.transcript is not None for item in items):
            self._raise_all_failed("结果生成")
        result = TaskResult(
            task_id=self.task.task_id,
            status=TaskStatus.COMPLETED,
            created_at=self.task.created_at,
            completed_at=utc_now(),
            items=items,
            errors=errors,
            warnings=list(self._task_warnings),
            schema_version=SCHEMA_VERSION,
        )
        self.task.result = result
        self.task.errors = errors
        self.task.warnings = list(self._task_warnings)
        self.task.error = None
        self.repository.save_result(result)
        try:
            artifacts = self.exporter.export_task(
                self.task.task_id,
                formats=self.task.request.output_formats,
                target_dir=None,
            )
            if self._stage is not None:
                self._stage_record(self._stage).artifacts = [
                    artifact.path for artifact in artifacts
                ]
        except AppError as exc:
            warning = f"自动导出失败：{exc.message} 可在结果页手动重试。"
            result.warnings.append(warning)
            self.task.warnings.append(warning)
            self.repository.save_result(result)
        self.storage.write_json(
            self.storage.result_path(self.task.task_id),
            result.model_dump(mode="json"),
        )
        return f"完成：{sum(1 for item in items if item.transcript)} 个视频，{sum(len(item.related_content) for item in items)} 条结论"

    # ----------------------------------------------------------------- helpers
    def _build_notes_document(self) -> ParsedDocument:
        assert self.task is not None
        text = normalize_text(self.task.request.attachment_text)
        if len(text) > self.settings.max_attachment_chars:
            raise AppError(
                ErrorCode.CONTEXT_TOO_LARGE,
                "任务补充说明超过长度限制。",
                details={"char_count": len(text), "max_chars": self.settings.max_attachment_chars},
            )
        document_id = "doc_notes"
        starts = line_index(text)
        chunks = build_chunks(
            document_id=document_id,
            text=text,
            max_chars=self.settings.attachment_chunk_chars,
            overlap=min(
                self.settings.attachment_chunk_overlap,
                self.settings.attachment_chunk_chars // 2,
            ),
            location_factory=lambda start, end: location_for_offsets(text, starts, start, end),
        )
        return ParsedDocument(
            document_id=document_id,
            file_name="任务补充说明",
            file_type="text",
            content=text,
            chunks=chunks,
            char_count=len(text),
        )

    def _normalise_transcript(self, transcript: Transcript, media_info: MediaInfo) -> Transcript:
        segments = sorted(transcript.segments, key=lambda segment: (segment.start, segment.end))
        max_duration = media_info.duration_seconds or transcript.duration_seconds or 0
        seen: set[str] = set()
        cleaned = []
        for segment in segments:
            if not segment.text.strip():
                continue
            if segment.segment_id in seen:
                segment = segment.model_copy(update={"segment_id": new_id("seg")})
            seen.add(segment.segment_id)
            start = max(0.0, min(float(segment.start), max_duration or segment.start))
            end = max(start, min(float(segment.end), max_duration or segment.end))
            segment = segment.model_copy(update={"start": start, "end": end})
            cleaned.append(segment)
        full_text = "\n".join(segment.text for segment in cleaned)
        warnings = list(transcript.warnings)
        if cleaned:
            low_confidence = [
                segment
                for segment in cleaned
                if segment.confidence is not None and segment.confidence < 0.35
            ]
            if len(low_confidence) > max(3, len(cleaned) // 3):
                warnings.append("较多片段置信度偏低，建议人工抽查。")
        return transcript.model_copy(
            update={
                "segments": cleaned,
                "full_text": full_text,
                "duration_seconds": max_duration or transcript.duration_seconds,
                "warnings": list(dict.fromkeys(warnings)),
            }
        )

    def _load_transcript(self, path: Path) -> Transcript | None:
        payload = self.storage.read_json(path)
        if not payload:
            return None
        try:
            return Transcript.model_validate(payload)
        except Exception:
            logger.warning("Ignoring invalid transcript checkpoint")
            return None

    def _load_audio_bundle(self, manifest: Path) -> AudioBundle | None:
        payload = self.storage.read_json(manifest)
        if not payload:
            return None
        try:
            bundle = AudioBundle.model_validate(payload)
        except Exception:
            return None
        if not bundle.chunks:
            return None
        if not all(Path(chunk.path).is_file() for chunk in bundle.chunks):
            return None
        return bundle

    def _check_media(self, info: MediaInfo, path: Path) -> None:
        if info.duration_seconds > self._effective_max_duration:
            raise AppError(
                ErrorCode.MEDIA_INVALID,
                f"视频时长超过限制（{self._effective_max_duration // 60} 分钟）。",
                details={
                    "file_name": path.name,
                    "duration_seconds": info.duration_seconds,
                    "max_duration_seconds": self._effective_max_duration,
                },
            )
        if info.size_bytes > self.settings.max_video_bytes:
            raise AppError(ErrorCode.MEDIA_INVALID, "视频大小超过限制。")

    def _record_item_error(self, index: int, error: AppError) -> None:
        if self._stage:
            error.stage = error.stage or self._stage.value
        task_error = TaskError.from_app_error(error)
        self._item_errors.setdefault(index, task_error)
        self._item_warning(index, error.message)
        logger.warning(
            "Video item failed",
            extra={
                "task_id": self.task.task_id if self.task else "",
                "stage": self._stage.value if self._stage else "",
                "error_code": error.code.value,
                "event": "item_error",
            },
        )

    def _item_warning(self, index: int, message: str) -> None:
        self._item_warnings.setdefault(index, [])
        if message and message not in self._item_warnings[index]:
            self._item_warnings[index].append(message)

    def _raise_all_failed(self, stage_label: str) -> None:
        if not self._item_errors:
            raise AppError(ErrorCode.INTERNAL_ERROR, f"{stage_label}失败，没有可用视频。")
        first_index = sorted(self._item_errors)[0]
        first = self._item_errors[first_index]
        message = f"所有视频均处理失败（{stage_label}）：{first.message}"
        raise AppError(
            first.code,
            message,
            retryable=any(error.retryable for error in self._item_errors.values()),
            details={
                "items": [error.model_dump(mode="json") for error in self._item_errors.values()]
            },
            stage=self._stage.value if self._stage else None,
        )

    def _stage_record(self, stage: StageName) -> TaskStage:
        assert self.task is not None
        for record in self.task.stages:
            if record.stage == stage:
                return record
        record = TaskStage(stage=stage)
        self.task.stages.append(record)
        return record

    def _save(self) -> None:
        if self.task is None:
            return
        self.task.updated_at = utc_now()
        if self.cancel_event.is_set():
            self.task.cancel_requested = True
        self.task.current_stage = self._stage
        self.repository.save_task(self.task)

    def _check_cancel(self) -> None:
        if self.cancel_event.is_set():
            raise TaskCancelled()

    def _finalize_completed(self) -> None:
        if self.task is None or self.task.result is None:
            raise AppError(ErrorCode.INTERNAL_ERROR, "任务缺少结果，无法完成。")
        self.task.status = TaskStatus.COMPLETED
        self.task.progress = 100
        self.task.current_stage = None
        self.task.error = None
        self.task.finished_at = self.task.result.completed_at or utc_now()
        self.task.updated_at = utc_now()
        self.repository.save_task(self.task)
        self.events.publish(
            ProgressEvent(
                task_id=self.task.task_id,
                task_status=TaskStatus.COMPLETED,
                stage=None,
                stage_status=StageStatus.SUCCEEDED,
                progress=100,
                stage_progress=100,
                message="任务完成",
            )
        )

    def _finish_cancelled(self) -> None:
        if self.task is None:
            return
        self.task.status = TaskStatus.CANCELLED
        self.task.finished_at = utc_now()
        self.task.cancel_requested = True
        error = TaskError(
            code=ErrorCode.TASK_CANCELLED,
            message="任务已取消。",
            retryable=False,
            next_action="如需继续，请重试任务。",
            stage=self._stage.value if self._stage else None,
        )
        self.task.error = error
        if self._stage:
            record = self._stage_record(self._stage)
            record.status = StageStatus.CANCELLED
            record.finished_at = utc_now()
            record.message = "已取消"
        self.repository.request_cancel(self.task.task_id)
        self._save()
        self._emit(StageStatus.CANCELLED, 0, "任务已取消", error=error)
        logger.info("Task cancelled", extra={"task_id": self.task.task_id, "event": "cancelled"})

    def _finish_failed(self, error: AppError) -> None:
        if self.task is None:
            return
        fatal = TaskError.from_app_error(error)
        self.task.status = TaskStatus.FAILED
        self.task.finished_at = utc_now()
        self.task.error = fatal
        existing = [e for _, e in sorted(self._item_errors.items())]
        if not any(item.code == fatal.code and item.message == fatal.message for item in existing):
            existing.append(fatal)
        self.task.errors = existing
        if self._stage:
            record = self._stage_record(self._stage)
            record.status = StageStatus.FAILED
            record.finished_at = utc_now()
            record.error = fatal
            record.message = fatal.message
            if record.started_at:
                record.duration_ms = int(
                    (record.finished_at - record.started_at).total_seconds() * 1000
                )
        self.repository.save_task(self.task)
        self._emit(StageStatus.FAILED, 0, fatal.message, error=fatal)
        logger.warning(
            "Task failed",
            extra={
                "task_id": self.task.task_id,
                "stage": self._stage.value if self._stage else "",
                "error_code": fatal.code.value,
                "event": "failed",
            },
        )

    def _finish_unexpected(self, exc: Exception) -> None:
        self._finish_failed(as_app_error(exc))

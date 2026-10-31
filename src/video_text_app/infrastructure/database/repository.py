"""Database connection, migrations and typed repository."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from video_text_app.domain.errors import AppError, ErrorCode
from video_text_app.domain.models import (
    DocumentChunk,
    ExportArtifact,
    ParsedDocument,
    SourceInfo,
    TaskError,
    TaskFilter,
    TaskRecord,
    TaskResult,
    TaskStage,
    TranscriptSegment,
)
from video_text_app.domain.states import (
    STAGE_ORDER,
    StageStatus,
    TaskStatus,
)
from video_text_app.domain.validators import detect_platform
from video_text_app.logging_config import get_logger
from video_text_app.utils import iso_now

logger = get_logger(__name__)

MIGRATIONS_DIR = Path(__file__).parent / "migrations"


class Database:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)

    @contextmanager
    def connection(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.path, timeout=30, isolation_level=None)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA foreign_keys = ON")
            conn.execute("PRAGMA busy_timeout = 30000")
            conn.execute("PRAGMA journal_mode = WAL")
            conn.execute("PRAGMA synchronous = NORMAL")
            yield conn
        finally:
            conn.close()

    def initialize(self) -> None:
        with self.connection() as conn:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS schema_migrations "
                "(version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)"
            )
            applied = {
                row["version"]
                for row in conn.execute("SELECT version FROM schema_migrations").fetchall()
            }
            for script in sorted(MIGRATIONS_DIR.glob("*.sql")):
                try:
                    version = int(script.stem.split("_", 1)[0])
                except ValueError:
                    continue
                if version in applied:
                    continue
                sql = script.read_text(encoding="utf-8")
                try:
                    conn.execute("BEGIN IMMEDIATE")
                    for statement in _split_statements(sql):
                        conn.execute(statement)
                    conn.execute(
                        "INSERT INTO schema_migrations(version, applied_at) VALUES (?, ?)",
                        (version, iso_now()),
                    )
                    conn.execute("COMMIT")
                except Exception:
                    conn.execute("ROLLBACK")
                    raise
                logger.info("Applied database migration", extra={"event": f"migration_{version}"})


def _split_statements(sql: str) -> list[str]:
    statements: list[str] = []
    buffer: list[str] = []
    for line in sql.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("--"):
            continue
        buffer.append(line)
        if sqlite3.complete_statement("\n".join(buffer)):
            statement = "\n".join(buffer).strip()
            if statement:
                statements.append(statement)
            buffer = []
    if buffer:
        statement = "\n".join(buffer).strip()
        if statement:
            statements.append(statement)
    return statements


class TaskRepository:
    def __init__(self, database: Database) -> None:
        self.db = database

    # ------------------------------------------------------------------ tasks
    def create_task(self, task: TaskRecord) -> None:
        with self.db.connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                conn.execute(
                    """
                    INSERT INTO tasks (
                        task_id, name, status, progress, current_stage, request_json,
                        result_json, created_at, updated_at, started_at, finished_at,
                        error_json, errors_json, warnings_json, cancel_requested
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        task.task_id,
                        task.name,
                        task.status.value,
                        task.progress,
                        task.current_stage.value if task.current_stage else None,
                        task.request.model_dump_json(),
                        task.result.model_dump_json() if task.result else None,
                        task.created_at.isoformat(),
                        task.updated_at.isoformat(),
                        task.started_at.isoformat() if task.started_at else None,
                        task.finished_at.isoformat() if task.finished_at else None,
                        task.error.model_dump_json() if task.error else None,
                        _dump_list(task.errors),
                        json.dumps(task.warnings, ensure_ascii=False),
                        int(task.cancel_requested),
                    ),
                )
                for stage in STAGE_ORDER:
                    conn.execute(
                        """
                        INSERT INTO task_stages(task_id, stage, status, progress, attempt,
                            message, artifacts_json)
                        VALUES (?, ?, ?, 0, 1, '', '[]')
                        """,
                        (task.task_id, stage.value, StageStatus.PENDING.value),
                    )
                self._event(conn, task.task_id, "created", task.status.value)
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise

    def save_task(self, task: TaskRecord) -> None:
        with self.db.connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                conn.execute(
                    """
                    UPDATE tasks SET name = ?, status = ?, progress = ?, current_stage = ?,
                        request_json = ?, result_json = ?, updated_at = ?, started_at = ?,
                        finished_at = ?, error_json = ?, errors_json = ?, warnings_json = ?,
                        cancel_requested = ?
                    WHERE task_id = ?
                    """,
                    (
                        task.name,
                        task.status.value,
                        task.progress,
                        task.current_stage.value if task.current_stage else None,
                        task.request.model_dump_json(),
                        task.result.model_dump_json() if task.result else None,
                        task.updated_at.isoformat(),
                        task.started_at.isoformat() if task.started_at else None,
                        task.finished_at.isoformat() if task.finished_at else None,
                        task.error.model_dump_json() if task.error else None,
                        _dump_list(task.errors),
                        json.dumps(task.warnings, ensure_ascii=False),
                        int(task.cancel_requested),
                        task.task_id,
                    ),
                )
                for stage in task.stages:
                    self._write_stage(conn, task.task_id, stage)
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise

    def set_status(
        self,
        task_id: str,
        status: TaskStatus,
        *,
        progress: float | None = None,
        current_stage=None,
        error: TaskError | None = None,
        cancel_requested: bool | None = None,
        finished: bool = False,
    ) -> None:
        fields = ["status = ?", "updated_at = ?"]
        values: list[Any] = [status.value, iso_now()]
        if progress is not None:
            fields.append("progress = ?")
            values.append(max(0.0, min(100.0, float(progress))))
        if current_stage is not None:
            fields.append("current_stage = ?")
            values.append(current_stage.value if hasattr(current_stage, "value") else current_stage)
        if error is not None:
            fields.extend(["error_json = ?", "errors_json = ?"])
            values.extend(
                [
                    error.model_dump_json(),
                    json.dumps([error.model_dump(mode="json")], ensure_ascii=False),
                ]
            )
        if cancel_requested is not None:
            fields.append("cancel_requested = ?")
            values.append(int(cancel_requested))
        if finished:
            fields.append("finished_at = ?")
            values.append(iso_now())
        values.append(task_id)
        with self.db.connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                conn.execute(f"UPDATE tasks SET {', '.join(fields)} WHERE task_id = ?", values)
                self._event(conn, task_id, "status", status.value)
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise

    def request_cancel(self, task_id: str) -> None:
        with self.db.connection() as conn:
            conn.execute(
                "UPDATE tasks SET cancel_requested = 1, updated_at = ? WHERE task_id = ?",
                (iso_now(), task_id),
            )
            self._event(conn, task_id, "cancel_requested", "")

    def rename_task(self, task_id: str, name: str) -> None:
        cleaned = " ".join(name.split())[:120]
        if not cleaned:
            raise AppError(ErrorCode.INVALID_REQUEST, "任务名称不能为空。")
        with self.db.connection() as conn:
            cursor = conn.execute(
                "UPDATE tasks SET name = ?, updated_at = ? WHERE task_id = ?",
                (cleaned, iso_now(), task_id),
            )
            if cursor.rowcount == 0:
                raise AppError(ErrorCode.TASK_NOT_FOUND, "任务不存在。")

    def get_task(self, task_id: str) -> TaskRecord:
        with self.db.connection() as conn:
            row = conn.execute("SELECT * FROM tasks WHERE task_id = ?", (task_id,)).fetchone()
            if row is None:
                raise AppError(ErrorCode.TASK_NOT_FOUND, "任务不存在或已被删除。")
            stages = self._load_stages(conn, task_id)
        return _row_to_task(row, stages)

    def list_tasks(self, filters: TaskFilter | None = None) -> list[TaskRecord]:
        filters = filters or TaskFilter()
        clauses = ["1=1"]
        params: list[Any] = []
        if filters.status is not None:
            clauses.append("status = ?")
            params.append(filters.status.value)
        with self.db.connection() as conn:
            rows = conn.execute(
                f"SELECT * FROM tasks WHERE {' AND '.join(clauses)} "
                "ORDER BY created_at DESC LIMIT ?",
                (*params, min(500, filters.limit * 4)),
            ).fetchall()
            tasks = [_row_to_task(row, []) for row in rows]
            platforms_by_task = self._platforms_for_tasks(conn, [t.task_id for t in tasks])
        query = filters.query.strip().casefold()
        results: list[TaskRecord] = []
        for task in tasks:
            platforms = platforms_by_task.get(task.task_id, set())
            if not platforms:
                platforms = _request_platforms(task)
            if filters.platform is not None and filters.platform.value not in platforms:
                continue
            if query:
                haystack = " ".join(
                    [
                        task.name,
                        task.request.task_instruction,
                        " ".join(task.request.video_urls),
                        " ".join(task.request.local_video_paths),
                    ]
                ).casefold()
                if query not in haystack:
                    continue
            results.append(task)
            if len(results) >= filters.limit:
                break
        return results

    def list_completed(self, limit: int = 100) -> list[TaskRecord]:
        filters = TaskFilter(status=TaskStatus.COMPLETED, limit=limit)
        return self.list_tasks(filters)

    def delete_task(self, task_id: str) -> None:
        with self.db.connection() as conn:
            conn.execute("DELETE FROM tasks WHERE task_id = ?", (task_id,))

    def mark_interrupted_tasks(self) -> list[str]:
        """Active tasks from a previous process cannot be resumed automatically.

        Their checkpoints remain on disk so the user can explicitly retry from the
        task details screen.
        """

        active = [
            status.value
            for status in (
                TaskStatus.PENDING,
                TaskStatus.VALIDATING,
                TaskStatus.RESOLVING,
                TaskStatus.DOWNLOADING,
                TaskStatus.MEDIA_READY,
                TaskStatus.TRANSCRIBING,
                TaskStatus.ENRICHING,
                TaskStatus.GENERATING,
            )
        ]
        placeholders = ",".join("?" for _ in active)
        error = TaskError(
            code=ErrorCode.INTERNAL_ERROR,
            message="应用上次退出时任务被中断，可从检查点重试。",
            retryable=True,
            next_action="打开任务并点击“重试任务”。",
        )
        with self.db.connection() as conn:
            rows = conn.execute(
                f"SELECT task_id FROM tasks WHERE status IN ({placeholders})", active
            ).fetchall()
            task_ids = [row["task_id"] for row in rows]
            if task_ids:
                conn.execute("BEGIN IMMEDIATE")
                try:
                    conn.execute(
                        f"UPDATE tasks SET status = ?, error_json = ?, errors_json = ?, "
                        f"updated_at = ?, finished_at = ? WHERE status IN ({placeholders})",
                        (
                            TaskStatus.FAILED.value,
                            error.model_dump_json(),
                            json.dumps([error.model_dump(mode="json")], ensure_ascii=False),
                            iso_now(),
                            iso_now(),
                            *active,
                        ),
                    )
                    for task_id in task_ids:
                        self._event(conn, task_id, "interrupted", "")
                    conn.execute("COMMIT")
                except Exception:
                    conn.execute("ROLLBACK")
                    raise
        return task_ids

    # ----------------------------------------------------------------- stages
    def save_stage(self, task_id: str, stage: TaskStage) -> None:
        with self.db.connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                self._write_stage(conn, task_id, stage)
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise

    def get_stages(self, task_id: str) -> list[TaskStage]:
        with self.db.connection() as conn:
            return self._load_stages(conn, task_id)

    def _load_stages(self, conn: sqlite3.Connection, task_id: str) -> list[TaskStage]:
        rows = conn.execute("SELECT * FROM task_stages WHERE task_id = ?", (task_id,)).fetchall()
        by_name = {}
        for row in rows:
            stage = TaskStage(
                stage=row["stage"],
                status=StageStatus(row["status"]),
                progress=float(row["progress"]),
                attempt=int(row["attempt"]),
                started_at=_dt(row["started_at"]),
                finished_at=_dt(row["finished_at"]),
                duration_ms=row["duration_ms"],
                message=row["message"] or "",
                error=TaskError.model_validate_json(row["error_json"])
                if row["error_json"]
                else None,
                artifacts=json.loads(row["artifacts_json"] or "[]"),
            )
            by_name[stage.stage] = stage
        return [by_name[stage] for stage in STAGE_ORDER if stage in by_name]

    def _write_stage(self, conn: sqlite3.Connection, task_id: str, stage: TaskStage) -> None:
        conn.execute(
            """
            INSERT INTO task_stages(task_id, stage, status, progress, attempt, started_at,
                finished_at, duration_ms, message, error_json, artifacts_json)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(task_id, stage) DO UPDATE SET
                status = excluded.status,
                progress = excluded.progress,
                attempt = excluded.attempt,
                started_at = excluded.started_at,
                finished_at = excluded.finished_at,
                duration_ms = excluded.duration_ms,
                message = excluded.message,
                error_json = excluded.error_json,
                artifacts_json = excluded.artifacts_json
            """,
            (
                task_id,
                stage.stage.value,
                stage.status.value,
                stage.progress,
                stage.attempt,
                stage.started_at.isoformat() if stage.started_at else None,
                stage.finished_at.isoformat() if stage.finished_at else None,
                stage.duration_ms,
                stage.message,
                stage.error.model_dump_json() if stage.error else None,
                json.dumps(stage.artifacts, ensure_ascii=False),
            ),
        )

    # ---------------------------------------------------------------- sources
    def upsert_source(self, task_id: str, source: SourceInfo) -> None:
        with self.db.connection() as conn:
            conn.execute(
                """
                INSERT INTO video_sources(task_id, item_index, kind, original_url, local_path,
                    platform, title, author, duration_seconds, thumbnail_url, resolved_url,
                    media_path, media_hash, size_bytes, metadata_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(task_id, item_index) DO UPDATE SET
                    kind = excluded.kind, original_url = excluded.original_url,
                    local_path = excluded.local_path, platform = excluded.platform,
                    title = excluded.title, author = excluded.author,
                    duration_seconds = excluded.duration_seconds,
                    thumbnail_url = excluded.thumbnail_url,
                    resolved_url = excluded.resolved_url, media_path = excluded.media_path,
                    media_hash = excluded.media_hash, size_bytes = excluded.size_bytes
                """,
                (
                    task_id,
                    source.index,
                    source.kind,
                    source.original_url,
                    source.local_path,
                    source.platform.value,
                    source.title,
                    source.author,
                    source.duration_seconds,
                    source.thumbnail_url,
                    source.resolved_url,
                    source.media_path,
                    source.media_hash,
                    source.size_bytes,
                    source.model_dump_json(),
                    iso_now(),
                ),
            )

    def load_sources(self, task_id: str) -> dict[int, SourceInfo]:
        with self.db.connection() as conn:
            rows = conn.execute(
                "SELECT * FROM video_sources WHERE task_id = ? ORDER BY item_index",
                (task_id,),
            ).fetchall()
        return {int(row["item_index"]): _row_to_source(row) for row in rows}

    # -------------------------------------------------------------- documents
    def save_document(self, task_id: str, document: ParsedDocument) -> None:
        with self.db.connection() as conn:
            conn.execute(
                """
                INSERT INTO attachments(task_id, document_id, file_name, file_type, path,
                    status, content, chunks_json, char_count, warnings_json, created_at)
                VALUES (?, ?, ?, ?, ?, 'parsed', ?, ?, ?, ?, ?)
                ON CONFLICT(task_id, document_id) DO UPDATE SET
                    status = 'parsed', content = excluded.content,
                    chunks_json = excluded.chunks_json, char_count = excluded.char_count,
                    warnings_json = excluded.warnings_json
                """,
                (
                    task_id,
                    document.document_id,
                    document.file_name,
                    document.file_type,
                    document.path,
                    document.content,
                    json.dumps(
                        [chunk.model_dump(mode="json") for chunk in document.chunks],
                        ensure_ascii=False,
                    ),
                    document.char_count,
                    json.dumps(document.warnings, ensure_ascii=False),
                    iso_now(),
                ),
            )

    def save_document_error(
        self, task_id: str, document_id: str, path: str, error: TaskError
    ) -> None:
        with self.db.connection() as conn:
            conn.execute(
                """
                INSERT INTO attachments(task_id, document_id, file_name, file_type, path,
                    status, error_json, created_at)
                VALUES (?, ?, ?, ?, ?, 'failed', ?, ?)
                ON CONFLICT(task_id, document_id) DO UPDATE SET
                    status = 'failed', error_json = excluded.error_json
                """,
                (
                    task_id,
                    document_id,
                    Path(path).name,
                    Path(path).suffix.lstrip(".").lower(),
                    path,
                    error.model_dump_json(),
                    iso_now(),
                ),
            )

    def load_documents(self, task_id: str) -> list[ParsedDocument]:
        with self.db.connection() as conn:
            rows = conn.execute(
                "SELECT * FROM attachments WHERE task_id = ? AND status = 'parsed' ORDER BY id",
                (task_id,),
            ).fetchall()
        return [
            ParsedDocument(
                document_id=row["document_id"],
                file_name=row["file_name"],
                file_type=row["file_type"],
                path=row["path"],
                content=row["content"],
                chunks=[
                    DocumentChunk.model_validate(chunk)
                    for chunk in json.loads(row["chunks_json"] or "[]")
                ],
                char_count=row["char_count"],
                warnings=json.loads(row["warnings_json"] or "[]"),
            )
            for row in rows
        ]

    # --------------------------------------------------------------- results
    def save_result(self, result: TaskResult) -> None:
        with self.db.connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                conn.execute(
                    "UPDATE tasks SET result_json = ?, updated_at = ?, "
                    "finished_at = COALESCE(?, finished_at) WHERE task_id = ?",
                    (
                        result.model_dump_json(),
                        iso_now(),
                        result.completed_at.isoformat() if result.completed_at else None,
                        result.task_id,
                    ),
                )
                conn.execute("DELETE FROM segments WHERE task_id = ?", (result.task_id,))
                conn.execute("DELETE FROM findings WHERE task_id = ?", (result.task_id,))
                for item in result.items:
                    if item.transcript:
                        for position, segment in enumerate(item.transcript.segments):
                            conn.execute(
                                """
                                INSERT INTO segments(task_id, item_index, segment_id, position,
                                    start_seconds, end_seconds, text, original_text, confidence,
                                    language, speaker, is_highlight, edited)
                                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                                """,
                                (
                                    result.task_id,
                                    item.index,
                                    segment.segment_id,
                                    position,
                                    segment.start,
                                    segment.end,
                                    segment.text,
                                    segment.original_text,
                                    segment.confidence,
                                    segment.language,
                                    segment.speaker,
                                    int(segment.is_highlight),
                                    int(segment.edited),
                                ),
                            )
                    for position, finding in enumerate(item.related_content):
                        conn.execute(
                            """
                            INSERT INTO findings(task_id, item_index, finding_id, position,
                                topic, summary, evidence_json, status, inference, category,
                                confidence)
                            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                            """,
                            (
                                result.task_id,
                                item.index,
                                finding.finding_id,
                                position,
                                finding.topic,
                                finding.summary,
                                json.dumps(
                                    [ev.model_dump(mode="json") for ev in finding.evidence],
                                    ensure_ascii=False,
                                ),
                                finding.status.value,
                                int(finding.inference),
                                finding.category,
                                finding.confidence,
                            ),
                        )
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise

    def update_segment(
        self,
        task_id: str,
        item_index: int,
        segment_id: str,
        *,
        text: str | None = None,
        is_highlight: bool | None = None,
    ) -> TranscriptSegment:
        with self.db.connection() as conn:
            row = conn.execute(
                "SELECT * FROM segments WHERE task_id = ? AND item_index = ? AND segment_id = ?",
                (task_id, item_index, segment_id),
            ).fetchone()
            if row is None:
                raise AppError(ErrorCode.TASK_NOT_FOUND, "转写片段不存在。")
            new_text = row["text"] if text is None else text.strip()
            if not new_text:
                raise AppError(ErrorCode.INVALID_REQUEST, "转写片段不能为空。")
            highlight = row["is_highlight"] if is_highlight is None else int(is_highlight)
            original = row["original_text"] or row["text"]
            edited = int(new_text != original)
            conn.execute(
                "UPDATE segments SET text = ?, original_text = ?, is_highlight = ?, edited = ? "
                "WHERE task_id = ? AND item_index = ? AND segment_id = ?",
                (
                    new_text,
                    original,
                    highlight,
                    edited,
                    task_id,
                    item_index,
                    segment_id,
                ),
            )
            updated = conn.execute(
                "SELECT * FROM segments WHERE task_id = ? AND item_index = ? AND segment_id = ?",
                (task_id, item_index, segment_id),
            ).fetchone()
        return _row_to_segment(updated)

    def save_export(self, artifact: ExportArtifact) -> None:
        with self.db.connection() as conn:
            conn.execute(
                "INSERT INTO exports(task_id, format, path, created_at, schema_version) "
                "VALUES (?, ?, ?, ?, ?)",
                (
                    artifact.task_id,
                    artifact.format.value,
                    artifact.path,
                    artifact.created_at.isoformat(),
                    artifact.schema_version,
                ),
            )

    def list_exports(self, task_id: str) -> list[ExportArtifact]:
        with self.db.connection() as conn:
            rows = conn.execute(
                "SELECT * FROM exports WHERE task_id = ? ORDER BY created_at DESC", (task_id,)
            ).fetchall()
        return [
            ExportArtifact(
                task_id=row["task_id"],
                format=row["format"],
                path=row["path"],
                created_at=_required_dt(row["created_at"]),
                schema_version=row["schema_version"],
            )
            for row in rows
        ]

    # -------------------------------------------------------------- retention
    def expired_task_ids(self, retention_days: int) -> list[str]:
        cutoff = (datetime.now(UTC) - timedelta(days=retention_days)).isoformat()
        with self.db.connection() as conn:
            rows = conn.execute(
                "SELECT task_id FROM tasks WHERE created_at < ? "
                "AND status IN ('COMPLETED','FAILED','CANCELLED')",
                (cutoff,),
            ).fetchall()
        return [row["task_id"] for row in rows]

    def log_event(self, task_id: str, event: str, detail: str = "") -> None:
        with self.db.connection() as conn:
            self._event(conn, task_id, event, detail)

    def _event(self, conn: sqlite3.Connection, task_id: str, event: str, detail: str) -> None:
        try:
            conn.execute(
                "INSERT INTO task_events(task_id, event, detail, created_at) VALUES (?, ?, ?, ?)",
                (task_id, event[:80], detail[:500], iso_now()),
            )
        except sqlite3.Error:
            logger.debug("Could not write task event", exc_info=True)

    def _platforms_for_tasks(
        self, conn: sqlite3.Connection, task_ids: list[str]
    ) -> dict[str, set[str]]:
        if not task_ids:
            return {}
        placeholders = ",".join("?" for _ in task_ids)
        rows = conn.execute(
            f"SELECT task_id, platform FROM video_sources WHERE task_id IN ({placeholders})",
            task_ids,
        ).fetchall()
        mapping: dict[str, set[str]] = {}
        for row in rows:
            mapping.setdefault(row["task_id"], set()).add(row["platform"])
        return mapping


def _request_platforms(task: TaskRecord) -> set[str]:
    found = {detect_platform(url).value for url in task.request.video_urls}
    if task.request.local_video_paths:
        found.add("local_file")
    if "unknown" in found:
        found.discard("unknown")
        found.add("generic")
    return found


def _row_to_task(row: sqlite3.Row, stages: list[TaskStage]) -> TaskRecord:
    result = TaskResult.model_validate_json(row["result_json"]) if row["result_json"] else None
    error = TaskError.model_validate_json(row["error_json"]) if row["error_json"] else None
    errors = [TaskError.model_validate(item) for item in json.loads(row["errors_json"] or "[]")]
    request = json.loads(row["request_json"])
    return TaskRecord(
        task_id=row["task_id"],
        name=row["name"],
        status=TaskStatus(row["status"]),
        progress=float(row["progress"]),
        current_stage=row["current_stage"],
        request=request,
        created_at=_required_dt(row["created_at"]),
        updated_at=_required_dt(row["updated_at"]),
        started_at=_dt(row["started_at"]),
        finished_at=_dt(row["finished_at"]),
        error=error,
        errors=errors,
        warnings=json.loads(row["warnings_json"] or "[]"),
        result=result,
        stages=stages,
        cancel_requested=bool(row["cancel_requested"]),
    )


def _row_to_source(row: sqlite3.Row) -> SourceInfo:
    try:
        metadata = json.loads(row["metadata_json"] or "{}")
    except ValueError:
        metadata = {}
    return SourceInfo(
        index=int(row["item_index"]),
        kind=row["kind"],
        original_url=row["original_url"],
        local_path=row["local_path"],
        platform=row["platform"],
        title=row["title"] or metadata.get("title") or "",
        author=row["author"] or metadata.get("author") or "",
        duration_seconds=row["duration_seconds"],
        thumbnail_url=row["thumbnail_url"],
        resolved_url=row["resolved_url"],
        media_path=row["media_path"],
        media_hash=row["media_hash"],
        size_bytes=row["size_bytes"],
    )


def _row_to_segment(row: sqlite3.Row) -> TranscriptSegment:
    return TranscriptSegment(
        segment_id=row["segment_id"],
        start=float(row["start_seconds"]),
        end=float(row["end_seconds"]),
        text=row["text"],
        original_text=row["original_text"],
        confidence=row["confidence"],
        language=row["language"],
        speaker=row["speaker"],
        is_highlight=bool(row["is_highlight"]),
        edited=bool(row["edited"]),
    )


def _dt(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


def _required_dt(value: str | None) -> datetime:
    if not value:
        raise AppError(ErrorCode.INTERNAL_ERROR, "任务时间戳缺失，数据库可能已损坏。")
    return datetime.fromisoformat(value)


def _dump_list(items) -> str:
    return json.dumps([item.model_dump(mode="json") for item in items], ensure_ascii=False)

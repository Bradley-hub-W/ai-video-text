"""Filesystem layout for application data, tasks, exports, logs and models."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from platformdirs import user_config_path, user_data_path

from video_text_app import APP_NAME
from video_text_app.domain.errors import AppError, ErrorCode

_TASK_ID_RE = re.compile(r"^[A-Za-z0-9_-]{8,80}$")


def default_data_root() -> Path:
    return user_data_path(APP_NAME, appauthor=False, roaming=False)


def default_config_dir() -> Path:
    return user_config_path(APP_NAME, appauthor=False, roaming=False)


@dataclass(frozen=True)
class RuntimePaths:
    """All mutable storage is derived from one root so it can be relocated."""

    root: Path
    config_dir: Path

    @property
    def database(self) -> Path:
        return self.root / "app.db"

    @property
    def tasks(self) -> Path:
        return self.root / "tasks"

    @property
    def cache(self) -> Path:
        return self.root / "cache"

    @property
    def exports(self) -> Path:
        return self.root / "exports"

    @property
    def logs(self) -> Path:
        return self.root / "logs"

    @property
    def models(self) -> Path:
        return self.root / "models"

    @property
    def config_file(self) -> Path:
        return self.config_dir / "config.json"

    def ensure(self) -> RuntimePaths:
        for directory in (
            self.root,
            self.config_dir,
            self.tasks,
            self.cache,
            self.exports,
            self.logs,
            self.models,
        ):
            directory.mkdir(parents=True, exist_ok=True)
        return self

    def task_dir(self, task_id: str) -> Path:
        if not _TASK_ID_RE.fullmatch(task_id):
            raise AppError(ErrorCode.INVALID_REQUEST, "任务 ID 格式非法。")
        return self.tasks / task_id

    def task_subdir(self, task_id: str, name: str) -> Path:
        safe = re.sub(r"[^A-Za-z0-9_-]", "_", name)
        path = self.task_dir(task_id) / safe
        path.mkdir(parents=True, exist_ok=True)
        return path


def build_paths(
    data_root: str | Path | None = None, config_dir: str | Path | None = None
) -> RuntimePaths:
    root = Path(data_root).expanduser().resolve() if data_root else default_data_root().resolve()
    cfg = Path(config_dir).expanduser().resolve() if config_dir else default_config_dir().resolve()
    return RuntimePaths(root=root, config_dir=cfg).ensure()

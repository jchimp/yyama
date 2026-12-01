"""Seed helpers for the profile tests."""

from datetime import UTC, datetime
from pathlib import Path

from yyama.core.paths import Paths
from yyama.core.schemas import (
    Install,
    InstallsFile,
    ModelFile,
    ModelsFile,
    RunningServer,
    StateFile,
)
from yyama.core.store import open_stores

NOW = datetime(2026, 11, 27, tzinfo=UTC)


def add_model(
    paths: Paths,
    alias: str,
    *,
    kind: str = "model",
    create_file: bool = True,
    mmproj: str | None = None,
) -> ModelFile:
    """Add a model record, and by default its (empty) file."""
    file = f"local/{alias}.gguf"
    record = ModelFile.model_validate(
        {
            "alias": alias,
            "file": file,
            "size_bytes": 1,
            "added_at": NOW,
            "kind": kind,
            "mmproj": mmproj,
        }
    )
    if create_file:
        path = paths.model_path(file)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"")

    def add(current: ModelsFile) -> ModelsFile:
        current.models.append(record)
        return current

    open_stores(paths).models.update(add)
    return record


def add_install(paths: Paths, install_id: str) -> None:
    """Add an install record."""
    record = Install(
        id=install_id,
        tag=install_id.split("-")[0],
        backend="cpu",
        server_path="llama-server.exe",
        installed_at=NOW,
    )

    def add(current: InstallsFile) -> InstallsFile:
        current.installs.append(record)
        return current

    open_stores(paths).installs.update(add)


def add_server(paths: Paths, name: str, *, model: str = "qwen", pid: int = 4242) -> None:
    """Add a running server record."""
    record = RunningServer(
        name=name,
        model=model,
        install="b1-cpu",
        pid=pid,
        host="127.0.0.1",
        port=8080,
        started_at=NOW,
    )

    def add(current: StateFile) -> StateFile:
        current.servers.append(record)
        return current

    open_stores(paths).state.update(add)


def absolute(*parts: str) -> Path:
    """An absolute path that is absolute on Windows and on Linux."""
    return Path(Path.home().anchor, *parts)

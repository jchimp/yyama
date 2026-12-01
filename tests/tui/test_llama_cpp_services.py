"""The real adapter of the llama.cpp screen, on a temporary data folder. No network."""

import threading
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path

import pytest

from yyama.core.errors import YyamaError
from yyama.core.paths import Paths
from yyama.core.schemas import Install, RunningServer
from yyama.core.store import open_stores
from yyama.installer.assets import Target
from yyama.installer.github import Release as GithubRelease
from yyama.installer.github import ReleaseAsset, ResolvedRelease
from yyama.installer.install import RemoveResult
from yyama.installer.target import NvidiaInfo
from yyama.tui.services import installs as installs_module
from yyama.tui.services.installs import RealInstalls
from yyama.tui.transfers import TransferCancelledError, TransferContext

NOW = datetime(2026, 11, 30, 12, 0, tzinfo=UTC)


def make_install(install_id: str = "b1-cpu") -> Install:
    return Install(
        id=install_id,
        tag=install_id.split("-")[0],
        backend="cpu",
        server_path="llama-server.exe",
        installed_at=NOW,
    )


def make_server(install: str = "b1-cpu") -> RunningServer:
    return RunningServer(
        name="inkling",
        model="smol",
        install=install,
        pid=4242,
        host="127.0.0.1",
        port=8080,
        started_at=NOW,
    )


def add_install(paths: Paths, install: Install) -> Path:
    open_stores(paths).installs.update(
        lambda file: file.model_copy(update={"installs": [*file.installs, install]})
    )
    folder = paths.install_dir(install.id)
    folder.mkdir(parents=True)
    (folder / install.server_path).write_bytes(b"server")
    return folder


def add_server(paths: Paths, server: RunningServer) -> None:
    open_stores(paths).state.update(
        lambda state: state.model_copy(update={"servers": [*state.servers, server]})
    )


def adapter(paths: Paths) -> RealInstalls:
    return RealInstalls(lambda: paths)


def test_overview_has_folders_the_default_and_the_live_servers(
    paths: Paths, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = add_install(paths, make_install())
    server = make_server()
    monkeypatch.setattr(installs_module, "live_servers", lambda _paths: [server])
    overview = adapter(paths).overview()
    assert overview.installs_dir == paths.installs_dir
    (row,) = overview.rows
    assert row.folder == folder
    assert row.server == folder / "llama-server.exe"
    assert row.folder_exists
    assert row.used_by == (server,)
    assert not row.is_default


def test_overview_of_an_empty_data_folder_is_empty(paths: Paths) -> None:
    overview = adapter(paths).overview()
    assert overview.rows == []
    assert overview.default_install is None


def test_remove_passes_a_live_servers_function_and_so_does_the_plan(
    paths: Paths, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[tuple[bool, list[RunningServer]]] = []
    live = [make_server()]

    def fake_remove(
        got_paths: Paths,
        install_id: str,
        *,
        dry_run: bool = False,
        running_servers: Callable[[], Sequence[RunningServer]] | None = None,
        **_: object,
    ) -> RemoveResult:
        assert running_servers is not None
        seen.append((dry_run, list(running_servers())))
        return RemoveResult(
            make_install(install_id), got_paths.install_dir(install_id), True, False, dry_run
        )

    monkeypatch.setattr(installs_module, "remove_install", fake_remove)
    monkeypatch.setattr(installs_module, "live_servers", lambda _paths: live)
    adapter(paths).plan_removal("b1-cpu")
    adapter(paths).remove("b1-cpu")
    assert seen == [(True, live), (False, live)]


def test_a_live_server_blocks_the_removal_and_nothing_is_deleted(
    paths: Paths, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = add_install(paths, make_install())
    monkeypatch.setattr(installs_module, "live_servers", lambda _paths: [make_server()])
    for call in (adapter(paths).plan_removal, adapter(paths).remove):
        with pytest.raises(YyamaError, match="used by a running server: inkling"):
            call("b1-cpu")
    assert folder.is_dir()


def test_a_record_of_a_dead_server_does_not_block_the_removal(paths: Paths) -> None:
    folder = add_install(paths, make_install())
    # A PID that no process has, so `live_servers` drops the record.
    dead = make_server().model_copy(update={"pid": 2**22 - 3})
    add_server(paths, dead)
    result = adapter(paths).remove("b1-cpu")
    assert result.dir == folder
    assert not folder.exists()
    assert open_stores(paths).state.read().servers == []


def test_lookup_names_the_detected_backend_and_the_builds_for_this_machine(
    paths: Paths, monkeypatch: pytest.MonkeyPatch
) -> None:
    names = [
        "llama-b12800-bin-win-cpu-x64.zip",
        "llama-b12800-bin-win-vulkan-x64.zip",
        "llama-b12800-bin-win-cuda-12.4-x64.zip",
        "llama-b12800-bin-ubuntu-x64.zip",
    ]
    assets = [
        ReleaseAsset(name=name, size=1, browser_download_url=f"https://example.invalid/{name}")  # pyright: ignore[reportArgumentType]
        for name in names
    ]
    release = GithubRelease(tag_name="b12800", assets=assets)
    monkeypatch.setattr(installs_module, "detect_target", lambda: Target("win", "x64"))
    monkeypatch.setattr(
        installs_module,
        "resolve_release",
        lambda client, tag: ResolvedRelease(release, pointed_from="v1.0"),
    )
    monkeypatch.setattr(installs_module, "probe_nvidia", lambda: NvidiaInfo(present=True))
    add_install(paths, make_install("b12800-cpu"))
    context = TransferContext(threading.Event(), lambda _: None, lambda _: None)
    info = adapter(paths).lookup_release(None, context)
    assert info.tag == "b12800"
    assert info.pointed_from == "v1.0"
    assert info.detected == "cuda"
    assert info.backends == ("cpu", "cuda", "vulkan")
    assert info.installed == ("b12800-cpu",)


def test_lookup_stops_after_a_cancel(paths: Paths, monkeypatch: pytest.MonkeyPatch) -> None:
    release = GithubRelease(tag_name="b1", assets=[])
    monkeypatch.setattr(installs_module, "detect_target", lambda: Target("win", "x64"))
    monkeypatch.setattr(
        installs_module, "resolve_release", lambda client, tag: ResolvedRelease(release)
    )
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(TransferCancelledError):
        adapter(paths).lookup_release(None, TransferContext(cancel, lambda _: None, lambda _: None))

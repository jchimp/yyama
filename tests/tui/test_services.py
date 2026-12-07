import threading
from pathlib import Path

import pytest

from yyama.core.paths import Paths
from yyama.hf.pull import ProgressFn as PullProgressFn
from yyama.hf.pull import PullProgress
from yyama.installer.install import ProgressFn as InstallProgressFn
from yyama.tui.services import build_services
from yyama.tui.services import hub as hub_module
from yyama.tui.services import installs as installs_module
from yyama.tui.services.hub import PullRequest, RealHub
from yyama.tui.services.installs import InstallRequest, RealInstalls
from yyama.tui.services.servers import RealServers
from yyama.tui.transfers import TransferCancelledError, TransferContext, TransferProgress


class Recorder:
    def __init__(self) -> None:
        self.cancel = threading.Event()
        self.progress: list[TransferProgress] = []
        self.phases: list[str] = []

    def context(self) -> TransferContext:
        return TransferContext(self.cancel, self.progress.append, self.phases.append)


def test_build_services_reads_an_empty_data_folder(paths: Paths) -> None:
    services = build_services(paths)
    assert services.installs.list_installs().installs == []
    assert services.files.list_files() == []
    assert services.files.models_dir() == paths.models_dir
    assert services.profiles.list_profiles().rows == []
    assert services.settings.theme() == "dark"


def test_the_theme_is_stored_in_config_toml(paths: Paths) -> None:
    services = build_services(paths)
    services.settings.set_theme("light")
    assert services.settings.theme() == "light"
    assert 'theme = "light"' in paths.config_file.read_text(encoding="utf-8")


def test_the_dashboard_layout_is_stored_in_config_toml(paths: Paths) -> None:
    services = build_services(paths)
    assert services.settings.dashboard_layout() == "classic"
    services.settings.set_dashboard_layout("log")
    assert services.settings.dashboard_layout() == "log"
    assert 'dashboard_layout = "log"' in paths.config_file.read_text(encoding="utf-8")


def test_a_folder_setting_applies_to_the_next_call(paths: Paths, tmp_path: Path) -> None:
    services = build_services(paths)
    other = tmp_path / "elsewhere"
    services.settings.set("models_dir", str(other))
    assert services.files.models_dir() == other


def test_the_servers_adapter_is_the_real_one(paths: Paths) -> None:
    servers = build_services(paths).servers
    assert isinstance(servers, RealServers)
    # An empty data folder has no server records, so no process is looked at for them.
    assert servers.list_servers().managed == []
    servers.close()


def test_install_maps_progress_and_phases(paths: Paths, monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_install(*args: object, on_progress: InstallProgressFn, **kwargs: object) -> str:
        on_progress("resolving", 0, 0)
        on_progress("downloading", 10, 100)
        on_progress("extracting", 100, 100)
        return "result"

    monkeypatch.setattr(installs_module, "install_llama", fake_install)
    recorder = Recorder()
    result = RealInstalls(lambda: paths).install(InstallRequest(tag="b1"), recorder.context())
    assert result == "result"
    assert recorder.progress == [TransferProgress(10, 100)]
    assert recorder.phases == ["looking up the release", "extracting"]


def test_install_stops_at_the_next_report_after_a_cancel(
    paths: Paths, monkeypatch: pytest.MonkeyPatch
) -> None:
    recorder = Recorder()

    def fake_install(*args: object, on_progress: InstallProgressFn, **kwargs: object) -> str:
        on_progress("downloading", 10, 100)
        recorder.cancel.set()
        on_progress("downloading", 20, 100)
        raise AssertionError("not reached")

    monkeypatch.setattr(installs_module, "install_llama", fake_install)
    with pytest.raises(TransferCancelledError):
        RealInstalls(lambda: paths).install(InstallRequest(), recorder.context())
    assert recorder.progress == [TransferProgress(10, 100)]


def test_pull_passes_the_request_and_maps_overall_progress(
    paths: Paths, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: dict[str, object] = {}

    def fake_pull(
        client: object,
        paths_arg: Paths,
        ref: str,
        *,
        on_progress: PullProgressFn,
        cancel: threading.Event,
        **kwargs: object,
    ) -> str:
        seen.update(kwargs, ref=ref, cancel=cancel)
        on_progress(PullProgress("b.gguf", 2, 3, 5, 10, 0, 25, 40))
        return "pulled"

    monkeypatch.setattr(hub_module, "pull_model", fake_pull)
    recorder = Recorder()
    request = PullRequest("user/repo:Q4_K_M", alias="smol", no_mmproj=True)
    assert RealHub(lambda: paths).pull(request, recorder.context()) == "pulled"
    assert seen["ref"] == "user/repo:Q4_K_M"
    assert seen["alias"] == "smol"
    assert seen["no_mmproj"] is True
    assert seen["cancel"] is recorder.cancel
    assert recorder.progress == [TransferProgress(25, 40, "b.gguf", 2, 3)]

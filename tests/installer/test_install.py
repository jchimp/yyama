import os
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest

from tests.installer.helpers import WIN, FakeGitHub, download_url, tag_url
from tests.installer.real_asset_names import REAL_TAG
from tests.support import FakeClock, FakeSpawn
from yyama.core.errors import YyamaError
from yyama.core.paths import Paths
from yyama.core.schemas import Backend, Install, RunningServer
from yyama.core.store import open_stores, read_config, update_config
from yyama.installer.assets import Target
from yyama.installer.install import (
    InstallResult,
    Phase,
    list_installs,
    remove_install,
    remove_stale_work_dirs,
    set_default_install,
)
from yyama.installer.install import install_llama as real_install_llama

CPU_ZIP = download_url("llama-b12800-bin-win-cpu-x64.zip")
CUDART_ZIP = download_url("cudart-llama-bin-win-cuda-12.4-x64.zip")


def _server(install: str) -> RunningServer:
    return RunningServer(
        name="fast",
        model="m",
        install=install,
        pid=4242,
        host="127.0.0.1",
        port=8080,
        started_at=datetime(2026, 1, 1, tzinfo=UTC),
    )


class Setup:
    """Everything that an install needs, with the outside world faked."""

    def __init__(
        self, client: httpx.Client, paths: Paths, clock: FakeClock, spawn: FakeSpawn
    ) -> None:
        self.client, self.paths, self.clock, self.spawn = client, paths, clock, spawn
        self.logs: list[str] = []
        self.progress: list[tuple[Phase, int, int]] = []

    def install(
        self,
        tag: str | None = REAL_TAG,
        backend: Backend | None = "cpu",
        *,
        force: bool = False,
        target: Target = WIN,
        env: dict[str, str] | None = None,
    ) -> InstallResult:
        return real_install_llama(
            self.client,
            self.paths,
            tag=tag,
            backend=backend,
            force=force,
            target=target,
            env=env or {},
            spawn=self.spawn,
            clock=self.clock,
            on_progress=lambda phase, done, total: self.progress.append((phase, done, total)),
            log=self.logs.append,
        )

    def records(self) -> list[Install]:
        return open_stores(self.paths).installs.read().installs

    def folders(self) -> list[str]:
        if not self.paths.installs_dir.exists():
            return []
        return sorted(p.name for p in self.paths.installs_dir.iterdir())

    def default(self) -> str | None:
        return read_config(self.paths).default_install

    def assert_clean(self) -> None:
        """No record, no default, no install folder, no work folder."""
        assert self.records() == []
        assert self.default() is None
        assert self.folders() == []


@pytest.fixture
def setup(client: httpx.Client, paths: Paths, fake_clock: FakeClock, no_nvidia: FakeSpawn) -> Setup:
    return Setup(client, paths, fake_clock, no_nvidia)


class TestInstall:
    def test_installs_the_latest_build_records_it_and_makes_it_the_default(
        self, setup: Setup
    ) -> None:
        result = setup.install(tag=None, backend=None)

        assert result.status == "installed"
        assert result.became_default
        assert result.install == Install(
            id="b12800-vulkan",
            tag="b12800",
            backend="vulkan",
            server_path="llama-server.exe",
            installed_at=setup.clock.now(),
        )
        assert setup.records() == [result.install]
        assert setup.default() == "b12800-vulkan"
        folder = setup.paths.install_dir("b12800-vulkan")
        assert sorted(p.name for p in folder.iterdir()) == ["llama-server.exe", "llama.dll"]
        # No work folder and no downloaded archive stay behind.
        assert setup.folders() == ["b12800-vulkan"]

    def test_says_why_it_chose_the_backend_and_the_release(self, setup: Setup) -> None:
        setup.install(tag=None, backend=None)
        text = "\n".join(setup.logs)
        assert "v1.1.0 has no binaries" in text
        assert "build b12800" in text
        assert "Detected backend: vulkan" in text

    def test_follows_the_pointer_of_a_stable_release(self, setup: Setup) -> None:
        setup.install(tag="v1.1.0")
        assert [r.id for r in setup.records()] == ["b12800-cpu"]

    def test_installs_cuda_with_the_runtime_libraries_in_the_same_folder(
        self,
        client: httpx.Client,
        paths: Paths,
        fake_clock: FakeClock,
        nvidia_13_3: FakeSpawn,
        github: FakeGitHub,
    ) -> None:
        setup = Setup(client, paths, fake_clock, nvidia_13_3)
        result = setup.install(backend=None)

        assert result.install.id == "b12800-cuda"
        # The driver supports CUDA 13.3, so the 12.4 build is used, not 13.5.
        downloads = [r.url for r in github.requests if r.url.endswith(".zip")]
        assert downloads == [download_url("llama-b12800-bin-win-cuda-12.4-x64.zip"), CUDART_ZIP]
        folder = setup.paths.install_dir("b12800-cuda")
        assert sorted(p.name for p in folder.iterdir()) == [
            "cudart64_12.dll",
            "llama-server.exe",
            "llama.dll",
        ]

    def test_uses_the_linux_asset_and_the_linux_server_name(
        self, setup: Setup, github: FakeGitHub
    ) -> None:
        result = setup.install(target=Target("ubuntu", "arm64"))
        assert result.install.server_path == "llama-server"
        assert download_url("llama-b12800-bin-ubuntu-arm64.tar.gz") in [
            r.url for r in github.requests
        ]
        # The top folder of the tar.gz is removed.
        folder = setup.paths.install_dir("b12800-cpu")
        assert sorted(p.name for p in folder.iterdir()) == ["libllama.so", "llama-server"]

    def test_does_nothing_when_the_id_is_installed_and_does_not_download(
        self, setup: Setup, github: FakeGitHub
    ) -> None:
        setup.install()
        update_config(setup.paths, lambda c: c.model_copy(update={"default_install": "other"}))
        github.requests.clear()

        second = setup.install()

        assert second.status == "exists"
        assert not second.became_default
        assert [r.url for r in github.requests] == [tag_url(REAL_TAG)]
        assert len(setup.records()) == 1
        assert setup.default() == "other"

    def test_second_install_does_not_take_the_default(self, setup: Setup) -> None:
        setup.install(backend="cpu")
        second = setup.install(backend="vulkan")
        assert not second.became_default
        assert setup.default() == "b12800-cpu"
        assert [r.id for r in setup.records()] == ["b12800-cpu", "b12800-vulkan"]

    def test_replaces_the_install_with_force(self, setup: Setup) -> None:
        setup.install(backend="cpu")
        setup.install(backend="vulkan")
        (setup.paths.install_dir("b12800-cpu") / "old-file").write_bytes(b"x")
        setup.clock.advance(3600)

        result = setup.install(backend="cpu", force=True)

        assert result.status == "installed"
        assert not result.became_default
        assert not (setup.paths.install_dir("b12800-cpu") / "old-file").exists()
        records = {r.id: r for r in setup.records()}
        assert sorted(records) == ["b12800-cpu", "b12800-vulkan"]
        assert records["b12800-cpu"].installed_at == setup.clock.now()
        assert setup.folders() == ["b12800-cpu", "b12800-vulkan"]

    def test_replaces_a_folder_that_has_no_record(self, setup: Setup) -> None:
        # A crash can leave a folder with no record.
        half = setup.paths.install_dir("b12800-cpu")
        half.mkdir(parents=True)
        (half / "half-file").write_bytes(b"x")
        setup.install(force=True)
        assert not (half / "half-file").exists()
        assert (half / "llama-server.exe").exists()

    def test_sends_the_token_to_the_api_only(self, setup: Setup, github: FakeGitHub) -> None:
        setup.install(tag=None, env={"GITHUB_TOKEN": "secret-token"})
        assert len(github.requests) > 3
        for request in github.requests:
            is_api = request.url.startswith("https://api.github.com/")
            assert request.authorization == ("Bearer secret-token" if is_api else None)
        assert "secret-token" not in "\n".join(setup.logs)

    def test_names_the_available_backends_when_the_backend_has_no_build(self, setup: Setup) -> None:
        with pytest.raises(YyamaError) as caught:
            setup.install(backend="metal")
        assert caught.value.hint == "Available backends for this system: cpu, cuda, vulkan."
        setup.assert_clean()

    def test_reports_progress_by_phase(self, setup: Setup) -> None:
        setup.install()
        phases = [phase for phase, _, _ in setup.progress]
        assert phases[0] == "resolving"
        assert phases[-1] == "finishing"
        downloads = [p for p in setup.progress if p[0] == "downloading"]
        extracts = [p for p in setup.progress if p[0] == "extracting"]
        assert downloads
        assert extracts
        _, done, total = downloads[-1]
        assert done == total > 0
        assert extracts[-1] == ("extracting", total, total)
        # Bytes only go up.
        assert [d for _, d, _ in downloads] == sorted(d for _, d, _ in downloads)

    def test_progress_of_a_cuda_install_counts_both_archives_together(
        self,
        client: httpx.Client,
        paths: Paths,
        fake_clock: FakeClock,
        nvidia_13_3: FakeSpawn,
        github: FakeGitHub,
    ) -> None:
        setup = Setup(client, paths, fake_clock, nvidia_13_3)
        setup.install(backend="cuda")
        sizes = [
            len(github.body(n))
            for n in (
                "llama-b12800-bin-win-cuda-12.4-x64.zip",
                "cudart-llama-bin-win-cuda-12.4-x64.zip",
            )
        ]
        totals = {total for phase, _, total in setup.progress if phase == "downloading"}
        assert totals == {sum(sizes)}
        extracts = [d for phase, d, _ in setup.progress if phase == "extracting"]
        assert extracts == [sizes[0], sum(sizes)]

    def test_log_names_each_archive_and_step_of_a_cuda_install(
        self,
        client: httpx.Client,
        paths: Paths,
        fake_clock: FakeClock,
        nvidia_13_3: FakeSpawn,
    ) -> None:
        setup = Setup(client, paths, fake_clock, nvidia_13_3)
        setup.install(backend="cuda")
        steps = [line for line in setup.logs if line.startswith(("Downloading", "Extracting"))]
        assert [line.split(":")[0] for line in steps] == [
            "Downloading 1 of 2",
            "Extracting 1 of 2",
            "Downloading 2 of 2",
            "Extracting 2 of 2",
        ]

    def test_log_of_one_archive_has_no_count(self, setup: Setup) -> None:
        setup.install()
        steps = [line for line in setup.logs if line.startswith(("Downloading", "Extracting"))]
        assert [line.split(":")[0] for line in steps] == ["Downloading", "Extracting"]

    def test_can_run_in_a_worker_thread(self, setup: Setup) -> None:
        results: list[InstallResult] = []
        errors: list[BaseException] = []

        def work() -> None:
            try:
                results.append(setup.install())
            except BaseException as error:
                errors.append(error)

        thread = threading.Thread(target=work)
        thread.start()
        thread.join(timeout=30)
        assert errors == []
        assert [r.install.id for r in results] == ["b12800-cpu"]


class TestFailure:
    def test_leaves_nothing_when_the_download_fails(self, setup: Setup, github: FakeGitHub) -> None:
        github.overrides[CPU_ZIP] = lambda: httpx.Response(500, text="error")
        with pytest.raises(YyamaError, match="failed with HTTP 500"):
            setup.install()
        setup.assert_clean()

    def test_leaves_nothing_when_the_download_is_cut_short(
        self, setup: Setup, github: FakeGitHub
    ) -> None:
        github.overrides[CPU_ZIP] = lambda: httpx.Response(200, content=b"short")
        with pytest.raises(YyamaError, match="is incomplete"):
            setup.install()
        setup.assert_clean()

    def test_says_when_an_archive_has_no_digest(self, setup: Setup, github: FakeGitHub) -> None:
        # Old GitHub releases have no digest in their data.
        release = github.release_json(REAL_TAG)
        assets = release["assets"]
        assert isinstance(assets, list)
        for asset in assets:
            asset["digest"] = None
        github.overrides[tag_url(REAL_TAG)] = lambda: httpx.Response(200, json=release)

        assert setup.install().status == "installed"

        name = "llama-b12800-bin-win-cpu-x64.zip"
        assert (
            f"Warning: the release gives no SHA-256 digest for {name}. Only its size was checked."
            in setup.logs
        )

    def test_does_not_warn_when_the_digest_was_checked(self, setup: Setup) -> None:
        setup.install()
        assert not any("digest" in line for line in setup.logs)

    def test_leaves_nothing_when_the_digest_does_not_match(
        self, setup: Setup, github: FakeGitHub
    ) -> None:
        body = github.body("llama-b12800-bin-win-cpu-x64.zip")
        damaged = bytes([body[0] ^ 1]) + body[1:]
        github.overrides[CPU_ZIP] = lambda: httpx.Response(200, content=damaged)
        with pytest.raises(YyamaError, match="SHA-256 digest does not match"):
            setup.install()
        setup.assert_clean()

    def test_leaves_nothing_when_the_second_archive_fails(
        self,
        client: httpx.Client,
        paths: Paths,
        fake_clock: FakeClock,
        nvidia_13_3: FakeSpawn,
        github: FakeGitHub,
    ) -> None:
        setup = Setup(client, paths, fake_clock, nvidia_13_3)
        github.overrides[CUDART_ZIP] = lambda: httpx.Response(502, text="error")
        with pytest.raises(YyamaError, match="HTTP 502"):
            setup.install(backend=None)
        setup.assert_clean()

    def test_leaves_nothing_when_the_network_breaks_during_the_download(
        self, setup: Setup, github: FakeGitHub
    ) -> None:
        def broken() -> httpx.Response:
            raise httpx.ReadError("connection reset")

        github.overrides[CPU_ZIP] = broken
        with pytest.raises(YyamaError, match=r"Download of .* failed: connection reset"):
            setup.install()
        setup.assert_clean()

    def test_leaves_nothing_when_the_archive_is_damaged(
        self, setup: Setup, github: FakeGitHub
    ) -> None:
        # Right size and digest for the release data, but not a zip file.
        github.raw["llama-b12800-bin-win-cpu-x64.zip"] = b"this is not a zip file"
        with pytest.raises(YyamaError, match="Could not extract archive"):
            setup.install()
        setup.assert_clean()

    def test_leaves_nothing_when_an_entry_points_outside_the_folder(
        self, setup: Setup, github: FakeGitHub
    ) -> None:
        github.files["llama-b12800-bin-win-cpu-x64.zip"] = {
            "llama-server.exe": b"x",
            "../../evil.exe": b"x",
        }
        with pytest.raises(YyamaError, match="points outside the install folder"):
            setup.install()
        setup.assert_clean()
        assert not (setup.paths.home / "evil.exe").exists()
        assert not (setup.paths.home.parent / "evil.exe").exists()

    def test_leaves_nothing_when_the_build_has_no_llama_server(
        self, setup: Setup, github: FakeGitHub
    ) -> None:
        github.files["llama-b12800-bin-win-cpu-x64.zip"] = {"llama-cli.exe": b"x"}
        with pytest.raises(YyamaError, match="has no llama-server program"):
            setup.install()
        setup.assert_clean()

    def test_keeps_the_old_install_when_force_fails(self, setup: Setup, github: FakeGitHub) -> None:
        first = setup.install()
        (setup.paths.install_dir("b12800-cpu") / "old-file").write_bytes(b"x")
        github.overrides[CPU_ZIP] = lambda: httpx.Response(500, text="error")

        with pytest.raises(YyamaError, match="HTTP 500"):
            setup.install(force=True)

        assert setup.records() == [first.install]
        assert (setup.paths.install_dir("b12800-cpu") / "old-file").exists()
        assert setup.folders() == ["b12800-cpu"]

    def test_force_is_refused_before_the_download_while_a_server_uses_the_install(
        self, setup: Setup
    ) -> None:
        first = setup.install()
        setup.install(backend="vulkan")
        (setup.paths.install_dir("b12800-cpu") / "old-file").write_bytes(b"x")
        open_stores(setup.paths).state.update(
            lambda state: state.model_copy(update={"servers": [_server("b12800-cpu")]})
        )
        setup.progress.clear()

        with pytest.raises(YyamaError, match="used by a running server: fast") as caught:
            setup.install(force=True)

        assert "yyama stop" in (caught.value.hint or "")
        assert not any(phase == "downloading" for phase, _, _ in setup.progress)
        assert first.install in setup.records()
        assert (setup.paths.install_dir("b12800-cpu") / "old-file").exists()
        assert setup.folders() == ["b12800-cpu", "b12800-vulkan"]
        # A server of another install does not block.
        assert setup.install(backend="vulkan", force=True).status == "installed"

    def test_force_is_refused_when_a_server_starts_during_the_download(
        self, setup: Setup, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        first = setup.install()
        (setup.paths.install_dir("b12800-cpu") / "old-file").write_bytes(b"x")
        answers = [[], [_server("b12800-cpu")]]
        monkeypatch.setattr(
            "yyama.installer.install.servers_using_install",
            lambda paths, install_id: answers.pop(0),
        )

        with pytest.raises(YyamaError, match="used by a running server: fast"):
            setup.install(force=True)

        assert answers == []
        assert setup.records() == [first.install]
        assert (setup.paths.install_dir("b12800-cpu") / "old-file").exists()
        assert setup.folders() == ["b12800-cpu"]

    def test_puts_the_old_install_back_when_the_record_cannot_be_written(
        self, setup: Setup, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        first = setup.install()
        (setup.paths.install_dir("b12800-cpu") / "old-file").write_bytes(b"x")

        def refuse(file: object, install: object) -> object:
            raise YyamaError("The disk is full.")

        monkeypatch.setattr("yyama.installer.install._upsert", refuse)
        with pytest.raises(YyamaError, match="disk is full"):
            setup.install(force=True)

        assert setup.records() == [first.install]
        assert (setup.paths.install_dir("b12800-cpu") / "old-file").exists()
        assert setup.folders() == ["b12800-cpu"]


class TestStaleWorkFolders:
    NOW = datetime(2026, 11, 26, 12, tzinfo=UTC)

    def work_dir(self, folder: Path, name: str, age: timedelta) -> Path:
        path = folder / name
        path.mkdir(parents=True)
        (path / "part.zip").write_bytes(b"x")
        stamp = (self.NOW - age).timestamp()
        os.utime(path, (stamp, stamp))
        return path

    def test_removes_old_work_folders_and_keeps_the_others(self, tmp_path: Path) -> None:
        old = self.work_dir(tmp_path, ".tmp-b1-cpu-4242", timedelta(days=2))
        old_removal = self.work_dir(tmp_path, ".tmp-rm-b2-cpu-4242", timedelta(days=6))
        young = self.work_dir(tmp_path, ".tmp-b3-cpu-5151", timedelta(hours=1))
        install = self.work_dir(tmp_path, "b4-cpu", timedelta(days=30))

        result = remove_stale_work_dirs(tmp_path, self.NOW)

        assert sorted(result.removed) == sorted([old, old_removal])
        assert result.warnings == []
        assert young.exists()
        assert install.exists()

    def test_does_nothing_when_there_is_no_folder(self, tmp_path: Path) -> None:
        result = remove_stale_work_dirs(tmp_path / "missing", self.NOW)
        assert result.removed == []
        assert result.warnings == []

    def test_an_install_removes_an_old_work_folder_and_says_so(self, setup: Setup) -> None:
        old = self.work_dir(setup.paths.installs_dir, ".tmp-b1-cpu-4242", timedelta(days=2))
        # The fake clock is in 2026-01-01, so make the folder old for that clock.
        stamp = (setup.clock.now() - timedelta(days=2)).timestamp()
        os.utime(old, (stamp, stamp))
        setup.install()
        assert f"Removed the old work folder {old}." in setup.logs
        assert setup.folders() == ["b12800-cpu"]


class TestListUseRemove:
    @pytest.fixture(autouse=True)
    def two_installs(self, setup: Setup) -> None:
        setup.install(backend="cpu")
        setup.clock.advance(3600)
        setup.install(backend="vulkan")

    def test_lists_installs_oldest_first_with_the_default(self, paths: Paths) -> None:
        listing = list_installs(paths)
        assert [i.id for i in listing.installs] == ["b12800-cpu", "b12800-vulkan"]
        assert listing.default_install == "b12800-cpu"

    def test_use_sets_the_default(self, paths: Paths) -> None:
        installed = set_default_install(paths, "b12800-vulkan")
        assert installed.id == "b12800-vulkan"
        assert list_installs(paths).default_install == "b12800-vulkan"

    def test_use_refuses_an_unknown_id_and_names_the_installed_ones(self, paths: Paths) -> None:
        with pytest.raises(YyamaError) as caught:
            set_default_install(paths, "b1-cpu")
        assert "No llama.cpp install has the id 'b1-cpu'" in caught.value.message
        assert caught.value.hint == "Installed: b12800-cpu, b12800-vulkan."
        assert list_installs(paths).default_install == "b12800-cpu"

    def test_a_dry_run_changes_nothing(self, paths: Paths) -> None:
        before = paths.installs_file.read_text(encoding="utf-8")
        result = remove_install(paths, "b12800-cpu", dry_run=True)
        assert result.dry_run
        assert result.dir == paths.install_dir("b12800-cpu")
        assert result.dir_exists
        assert result.was_default
        assert paths.installs_file.read_text(encoding="utf-8") == before
        assert paths.install_dir("b12800-cpu").exists()
        assert list_installs(paths).default_install == "b12800-cpu"

    def test_removes_the_folder_and_the_record_and_keeps_the_default_of_another(
        self, paths: Paths
    ) -> None:
        result = remove_install(paths, "b12800-vulkan")
        assert not result.was_default
        assert sorted(p.name for p in paths.installs_dir.iterdir()) == ["b12800-cpu"]
        listing = list_installs(paths)
        assert [i.id for i in listing.installs] == ["b12800-cpu"]
        assert listing.default_install == "b12800-cpu"

    def test_clears_the_default_when_the_default_is_removed(self, paths: Paths) -> None:
        result = remove_install(paths, "b12800-cpu")
        assert result.was_default
        listing = list_installs(paths)
        assert listing.default_install is None
        assert [i.id for i in listing.installs] == ["b12800-vulkan"]

    def test_removes_the_record_when_the_folder_is_already_gone(self, paths: Paths) -> None:
        paths.install_dir("b12800-vulkan").rename(paths.installs_dir / ".moved")
        result = remove_install(paths, "b12800-vulkan")
        assert not result.dir_exists
        assert len(list_installs(paths).installs) == 1

    def test_refuses_an_unknown_id(self, paths: Paths) -> None:
        with pytest.raises(YyamaError, match=r"No llama\.cpp install has the id"):
            remove_install(paths, "nope")

    def server(self, install: str) -> RunningServer:
        return RunningServer(
            name="fast",
            model="m",
            install=install,
            pid=4242,
            host="127.0.0.1",
            port=8080,
            started_at=datetime(2026, 1, 1, tzinfo=UTC),
        )

    def test_refuses_when_a_server_in_the_state_file_uses_the_install(self, paths: Paths) -> None:
        open_stores(paths).state.update(
            lambda state: state.model_copy(update={"servers": [self.server("b12800-cpu")]})
        )
        for dry_run in (False, True):
            with pytest.raises(YyamaError, match="used by a running server: fast") as caught:
                remove_install(paths, "b12800-cpu", dry_run=dry_run)
            assert "yyama stop" in (caught.value.hint or "")
        assert paths.install_dir("b12800-cpu").exists()
        assert len(list_installs(paths).installs) == 2
        # A server of another install does not block.
        remove_install(paths, "b12800-vulkan")

    def test_uses_the_function_that_the_server_feature_gives(self, paths: Paths) -> None:
        # The state file is not read when the caller says which servers run now.
        open_stores(paths).state.update(
            lambda state: state.model_copy(update={"servers": [self.server("b12800-cpu")]})
        )
        remove_install(paths, "b12800-cpu", running_servers=lambda: [])
        assert [i.id for i in list_installs(paths).installs] == ["b12800-vulkan"]
        with pytest.raises(YyamaError, match="used by a running server"):
            remove_install(
                paths, "b12800-vulkan", running_servers=lambda: [self.server("b12800-vulkan")]
            )

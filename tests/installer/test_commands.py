import json
from collections.abc import Callable
from datetime import UTC, datetime
from functools import partial

import pytest

from tests.installer.helpers import WIN, FakeGitHub
from tests.support import CliResult, FakeClock, FakeSpawn, PromptAnswers
from yyama.core.http import create_client
from yyama.core.paths import Paths
from yyama.core.schemas import RunningServer
from yyama.core.store import open_stores, read_config
from yyama.installer import commands
from yyama.installer import install as install_module
from yyama.installer.install import install_llama

type Cli = Callable[..., CliResult]


@pytest.fixture(autouse=True)
def offline(
    monkeypatch: pytest.MonkeyPatch,
    github: FakeGitHub,
    no_nvidia: FakeSpawn,
    fake_clock: FakeClock,
) -> None:
    """Give the commands the fake GitHub, no `nvidia-smi`, a Windows target and a fake clock."""
    # A new client for each command, as the real code does: a client closes after one use.
    monkeypatch.setattr(
        commands, "_open_client", lambda: create_client(transport=github.transport())
    )
    # In the install module: the command imports `install_llama` when it runs.
    monkeypatch.setattr(
        install_module,
        "install_llama",
        partial(install_llama, target=WIN, env={}, spawn=no_nvidia, clock=fake_clock),
    )


class TestInstall:
    def test_installs_and_makes_the_first_install_the_default(self, cli: Cli, paths: Paths) -> None:
        result = cli("llama", "install", "b12800", "--backend", "cpu")
        assert result.exit_code == 0
        assert result.stdout.splitlines() == [
            "Installed b12800-cpu.",
            "b12800-cpu is now the default install.",
        ]
        # Progress and information go to stderr, so stdout stays clean for a script.
        assert "Downloading: 100%" in result.stderr
        assert read_config(paths).default_install == "b12800-cpu"
        assert (paths.install_dir("b12800-cpu") / "llama-server.exe").is_file()

    def test_two_archives_read_in_order_in_a_log(self, cli: Cli) -> None:
        result = cli("llama", "install", "b12800", "--backend", "cuda")
        assert result.exit_code == 0
        lines = result.stderr.splitlines()
        marks = [
            next(i for i, line in enumerate(lines) if line.startswith(prefix))
            for prefix in (
                "Downloading 1 of 2: llama-b12800-bin-win-cuda",
                "Extracting 1 of 2: llama-b12800-bin-win-cuda",
                "Downloading 2 of 2: cudart-llama-bin-win-cuda",
                "Extracting 2 of 2: cudart-llama-bin-win-cuda",
            )
        ]
        assert marks == sorted(marks)
        # No percent line says "Extracted", which stood between two "Downloading" lines.
        assert not any(line.startswith("Extracted") for line in lines)
        percents = [line for line in lines if line.startswith("Downloading: ")]
        assert percents[-1].startswith("Downloading: 100%")

    def test_detects_the_backend_for_the_latest_release(self, cli: Cli) -> None:
        result = cli("llama", "install")
        assert result.exit_code == 0
        assert "Installed b12800-vulkan." in result.stdout
        assert "Detected backend: vulkan" in result.stderr

    def test_a_second_install_of_the_same_id_changes_nothing(self, cli: Cli) -> None:
        cli("llama", "install", "b12800", "--backend", "cpu")
        result = cli("llama", "install", "b12800", "--backend", "cpu")
        assert result.exit_code == 0
        assert result.stdout == (
            "b12800-cpu is already installed. Nothing was changed. "
            "Use --force to download it again.\n"
        )

    def test_force_replaces_the_install(self, cli: Cli) -> None:
        cli("llama", "install", "b12800", "--backend", "cpu")
        result = cli("llama", "install", "b12800", "--backend", "cpu", "--force")
        assert result.stdout == "Installed b12800-cpu.\n"

    def test_refuses_a_backend_that_does_not_exist(self, cli: Cli, paths: Paths) -> None:
        result = cli("llama", "install", "--backend", "rocm")
        assert result.exit_code == 1
        assert "Error: 'rocm' is not a backend." in result.stderr
        assert "Use one of: cpu, cuda, vulkan, metal." in result.stderr
        assert not paths.installs_dir.exists()

    def test_names_the_available_backends_when_the_release_has_no_build(self, cli: Cli) -> None:
        result = cli("llama", "install", "b12800", "--backend", "metal")
        assert result.exit_code == 1
        assert "no prebuilt 'metal' build for win x64" in result.stderr
        assert "Available backends for this system: cpu, cuda, vulkan." in result.stderr

    def test_refuses_a_tag_that_is_not_plain(self, cli: Cli) -> None:
        result = cli("llama", "install", "../x")
        assert result.exit_code == 1
        assert "not a valid release tag" in result.stderr


class TestList:
    def test_says_what_to_do_when_nothing_is_installed(self, cli: Cli) -> None:
        for args in (("llama",), ("llama", "list")):
            result = cli(*args)
            assert result.exit_code == 0
            assert (
                result.stdout == "No llama.cpp version is installed. Run `yyama llama install`.\n"
            )

    def test_marks_the_default(self, cli: Cli) -> None:
        cli("llama", "install", "b12800", "--backend", "cpu")
        cli("llama", "install", "b12800", "--backend", "vulkan")
        for args in (("llama",), ("llama", "list")):
            lines = cli(*args).stdout.splitlines()
            cpu = next(line for line in lines if "b12800-cpu" in line)
            vulkan = next(line for line in lines if "b12800-vulkan" in line)
            assert "*" in cpu
            assert "*" not in vulkan

    def test_prints_json(self, cli: Cli) -> None:
        cli("llama", "install", "b12800", "--backend", "cpu")
        cli("llama", "install", "b12800", "--backend", "vulkan")
        for args in (("llama", "--json"), ("llama", "list", "--json")):
            rows = json.loads(cli(*args).stdout)
            assert [(r["id"], r["is_default"]) for r in rows] == [
                ("b12800-cpu", True),
                ("b12800-vulkan", False),
            ]
            assert rows[0]["server_path"] == "llama-server.exe"
            assert rows[0]["tag"] == "b12800"

    def test_prints_an_empty_json_list(self, cli: Cli) -> None:
        assert json.loads(cli("llama", "list", "--json").stdout) == []


class TestUse:
    def test_sets_the_default(self, cli: Cli, paths: Paths) -> None:
        cli("llama", "install", "b12800", "--backend", "cpu")
        cli("llama", "install", "b12800", "--backend", "vulkan")
        result = cli("llama", "use", "b12800-vulkan")
        assert result.stdout == "b12800-vulkan is now the default install.\n"
        assert read_config(paths).default_install == "b12800-vulkan"

    def test_refuses_an_unknown_id(self, cli: Cli) -> None:
        result = cli("llama", "use", "b1-cpu")
        assert result.exit_code == 1
        assert "No llama.cpp install has the id 'b1-cpu'" in result.stderr
        assert "Nothing is installed" in result.stderr


class TestRemove:
    @pytest.fixture(autouse=True)
    def installed(self, cli: Cli) -> None:
        cli("llama", "install", "b12800", "--backend", "cpu")

    def test_asks_and_removes(self, cli: Cli, paths: Paths, answer_prompts: PromptAnswers) -> None:
        result = cli("llama", "rm", "b12800-cpu")
        assert result.exit_code == 0
        assert answer_prompts.questions == ["Remove b12800-cpu and its folder?"]
        assert "Will remove the folder" in result.stdout
        assert "Removed b12800-cpu." in result.stdout
        assert "was the default install. No default is set now." in result.stdout
        assert not paths.install_dir("b12800-cpu").exists()
        assert read_config(paths).default_install is None

    def test_keeps_everything_when_the_answer_is_no(
        self, cli: Cli, paths: Paths, answer_prompts: PromptAnswers
    ) -> None:
        answer_prompts.reply = False
        result = cli("llama", "rm", "b12800-cpu")
        assert result.exit_code == 1
        assert "Not confirmed. Nothing was changed." in result.stderr
        assert paths.install_dir("b12800-cpu").exists()

    def test_yes_skips_the_question(self, cli: Cli, paths: Paths) -> None:
        result = cli("llama", "rm", "b12800-cpu", "--yes")
        assert result.exit_code == 0
        assert not paths.install_dir("b12800-cpu").exists()

    def test_without_a_terminal_and_without_yes_it_refuses(self, cli: Cli, paths: Paths) -> None:
        result = cli("llama", "rm", "b12800-cpu")
        assert result.exit_code == 1
        assert "not a terminal" in result.stderr
        assert paths.install_dir("b12800-cpu").exists()

    def test_a_dry_run_shows_the_effect_and_changes_nothing(self, cli: Cli, paths: Paths) -> None:
        result = cli("llama", "rm", "b12800-cpu", "--dry-run", "--yes")
        assert result.exit_code == 0
        assert "Will remove the folder" in result.stdout
        assert "Will clear the default install" in result.stdout
        assert "Dry run: nothing was changed." in result.stdout
        assert paths.install_dir("b12800-cpu").exists()
        assert read_config(paths).default_install == "b12800-cpu"

    def test_refuses_while_a_server_uses_the_install(
        self, cli: Cli, paths: Paths, answer_prompts: PromptAnswers
    ) -> None:
        server = RunningServer(
            name="fast",
            model="m",
            install="b12800-cpu",
            pid=4242,
            host="127.0.0.1",
            port=8080,
            started_at=datetime(2026, 1, 1, tzinfo=UTC),
        )
        open_stores(paths).state.update(lambda s: s.model_copy(update={"servers": [server]}))
        for args in (("--yes",), ("--dry-run",)):
            result = cli("llama", "rm", "b12800-cpu", *args)
            assert result.exit_code == 1
            assert "used by a running server: fast" in result.stderr
            assert "yyama stop" in result.stderr
        assert answer_prompts.questions == []
        assert paths.install_dir("b12800-cpu").exists()

    def test_refuses_an_unknown_id(self, cli: Cli) -> None:
        result = cli("llama", "rm", "nope", "--yes")
        assert result.exit_code == 1
        assert "No llama.cpp install has the id 'nope'" in result.stderr


class TestReporters:
    def test_a_log_line_ends_an_open_progress_line_in_a_terminal(
        self, capsys: pytest.CaptureFixture[str]
    ) -> None:
        show, log = commands._make_reporters(interactive=True)
        show("downloading", 40, 100)
        log("Extracting 1 of 2: a.zip.")
        show("downloading", 100, 100)
        err = capsys.readouterr().err
        assert err == (
            "\rDownloading: 40% (0.0 of 0.0 MB)\nExtracting 1 of 2: a.zip.\n"
            "\rDownloading: 100% (0.0 of 0.0 MB)\n"
        )

    def test_extraction_reports_print_nothing(self, capsys: pytest.CaptureFixture[str]) -> None:
        for interactive in (True, False):
            show, _ = commands._make_reporters(interactive=interactive)
            show("extracting", 50, 100)
            show("finishing", 0, 0)
        assert capsys.readouterr().err == ""

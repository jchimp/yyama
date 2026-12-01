"""Tests of the commands `search`, `repo` and `pull` with a fake hub."""

import json
import threading
from collections.abc import Callable

import pytest

from tests.hf.fake_hub import FakeHub, real_search, real_tree
from tests.support import CliResult
from yyama.core.paths import Paths
from yyama.files.records import list_models
from yyama.hf import client as client_module
from yyama.hf import commands
from yyama.hf.model import PullCancelledError, RepoFile
from yyama.hf.pull import PullResult

type Cli = Callable[..., CliResult]

REPO = "user/Smol-GGUF"


@pytest.fixture
def hub(monkeypatch: pytest.MonkeyPatch) -> FakeHub:
    fake = FakeHub()
    fake.hits = real_search()
    fake.add_repo(REPO, [RepoFile("Smol-Q4_K_M.gguf", 4000), RepoFile("mmproj-F16.gguf", 2000)])
    monkeypatch.setattr(commands, "make_client", lambda: fake)
    return fake


def test_search_prints_a_table_and_a_hint(hub: FakeHub, cli: Cli) -> None:
    result = cli("search", "smollm2")

    assert result.exit_code == 0
    assert "bartowski/SmolLM2-135M-Instruct-GGUF" in result.stdout
    assert "128559" in result.stdout
    assert "2024-10-31" in result.stdout
    assert "yyama repo <repo>" in result.stderr
    assert hub.searches == [("smollm2", 20)]


def test_search_json_has_only_json_and_takes_a_limit(hub: FakeHub, cli: Cli) -> None:
    result = cli("search", "smollm2", "--limit", "2", "--json")

    rows = json.loads(result.stdout)
    assert [r["repo"] for r in rows] == [
        "bartowski/SmolLM2-135M-Instruct-GGUF",
        "dcostenco/smollm2-360m-aac-watch",
    ]
    assert rows[0]["downloads"] == 128559
    assert rows[0]["likes"] == 24
    assert rows[0]["gated"] is False
    assert rows[0]["last_modified"].startswith("2024-10-31")
    assert hub.searches == [("smollm2", 2)]


def test_search_with_no_result_says_so_and_a_bad_limit_is_an_error(hub: FakeHub, cli: Cli) -> None:
    hub.hits = []

    empty = cli("search", "zzz")
    too_big = cli("search", "zzz", "--limit", "101")

    assert "No GGUF repository on Hugging Face matches 'zzz'." in empty.stdout
    assert too_big.exit_code == 1
    assert "from 1 to 100" in too_big.stderr


def test_repo_lists_quantizations_parts_and_projectors(hub: FakeHub, cli: Cli) -> None:
    name, files = real_tree("GEMMA3_UNSLOTH")
    hub.add_repo(name, files)

    result = cli("repo", name)

    assert result.exit_code == 0
    assert "gemma-3-4b-it-Q4_K_M.gguf" in result.stdout
    assert "UD-Q4_K_XL" in result.stdout
    assert "projector, pulled with a model" in result.stdout
    assert f"yyama pull {name}:<QUANT>" in result.stderr


def test_repo_shows_split_parts_as_one_entry(hub: FakeHub, cli: Cli) -> None:
    name, files = real_tree("LLAMA31_70B_BARTOWSKI")
    hub.add_repo(name, files)

    result = cli("repo", name, "--json")

    rows = json.loads(result.stdout)
    q8 = next(r for r in rows if r["quant"] == "Q8_0")
    assert q8["part_count"] == 2
    assert [p["path"] for p in q8["parts"]] == [
        "Meta-Llama-3.1-70B-Instruct-Q8_0/Meta-Llama-3.1-70B-Instruct-Q8_0-00001-of-00002.gguf",
        "Meta-Llama-3.1-70B-Instruct-Q8_0/Meta-Llama-3.1-70B-Instruct-Q8_0-00002-of-00002.gguf",
    ]
    assert q8["size_bytes"] == 39808940800 + 35166113792
    assert q8["mmproj"] is False


def test_repo_table_names_the_parts(hub: FakeHub, cli: Cli) -> None:
    name, files = real_tree("LLAMA31_70B_BARTOWSKI")
    hub.add_repo(name, files)

    assert "2 parts" in cli("repo", name).stdout


def test_repo_refuses_a_quantization_and_reports_a_repository_without_files(
    hub: FakeHub, cli: Cli
) -> None:
    hub.add_repo("user/none", [RepoFile("README.md", 1)])

    quant = cli("repo", f"{REPO}:Q4_K_M")
    none = cli("repo", "user/none")

    assert quant.exit_code == 1
    assert "no quantization" in quant.stderr
    assert "user/none has no GGUF file." in none.stdout


def test_pull_downloads_registers_and_prints_the_result(
    hub: FakeHub, cli: Cli, paths: Paths
) -> None:
    result = cli("pull", f"{REPO}:Q4_K_M", "--alias", "smol")

    assert result.exit_code == 0
    assert "Pulled 'smol'" in result.stdout
    assert "Projector: 'smol-mmproj-f16'" in result.stdout
    # No terminal in the test, so the progress is printed as lines.
    assert "Downloading mmproj-F16.gguf [1/2]: 100%" in result.stderr
    assert "Downloading Smol-Q4_K_M.gguf [2/2]: 0%" in result.stderr
    assert [e.model.alias for e in list_models(paths)] == ["smol", "smol-mmproj-f16"]


def test_pull_with_no_mmproj_and_the_second_pull_says_nothing_was_downloaded(
    hub: FakeHub, cli: Cli
) -> None:
    first = cli("pull", f"{REPO}:Q4_K_M", "--no-mmproj")
    second = cli("pull", f"{REPO}:Q4_K_M", "--no-mmproj")

    assert "Projector" not in first.stdout
    assert "is present and complete" in second.stdout
    assert "Nothing was downloaded." in second.stdout


def test_pull_without_a_quantization_names_the_choices_and_exits_with_an_error(
    hub: FakeHub, cli: Cli
) -> None:
    hub.add_repo("user/two", [RepoFile("a-Q4_0.gguf", 10), RepoFile("a-Q8_0.gguf", 10)])

    result = cli("pull", "user/two")

    assert result.exit_code == 1
    assert "user/two has 2 models." in result.stderr
    assert "yyama pull user/two:Q8_0" in result.stderr
    assert hub.downloads == []


def test_a_cancel_says_that_the_partial_file_is_kept(hub: FakeHub, cli: Cli, paths: Paths) -> None:
    hub.cancel_at_call = 2

    result = cli("pull", f"{REPO}:Q4_K_M", "--no-mmproj")

    assert result.exit_code == 1
    assert "Cancelled. The partial download is kept and no model was added." in result.stderr
    assert "Run the same command again to continue." in result.stderr
    assert list_models(paths) == []
    assert len(list((paths.models_dir / "user" / "Smol-GGUF").glob("*.incomplete"))) == 1


def test_a_second_pull_after_a_cancel_says_that_it_continued(hub: FakeHub, cli: Cli) -> None:
    hub.cancel_at_call = 2
    cli("pull", f"{REPO}:Q4_K_M", "--no-mmproj")
    hub.cancel_at_call = None

    result = cli("pull", f"{REPO}:Q4_K_M", "--no-mmproj")

    assert result.exit_code == 0
    assert "Continued a partial download at 1000 B." in result.stderr


def test_ctrl_c_sets_the_cancel_event_and_waits_for_the_download(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    started = threading.Event()
    seen_cancel: list[bool] = []

    def work(cancel: threading.Event) -> PullResult:
        started.set()
        cancel.wait(5)
        seen_cancel.append(cancel.is_set())
        raise PullCancelledError

    real_join = threading.Thread.join
    interrupted: list[bool] = []

    def join(self: threading.Thread, timeout: float | None = None) -> None:
        # The first wait of the main loop is interrupted, as Ctrl+C does.
        if self.name == "yyama-pull" and not interrupted:
            interrupted.append(True)
            started.wait(5)
            raise KeyboardInterrupt
        real_join(self, timeout)

    monkeypatch.setattr(threading.Thread, "join", join)

    with pytest.raises(PullCancelledError):
        commands._run_until_interrupted(work)  # pyright: ignore[reportPrivateUsage]

    assert seen_cancel == [True]


def test_the_search_command_makes_a_client_with_the_token_from_the_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[str | None] = []

    class Spy:
        def __init__(self, token: str | None) -> None:
            seen.append(token)

    monkeypatch.setattr(client_module, "HfHubClient", Spy)
    monkeypatch.setenv("HF_TOKEN", "hf_from_env")

    commands.make_client()

    assert seen == ["hf_from_env"]

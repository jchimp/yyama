import threading

import pytest
from textual.widgets import Input

from tests.tui.conftest import RunTui, wait_until
from tests.tui.fakes import FakeServices
from yyama.core.errors import YyamaError
from yyama.hf.pull import PullResult
from yyama.installer.install import InstallResult
from yyama.tui.app import YyamaApp
from yyama.tui.services.hub import PullRequest
from yyama.tui.services.installs import InstallRequest
from yyama.tui.transfers import (
    ActiveTransfer,
    TransferCancelledError,
    TransferContext,
    TransferJob,
    TransferOutcome,
    TransferProgress,
    describe_transfer,
    format_eta,
)
from yyama.tui.widgets.glyphs import ASCII, UNICODE
from yyama.tui.widgets.transfer_bar import TransferBar, progress_bar_text, transfer_message


def pull_job(fakes: FakeServices) -> TransferJob[PullResult]:
    return TransferJob(
        kind="pull",
        label="smol",
        title="Pull of 'smol'",
        run=lambda context: fakes.hub.pull(PullRequest("user/repo:Q4_K_M"), context),
        describe_success=lambda result: f"Pulled {result.model.alias}.",
        cancel_note="The partial file is kept.",
    )


def install_job(fakes: FakeServices) -> TransferJob[InstallResult]:
    return TransferJob(
        kind="install",
        label="b1",
        title="Install of b1",
        run=lambda context: fakes.installs.install(InstallRequest(tag="b1"), context),
        describe_success=lambda result: f"Installed {result.install.id}.",
        cancel_note="Nothing was installed.",
    )


def record_outcomes(app: YyamaApp) -> list[TransferOutcome]:
    outcomes: list[TransferOutcome] = []
    app.transfers.finished.subscribe(app, outcomes.append)
    return outcomes


def bar_text(app: YyamaApp, kind: str) -> str:
    return str(app.screen.query_one(f"#transfer-{kind}").render())


async def test_a_pull_shows_on_every_tab_as_a_spinner_and_a_message(
    run_tui: RunTui, fakes: FakeServices
) -> None:
    async with run_tui() as (app, pilot):
        outcomes = record_outcomes(app)
        await pilot.press("2")
        app.transfers.start(pull_job(fakes))
        await wait_until(pilot, lambda: "Downloading smol..." in bar_text(app, "pull"))

        # Another tab: its own bar shows the same transfer, and no progress numbers.
        await pilot.press("3")
        await wait_until(pilot, lambda: "Downloading smol..." in bar_text(app, "pull"))
        assert "%" not in bar_text(app, "pull")
        assert bar_text(app, "pull")[0] in UNICODE.spinner + ASCII.spinner
        assert not app.screen.query_one(TransferBar).has_class("-idle")
        assert not app.screen.query_one("#transfer-install").display

        # The spinner turns.
        first = bar_text(app, "pull")[0]
        await wait_until(pilot, lambda: bar_text(app, "pull")[0] != first)

        app.transfers.cancel("pull")
        await wait_until(pilot, lambda: bool(outcomes))
        assert outcomes[0].status == "cancelled"
        assert app.transfers.active("pull") is None
        assert app.screen.query_one(TransferBar).has_class("-idle")


def test_transfer_message() -> None:
    running = ActiveTransfer("install", "b1-cuda", "t", 0.0, phase="extracting")
    assert transfer_message(running) == "Downloading b1-cuda..."
    cancelling = ActiveTransfer("pull", "smol", "t", 0.0, cancelling=True)
    assert transfer_message(cancelling) == "Cancelling smol..."


async def test_ctrl_x_cancels_the_transfer(run_tui: RunTui, fakes: FakeServices) -> None:
    async with run_tui() as (app, pilot):
        outcomes = record_outcomes(app)
        app.transfers.start(install_job(fakes))
        await wait_until(pilot, fakes.installs.started.is_set)
        await pilot.press("ctrl+x")
        await wait_until(pilot, lambda: bool(outcomes))
        assert outcomes[0].status == "cancelled"


async def test_the_cancel_key_shows_only_while_a_transfer_runs(
    run_tui: RunTui, fakes: FakeServices
) -> None:
    async with run_tui() as (app, pilot):
        assert "ctrl+x" not in app.screen.active_bindings
        app.transfers.start(pull_job(fakes))
        await wait_until(pilot, lambda: "ctrl+x" in app.screen.active_bindings)


async def test_one_transfer_of_a_kind_at_a_time(run_tui: RunTui, fakes: FakeServices) -> None:
    async with run_tui() as (app, pilot):
        app.transfers.start(pull_job(fakes))
        with pytest.raises(YyamaError, match="One pull at a time"):
            app.transfers.start(pull_job(fakes))
        # Another kind can run at the same time.
        app.transfers.start(install_job(fakes))
        await wait_until(pilot, lambda: len(app.transfers.all_active()) == 2)
        assert app.transfers.busy


async def test_a_transfer_that_ends_well_reports_its_message(
    run_tui: RunTui, fakes: FakeServices
) -> None:
    async with run_tui() as (app, pilot):
        outcomes = record_outcomes(app)
        fakes.installs.error = YyamaError("The release b1 has no CUDA build.", "Use --backend.")
        app.transfers.start(install_job(fakes))
        await wait_until(pilot, fakes.installs.started.is_set)
        fakes.installs.release.set()
        await wait_until(pilot, lambda: bool(outcomes))
        assert outcomes[0] == TransferOutcome(
            "install",
            "failed",
            "Install of b1",
            "The release b1 has no CUDA build.",
            "Use --backend.",
        )


async def test_a_bug_in_a_job_is_shown_as_a_failure(run_tui: RunTui) -> None:
    def broken(context: TransferContext) -> str:
        raise ValueError("bad data")

    async with run_tui() as (app, pilot):
        outcomes = record_outcomes(app)
        app.transfers.start(TransferJob("pull", "x", "Pull of 'x'", broken, str, ""))
        await wait_until(pilot, lambda: bool(outcomes))
        assert outcomes[0].status == "failed"
        assert outcomes[0].message == "ValueError: bad data"


async def test_a_successful_job_gives_its_success_text(run_tui: RunTui) -> None:
    async with run_tui() as (app, pilot):
        outcomes = record_outcomes(app)
        app.transfers.start(TransferJob("pull", "x", "Pull of 'x'", lambda _: 3, str, ""))
        await wait_until(pilot, lambda: bool(outcomes))
        assert outcomes[0].status == "done"
        assert outcomes[0].message == "3"


async def test_quit_cancels_a_transfer_that_runs(run_tui: RunTui, fakes: FakeServices) -> None:
    started = threading.Event()
    cancel_seen = threading.Event()

    def job(context: TransferContext) -> str:
        started.set()
        context.cancel.wait(5)
        cancel_seen.set()
        return "late"

    async with run_tui() as (app, pilot):
        app.transfers.start(TransferJob("pull", "x", "Pull of 'x'", job, str, ""))
        # A quit before the job thread starts cancels a job that never runs, and then nothing
        # sets `cancel_seen`. The test is about a transfer that runs.
        await wait_until(pilot, started.is_set)
        await pilot.press("q")
    assert cancel_seen.wait(5)


def test_check_cancel_raises_after_a_cancel() -> None:
    cancel = threading.Event()
    context = TransferContext(cancel, lambda _: None, lambda _: None)
    context.check_cancel()
    cancel.set()
    with pytest.raises(TransferCancelledError):
        context.check_cancel()


def test_progress_fraction() -> None:
    assert TransferProgress(50, 200).fraction == 0.25
    assert TransferProgress(5, 0).fraction is None
    assert TransferProgress(300, 200).fraction == 1.0


@pytest.mark.parametrize(
    ("seconds", "text"), [(0, "0:00"), (12.4, "0:12"), (75, "1:15"), (3725, "1:02:05")]
)
def test_format_eta(seconds: float, text: str) -> None:
    assert format_eta(seconds) == text


def test_describe_transfer_states() -> None:
    base = ActiveTransfer("pull", "smol", "Pull of 'smol'", 0.0)
    assert describe_transfer(base) == "Pull smol: starting"
    progress = TransferProgress(1024**2, 4 * 1024**2, "a.gguf", 2, 3)
    running = ActiveTransfer(
        "pull", "smol", "t", 0.0, progress=progress, bytes_per_second=1024**2, eta_seconds=3
    )
    assert describe_transfer(running) == (
        "Pull smol  file 2/3  25%  1.00 MiB / 4.00 MiB  1.00 MiB/s  ETA 0:03"
    )
    phase = ActiveTransfer("install", "b1", "t", 0.0, phase="extracting")
    assert describe_transfer(phase) == "Install b1: extracting"
    cancelling = ActiveTransfer("install", "b1", "t", 0.0, cancelling=True, phase="extracting")
    assert describe_transfer(cancelling) == "Install b1: cancelling"


def test_progress_bar_text() -> None:
    assert progress_bar_text(0.5, 10, ASCII) == "#####-----"
    assert progress_bar_text(None, 4, ASCII) == "----"
    assert progress_bar_text(1.0, 3, ASCII) == "###"


@pytest.mark.parametrize(("tab", "field"), [("2", "#search"), ("6", "#field-models_dir")])
async def test_ctrl_x_cancels_the_transfer_while_a_text_field_has_the_focus(
    run_tui: RunTui, fakes: FakeServices, tab: str, field: str
) -> None:
    # `Input` binds Ctrl+X to cut, and selects its text when it gets the focus. The app
    # binding goes first while a transfer runs, and the text stays.
    async with run_tui(size=(80, 24)) as (app, pilot):
        outcomes = record_outcomes(app)
        await pilot.press(tab)
        text_field = app.screen.query_one(field, Input)
        text_field.focus()
        await wait_until(pilot, lambda: app.focused is text_field)
        text_field.value = "abc"
        text_field.select_all()
        app.transfers.start(install_job(fakes))
        await wait_until(pilot, fakes.installs.started.is_set)
        await wait_until(pilot, lambda: "ctrl+x" in app.screen.active_bindings)
        await pilot.press("ctrl+x")
        await wait_until(pilot, lambda: bool(outcomes))
        assert outcomes[0].status == "cancelled"
        assert text_field.value == "abc"


async def test_ctrl_x_cuts_in_a_text_field_while_no_transfer_runs(run_tui: RunTui) -> None:
    async with run_tui(size=(80, 24)) as (app, pilot):
        await pilot.press("2")
        search = app.screen.query_one("#search", Input)
        search.focus()
        await wait_until(pilot, lambda: app.focused is search)
        search.value = "abc"
        search.select_all()
        await wait_until(pilot, lambda: search.selected_text == "abc")
        await pilot.press("ctrl+x")
        await wait_until(pilot, lambda: search.value == "")

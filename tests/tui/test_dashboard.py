"""The Dashboard screen, run headless with the fake services."""

from datetime import UTC, datetime
from pathlib import Path

import pytest
from textual.pilot import Pilot
from textual.widgets import Log, Static

from tests.tui.conftest import RunTui, wait_until
from tests.tui.fakes import FakeServices
from tests.tui.fakes.servers import make_external, make_managed, make_stats
from yyama.core.errors import YyamaError
from yyama.core.schemas import Install, ModelFile, Profile
from yyama.files.records import ModelEntry
from yyama.metrics.types import GpuSample, HardwareSample
from yyama.tui.app import YyamaApp
from yyama.tui.screens.dashboard import (
    LARGE_LOG,
    LAYOUT_CLASSES,
    DashboardScreen,
    StartProfileTask,
)
from yyama.tui.screens.dashboard_widgets import (
    ConnectionDialog,
    GpuGroup,
    HardwarePanel,
    ProfilePicker,
    ServerTable,
    StartFailedDialog,
)
from yyama.tui.services.servers import ServerList, StartOutcome, StopResult
from yyama.tui.widgets.dialogs import ConfirmDialog
from yyama.tui.widgets.line_chart import LineChart
from yyama.tui.widgets.sparkline_panel import SparklinePanel

GIB = 1024**3


@pytest.fixture(autouse=True)
def fast_samples(monkeypatch: pytest.MonkeyPatch) -> None:
    """Sample every 20 ms, so that a test sees many samples in little time."""
    monkeypatch.setattr(DashboardScreen, "SAMPLE_SECONDS", 0.02)
    monkeypatch.setattr(DashboardScreen, "LOG_RETRY_SECONDS", 0.02)


def dashboard(app: YyamaApp) -> DashboardScreen:
    """The Dashboard screen, also while another tab is open."""
    screen = app._screen_stacks["dashboard"][0]  # pyright: ignore[reportPrivateUsage]
    assert isinstance(screen, DashboardScreen)
    return screen


def notices(app: YyamaApp) -> list[str]:
    return [str(notice.message) for notice in app._notifications]  # pyright: ignore[reportPrivateUsage]


def table(app: YyamaApp) -> ServerTable:
    return dashboard(app).query_one(ServerTable)


def cell_texts(app: YyamaApp, key: str) -> list[str]:
    cells = table(app).row_cells(key)
    assert cells is not None, f"no row {key}"
    return [cell.plain for cell in cells]


def static_text(app: YyamaApp, selector: str) -> str:
    return str(dashboard(app).query_one(selector, Static).render())


def card(app: YyamaApp, card_id: str) -> SparklinePanel:
    return dashboard(app).query_one(f"#{card_id}", SparklinePanel)


def profiles(*names: str) -> list[Profile]:
    return [Profile(name=name, model=f"{name}-model") for name in names]


def one_gpu() -> HardwareSample:
    gpu = GpuSample(0, "NVIDIA GeForce RTX 3090", 87.0, 18 * GIB, 24 * GIB, 71.0, 350.0, {})
    return HardwareSample(1.0, 23.0, 13 * GIB, 32 * GIB, None, (gpu,))


def ready_machine(fakes: FakeServices) -> None:
    """An install, a model file and the profiles `smol` and `fast`; `smol` runs."""
    fakes.installs.installs = [Install.model_construct(id="b1-cpu")]
    fakes.files.entries = [_entry()]
    fakes.profiles.profiles = profiles("smol", "fast")
    fakes.servers.servers = ServerList([make_managed("smol", 8161)], [], [])
    fakes.servers.stats = [make_stats("smol", port=8161)]
    fakes.servers.hardware = one_gpu()
    fakes.servers.logs = {"smol": ["smol line 1", "smol line 2"], "fast": ["fast line 1"]}


def _entry() -> ModelEntry:
    # A complete record: a test that opens the Files tab makes that screen read every field.
    model = ModelFile(
        alias="smol-model",
        file="smol.gguf",
        size_bytes=1024,
        added_at=datetime(2026, 11, 30, tzinfo=UTC),
    )
    return ModelEntry(model, Path("smol.gguf"), "ok")


async def test_the_list_shows_running_first_then_profiles_then_external(
    run_tui: RunTui, fakes: FakeServices
) -> None:
    ready_machine(fakes)
    fakes.servers.servers = ServerList(
        [make_managed("smol", 8161)], [make_external(4412, 9000)], []
    )
    async with run_tui() as (app, pilot):
        await wait_until(pilot, lambda: len(table(app).keys) == 3)
        assert table(app).keys == ["p:smol", "p:fast", "x:4412"]
        await wait_until(pilot, lambda: cell_texts(app, "p:smol")[4] == "42.0")
        smol = cell_texts(app, "p:smol")
        assert smol[:4] == ["● ready", "smol", "8161", "smol"]
        assert smol[5].startswith("1m ")
        assert cell_texts(app, "p:fast")[:2] == ["○ stopped", "fast"]
        assert cell_texts(app, "x:4412")[:3] == ["◌ external", "pid 4412", "9000"]


async def test_a_loading_server_and_a_server_that_does_not_answer(
    run_tui: RunTui, fakes: FakeServices
) -> None:
    ready_machine(fakes)
    fakes.servers.servers = ServerList(
        [make_managed("smol", 8161), make_managed("fast", 8162, pid=4001, state="not responding")],
        [],
        [],
    )
    fakes.servers.stats = [
        make_stats("smol", port=8161, reason="loading", generated=None),
        make_stats("fast", port=8162, pid=4001, reason="no answer", generated=None),
    ]
    async with run_tui() as (app, pilot):
        await wait_until(pilot, lambda: cell_texts(app, "p:smol")[0] == "● loading")
        assert cell_texts(app, "p:fast")[0] == "✗ no answer"
        assert cell_texts(app, "p:fast")[4] == "n/a"


async def test_the_selection_drives_the_chart_and_the_log(
    run_tui: RunTui, fakes: FakeServices
) -> None:
    ready_machine(fakes)
    fakes.servers.servers = ServerList(
        [make_managed("fast", 8162, pid=4001), make_managed("smol", 8161)], [], []
    )
    fakes.servers.stats = [
        make_stats("fast", port=8162, pid=4001, generated=10.0),
        make_stats("smol", port=8161, generated=99.0),
    ]
    async with run_tui() as (app, pilot):
        chart = dashboard(app).query_one("#tokens", LineChart)
        await wait_until(pilot, lambda: bool(chart.series) and bool(chart.series[0].values))
        assert chart.series[0].values[-1] == 10.0
        await wait_until(pilot, lambda: [name for name, _ in fakes.servers.follows] == ["fast"])
        log = dashboard(app).query_one("#log", Log)
        await wait_until(pilot, lambda: "fast line 1" in log.lines)

        await pilot.press("down")
        await wait_until(pilot, lambda: chart.series[0].values[-1] == 99.0)
        assert "smol" in str(dashboard(app).query_one("#tokens-panel").border_title)
        await wait_until(pilot, lambda: "smol line 2" in log.lines)
        assert "fast line 1" not in log.lines
        # The follow of the row before ended when the selection changed.
        assert fakes.servers.follows[0][1].is_set()
        assert not fakes.servers.follows[-1][1].is_set()


async def test_start_waits_with_loading_then_reports_ready(
    run_tui: RunTui, fakes: FakeServices
) -> None:
    ready_machine(fakes)
    fakes.servers.hold_start = True
    async with run_tui() as (app, pilot):
        await wait_until(pilot, lambda: "p:fast" in table(app).keys)
        table(app).select_key("p:fast")
        await pilot.pause()
        await pilot.press("s")
        await wait_until(pilot, lambda: fakes.servers.called("start") == ["fast"])
        await wait_until(pilot, lambda: cell_texts(app, "p:fast")[0] == "● loading")
        assert cell_texts(app, "p:fast")[5].endswith("s")
        fakes.servers.release_start.set()
        await wait_until(pilot, lambda: "fast" not in dashboard(app)._pending)  # pyright: ignore[reportPrivateUsage]
        # A notification reaches the app as a message, a moment after the call.
        await wait_until(
            pilot,
            lambda: any("'fast' is ready at http://127.0.0.1:8080/v1" in t for t in notices(app)),
        )


async def test_a_start_that_exits_shows_the_last_log_lines(
    run_tui: RunTui, fakes: FakeServices
) -> None:
    ready_machine(fakes)
    fakes.servers.start_outcome = StartOutcome(
        "exited", "", exit_code=1, log_tail=("error: model is broken", "exiting")
    )
    async with run_tui() as (app, pilot):
        await wait_until(pilot, lambda: "p:fast" in table(app).keys)
        table(app).select_key("p:fast")
        await pilot.pause()
        await pilot.press("s")
        await wait_until(pilot, lambda: isinstance(app.screen, StartFailedDialog))
        text = "\n".join(str(widget.render()) for widget in app.screen.query(Static))
        assert "'fast' stopped before it was ready (exit code 1)." in text
        assert "error: model is broken" in text
        await pilot.press("escape")
        await wait_until(pilot, lambda: cell_texts(app, "p:fast")[0] == "✗ failed")


async def test_a_start_error_shows_the_message_and_hint(
    run_tui: RunTui, fakes: FakeServices
) -> None:
    ready_machine(fakes)
    fakes.servers.start_error = YyamaError("The port 8162 is in use.", "Give another port.")
    async with run_tui() as (app, pilot):
        await wait_until(pilot, lambda: "p:fast" in table(app).keys)
        table(app).select_key("p:fast")
        await pilot.pause()
        await pilot.press("s")
        await wait_until(pilot, lambda: isinstance(app.screen, StartFailedDialog))
        text = "\n".join(str(widget.render()) for widget in app.screen.query(Static))
        assert "The port 8162 is in use." in text
        assert "Give another port." in text
        # l in the dialog opens the large log of that profile.
        await pilot.press("l")
        await wait_until(pilot, lambda: dashboard(app).has_class(LARGE_LOG))


async def test_stop_of_a_loading_server_ends_the_wait_without_a_failure(
    run_tui: RunTui, fakes: FakeServices
) -> None:
    ready_machine(fakes)
    fakes.servers.hold_start = True
    fakes.servers.stop_result = StopResult("fast", 4001, "stopped", False, "")
    async with run_tui() as (app, pilot):
        await wait_until(pilot, lambda: "p:fast" in table(app).keys)
        table(app).select_key("p:fast")
        await pilot.pause()
        await pilot.press("s")
        await wait_until(pilot, lambda: len(fakes.servers.start_cancels) == 1)
        await wait_until(pilot, lambda: cell_texts(app, "p:fast")[0] == "● loading")
        await pilot.press("x")
        await wait_until(pilot, lambda: fakes.servers.called("stop") == ["fast"])
        assert fakes.servers.start_cancels[0].is_set()
        await wait_until(pilot, lambda: "fast" not in dashboard(app)._pending)  # pyright: ignore[reportPrivateUsage]
        await pilot.pause(0.05)
        assert not isinstance(app.screen, StartFailedDialog)
        assert cell_texts(app, "p:fast")[0] == "○ stopped"


async def test_quit_ends_the_wait_and_the_follow_and_stops_no_server(
    run_tui: RunTui, fakes: FakeServices
) -> None:
    ready_machine(fakes)
    fakes.servers.hold_start = True
    async with run_tui() as (app, pilot):
        await wait_until(pilot, lambda: "p:fast" in table(app).keys)
        app.navigation.go("dashboard", StartProfileTask("fast"))
        await wait_until(pilot, lambda: len(fakes.servers.start_cancels) == 1)
        await wait_until(pilot, lambda: bool(fakes.servers.follows))
        await pilot.press("q")
        await pilot.pause()
    assert fakes.servers.start_cancels[0].is_set()
    assert all(cancel.is_set() for _, cancel in fakes.servers.follows)
    assert fakes.servers.called("stop") == []
    assert fakes.servers.closed


async def test_stop_of_a_managed_server_asks_nothing(run_tui: RunTui, fakes: FakeServices) -> None:
    ready_machine(fakes)
    fakes.servers.stop_result = StopResult("smol", 4000, "stopped", False, "")
    async with run_tui() as (app, pilot):
        await wait_until(pilot, lambda: table(app).keys[:1] == ["p:smol"])
        await wait_until(pilot, lambda: dashboard(app).check_action("stop", ()) is True)
        await pilot.press("x")
        await wait_until(pilot, lambda: fakes.servers.called("stop") == ["smol"])
        assert not isinstance(app.screen, ConfirmDialog)


async def test_stop_of_an_external_server_asks_and_respects_no(
    run_tui: RunTui, fakes: FakeServices
) -> None:
    ready_machine(fakes)
    fakes.servers.servers = ServerList([], [make_external(4412, 9000)], [])
    fakes.servers.stats = []
    async with run_tui() as (app, pilot):
        await wait_until(pilot, lambda: "x:4412" in table(app).keys)
        table(app).select_key("x:4412")
        await pilot.pause()
        await pilot.press("x")
        await wait_until(pilot, lambda: isinstance(app.screen, ConfirmDialog))
        await pilot.press("n")
        await pilot.pause(0.05)
        assert fakes.servers.called("stop_external") == []
        await pilot.press("x")
        await wait_until(pilot, lambda: isinstance(app.screen, ConfirmDialog))
        await pilot.press("y")
        await wait_until(pilot, lambda: fakes.servers.called("stop_external") == [4412])
        assert fakes.servers.called("stop") == []


async def test_start_profile_task_from_the_profiles_tab(
    run_tui: RunTui, fakes: FakeServices
) -> None:
    ready_machine(fakes)
    async with run_tui() as (app, pilot):
        await pilot.press("4")
        app.navigation.go("dashboard", StartProfileTask("fast"))
        await wait_until(pilot, lambda: fakes.servers.called("start") == ["fast"])
        assert app.current_mode == "dashboard"
        assert dashboard(app)._selected_key == "p:fast"  # pyright: ignore[reportPrivateUsage]


async def test_the_picker_starts_another_profile_or_replaces_the_server(
    run_tui: RunTui, fakes: FakeServices
) -> None:
    ready_machine(fakes)
    fakes.servers.stop_result = StopResult("smol", 4000, "stopped", False, "")
    async with run_tui() as (app, pilot):
        await wait_until(pilot, lambda: table(app).keys == ["p:smol", "p:fast"])
        await pilot.press("p")
        await wait_until(pilot, lambda: isinstance(app.screen, ProfilePicker))
        await pilot.press("enter")
        await wait_until(pilot, lambda: fakes.servers.called("start") == ["fast"])
        assert fakes.servers.called("stop") == []

        table(app).select_key("p:smol")
        await pilot.pause()
        await pilot.press("p")
        await wait_until(pilot, lambda: isinstance(app.screen, ProfilePicker))
        await pilot.press("r")
        await wait_until(pilot, lambda: fakes.servers.called("stop") == ["smol"])
        await wait_until(pilot, lambda: fakes.servers.called("start") == ["fast", "fast"])


async def test_the_checklist_names_each_missing_step_and_its_tab(
    run_tui: RunTui, fakes: FakeServices
) -> None:
    async with run_tui() as (app, pilot):
        await wait_until(pilot, lambda: "Install llama.cpp" in static_text(app, "#tokens-empty"))
        text = static_text(app, "#tokens-empty")
        assert "✗ Install llama.cpp: tab llama.cpp (key 5)." in text
        assert "✗ Download a model: tab Hugging Face (key 2)." in text
        assert "✗ Make a profile: tab Profiles (key 4)." in text


async def test_the_checklist_marks_done_steps_and_goes_when_all_exist(
    run_tui: RunTui, fakes: FakeServices
) -> None:
    fakes.installs.installs = [Install.model_construct(id="b1-cpu")]
    async with run_tui() as (app, pilot):
        await wait_until(
            pilot, lambda: "✓ llama.cpp is installed." in static_text(app, "#tokens-empty")
        )
        fakes.files.entries = [_entry()]
        fakes.profiles.profiles = profiles("fast")
        # A return to the tab reads what a start needs again.
        # Through the navigation, not the keys: a key can reach a field of the other tab.
        app.navigation.go("files")
        await wait_until(pilot, lambda: app.current_mode == "files")
        app.navigation.go("dashboard")
        await wait_until(pilot, lambda: app.current_mode == "dashboard")
        await wait_until(pilot, lambda: "No server is running" in static_text(app, "#tokens-empty"))
        assert "✗" not in static_text(app, "#tokens-empty")


async def test_missing_values_show_n_a_and_no_gpu_is_one_line(
    run_tui: RunTui, fakes: FakeServices
) -> None:
    ready_machine(fakes)
    fakes.servers.hardware = HardwareSample(1.0, None, None, None, None, ())
    async with run_tui() as (app, pilot):
        panel = dashboard(app).query_one(HardwarePanel)
        await wait_until(pilot, lambda: "no NVIDIA GPU" in static_text(app, "#gpu-note"))
        assert panel.query_one("#cpu", SparklinePanel).value_text == "n/a"
        assert panel.query_one("#ram", SparklinePanel).value_text == "n/a"
        assert panel.gpu_groups == []
        assert str(panel.border_title) == "Hardware"
        # A card with no reading says so; it is not an error and not a zero.
        assert card(app, "card-watts").value_text == "n/a"
        assert card(app, "card-temp").value_text == "n/a"
        figures = static_text(app, "#figures")
        assert "VRAM n/a" in figures
        assert "http://127.0.0.1:8161/v1" in figures


async def test_each_gpu_has_its_group_with_its_values(run_tui: RunTui, fakes: FakeServices) -> None:
    ready_machine(fakes)
    second = GpuSample(1, "NVIDIA RTX A4000", None, 2 * GIB, 16 * GIB, 40.0, None, {})
    hardware = one_gpu()
    fakes.servers.hardware = HardwareSample(
        1.0, 23.0, 13 * GIB, 32 * GIB, None, (*hardware.gpus, second)
    )
    async with run_tui() as (app, pilot):
        panel = dashboard(app).query_one(HardwarePanel)
        await wait_until(pilot, lambda: len(panel.gpu_groups) == 2)
        await pilot.pause(0.05)
        first, other = panel.gpu_groups
        assert str(panel.border_title) == "Hardware: RTX 3090, RTX A4000"
        load = panel.query_one("#load", LineChart)
        assert [item.name for item in load.series] == ["CPU", "GPU 0", "GPU 1"]
        assert "GPU 0 87%" in load.legend_text()
        assert "GPU 1 n/a" in load.legend_text()
        assert other.query_one(".gpu-load", SparklinePanel).value_text == "n/a"
        assert first.query_one(".gpu-vram", SparklinePanel).value_text == "75% 18.0/24.0 GiB"
        assert panel.query_one("#ram", SparklinePanel).value_text == "41% 13.0/32.0 GiB"
        assert isinstance(first, GpuGroup)


async def test_the_cards_show_the_selected_server_and_all_gpus(
    run_tui: RunTui, fakes: FakeServices
) -> None:
    ready_machine(fakes)
    second = GpuSample(1, "NVIDIA RTX A4000", 10.0, 2 * GIB, 16 * GIB, 80.0, 50.0, {})
    hardware = one_gpu()
    fakes.servers.hardware = HardwareSample(
        1.0, 23.0, 13 * GIB, 32 * GIB, None, (*hardware.gpus, second)
    )
    async with run_tui() as (app, pilot):
        await wait_until(pilot, lambda: card(app, "card-gen").value_text == "42.0")
        assert card(app, "card-prompt").value_text == "120.0"
        # The power of both GPUs together, and the hotter of the two.
        assert card(app, "card-watts").value_text == "400 W"
        assert card(app, "card-temp").value_text == "80°C"
        assert str(card(app, "card-watts").border_title) == "GPU watts"
        # A stopped profile has no rates; the GPU cards do not depend on the selection.
        table(app).select_key("p:fast")
        await wait_until(pilot, lambda: card(app, "card-gen").value_text == "n/a")
        assert card(app, "card-prompt").value_text == "n/a"
        assert card(app, "card-watts").value_text == "400 W"


async def test_the_wide_layout_has_the_log_over_the_full_width_at_the_bottom(
    run_tui: RunTui, fakes: FakeServices
) -> None:
    ready_machine(fakes)
    async with run_tui(size=(120, 40)) as (app, pilot):
        screen = dashboard(app)
        await wait_until(pilot, lambda: table(app).keys[:1] == ["p:smol"])
        assert screen.has_class("-wide")
        body = screen.query_one("#dash").region
        servers = screen.query_one("#servers-panel").region
        cards = screen.query_one("#cards").region
        tokens = screen.query_one("#tokens-panel").region
        hardware = screen.query_one("#hardware-panel").region
        log = screen.query_one("#log-panel").region
        # Top band: the cards next to the servers, and as high.
        assert cards.x >= servers.right
        assert cards.height == servers.height
        # Middle band: the two charts side by side.
        assert tokens.y >= servers.bottom
        assert hardware.x >= tokens.right
        assert hardware.y == tokens.y
        # Bottom band: the log, as wide as the body, and smaller than the charts.
        assert log.y >= tokens.bottom
        assert log.width == body.width
        assert log.bottom == body.bottom
        assert tokens.height > log.height
        # The load chart has the CPU and the GPU load: their small charts are not shown.
        assert screen.query_one("#load").display
        assert not screen.query_one("#cpu").display
        assert not screen.query_one(".gpu-load").display


async def test_the_classic_layout_hides_the_four_extra_cards(
    run_tui: RunTui, fakes: FakeServices
) -> None:
    ready_machine(fakes)
    async with run_tui(size=(120, 40)) as (app, pilot):
        screen = dashboard(app)
        await wait_until(pilot, lambda: card(app, "card-gen").value_text == "42.0")
        assert not any(screen.has_class(name) for name in LAYOUT_CLASSES.values())
        shown = [item.id for item in screen.query(".card") if item.display]
        assert shown == ["card-gen", "card-prompt", "card-watts", "card-temp"]


async def test_the_log_layout_has_eight_cards_and_the_log_on_half_the_height(
    run_tui: RunTui, fakes: FakeServices
) -> None:
    ready_machine(fakes)
    second = GpuSample(1, "NVIDIA RTX A4000", 10.0, 2 * GIB, 16 * GIB, 80.0, 50.0, {})
    fakes.servers.hardware = HardwareSample(
        1.0, 23.0, 13 * GIB, 32 * GIB, None, (*one_gpu().gpus, second)
    )
    fakes.settings.stored_layout = "log"
    async with run_tui(size=(120, 40)) as (app, pilot):
        screen = dashboard(app)
        await wait_until(pilot, lambda: card(app, "card-gen").value_text == "42.0")
        assert screen.has_class("-layout-log")
        # Two rows of four cards, next to the servers.
        cards = [item for item in screen.query(".card") if item.display]
        assert len(cards) == 8
        assert len({item.region.y for item in cards[:4]}) == 1
        assert len({item.region.y for item in cards[4:]}) == 1
        assert cards[4].region.y == cards[0].region.bottom
        assert cards[0].region.x >= screen.query_one("#servers-panel").region.right
        assert card(app, "card-cpu").value_text == "23%"
        assert card(app, "card-ram").value_text == "41% 13.0/32.0 GiB"
        # The busier GPU, and the memory of both GPUs together.
        assert card(app, "card-gpu").value_text == "87%"
        assert card(app, "card-vram").value_text == "50% 20.0/40.0 GiB"
        assert str(card(app, "card-gpu").border_title) == "GPU load"
        # No line charts. The log has the full width and half of the height (one row more or
        # less when the height is odd).
        assert not screen.query_one("#charts").display
        body = screen.query_one("#dash").region
        top = screen.query_one("#top").region
        log = screen.query_one("#log-panel").region
        assert log.width == body.width
        assert log.bottom == body.bottom
        assert abs(log.height - top.height) <= 1
        assert screen.query_one("#servers-panel").region.height == top.height


async def test_the_charts_layout_has_eight_cards_and_no_log_panel(
    run_tui: RunTui, fakes: FakeServices
) -> None:
    ready_machine(fakes)
    fakes.settings.stored_layout = "charts"
    async with run_tui(size=(120, 40)) as (app, pilot):
        screen = dashboard(app)
        await wait_until(pilot, lambda: card(app, "card-gen").value_text == "42.0")
        assert screen.has_class("-layout-charts")
        assert len([item for item in screen.query(".card") if item.display]) == 8
        body = screen.query_one("#dash").region
        top = screen.query_one("#top").region
        charts = screen.query_one("#charts").region
        assert not screen.query_one("#log-panel").display
        assert charts.y == top.bottom
        assert charts.bottom == body.bottom
        # The cards have the RAM and the VRAM: the hardware panel shows the load chart only.
        assert screen.query_one("#load").display
        rows = list(screen.query("#hardware-panel .hw-row"))
        assert len(rows) == 2
        assert not any(row.display for row in rows)
        # The Log key still shows the log, on the whole body, and Escape goes back.
        await pilot.press("l")
        await pilot.pause()
        assert screen.has_class(LARGE_LOG)
        assert screen.query_one("#log-panel").display
        assert screen.query_one("#log-panel").region.height == body.height
        assert screen.check_action("next_layout", ()) is False
        await pilot.press("escape")
        await pilot.pause()
        assert not screen.query_one("#log-panel").display


async def test_the_layout_key_goes_to_the_next_layout_and_stores_it(
    run_tui: RunTui, fakes: FakeServices
) -> None:
    ready_machine(fakes)
    async with run_tui(size=(120, 40)) as (app, pilot):
        screen = dashboard(app)
        await wait_until(pilot, lambda: table(app).keys[:1] == ["p:smol"])
        await pilot.press("v")
        assert screen.has_class("-layout-log")
        await wait_until(pilot, lambda: fakes.settings.stored_layout == "log")
        await pilot.press("v")
        assert screen.has_class("-layout-charts")
        assert not screen.has_class("-layout-log")
        await wait_until(pilot, lambda: fakes.settings.stored_layout == "charts")
        await pilot.press("v")
        assert not any(screen.has_class(name) for name in LAYOUT_CLASSES.values())
        await wait_until(pilot, lambda: fakes.settings.stored_layout == "classic")
        # Three fast presses: the last choice is the one that is stored.
        await pilot.press("v", "v", "v")
        await wait_until(pilot, lambda: not screen._layout_saving)  # pyright: ignore[reportPrivateUsage]
        assert fakes.settings.stored_layout == "classic"
        assert notices(app) == []


async def test_a_layout_that_cannot_be_stored_is_an_error(
    run_tui: RunTui, fakes: FakeServices
) -> None:
    ready_machine(fakes)
    async with run_tui(size=(120, 40)) as (app, pilot):
        await wait_until(pilot, lambda: table(app).keys[:1] == ["p:smol"])
        fakes.settings.error = YyamaError("config.toml cannot be written.")
        await pilot.press("v")
        await wait_until(pilot, lambda: "config.toml cannot be written." in notices(app))
        # The screen keeps the choice; only the file does not have it.
        assert dashboard(app).has_class("-layout-log")


async def test_a_narrow_screen_stacks_in_every_layout(run_tui: RunTui, fakes: FakeServices) -> None:
    ready_machine(fakes)
    fakes.settings.stored_layout = "charts"
    async with run_tui(size=(80, 40)) as (app, pilot):
        screen = dashboard(app)
        await wait_until(pilot, lambda: card(app, "card-gen").value_text == "42.0")
        assert screen.has_class("-narrow")
        assert not any(screen.has_class(name) for name in LAYOUT_CLASSES.values())
        assert len([item for item in screen.query(".card") if item.display]) == 4
        assert screen.query_one("#log-panel").display
        # The key stores the next layout and says why nothing changed.
        await pilot.press("v")
        await wait_until(pilot, lambda: fakes.settings.stored_layout == "classic")
        assert any("Dashboard layout: classic." in text for text in notices(app))
        # The layout applies when the screen becomes wide.
        await pilot.press("v")
        await pilot.resize_terminal(120, 40)
        await pilot.pause()
        assert screen.has_class("-layout-log")


async def test_the_layout_of_the_settings_tab_applies_on_return(
    run_tui: RunTui, fakes: FakeServices
) -> None:
    ready_machine(fakes)
    async with run_tui(size=(120, 40)) as (app, pilot):
        screen = dashboard(app)
        await wait_until(pilot, lambda: table(app).keys[:1] == ["p:smol"])
        await pilot.press("3")
        fakes.settings.stored_layout = "charts"
        await pilot.press("1")
        await wait_until(pilot, lambda: screen.has_class("-layout-charts"))


async def test_the_card_titles_are_short_where_the_full_ones_do_not_fit(
    run_tui: RunTui, fakes: FakeServices
) -> None:
    ready_machine(fakes)
    async with run_tui(size=(100, 40)) as (app, pilot):
        await wait_until(pilot, lambda: card(app, "card-gen").value_text == "42.0")
        assert str(card(app, "card-watts").border_title) == "Watts"
        assert str(card(app, "card-temp").border_title) == "Temp"
        await pilot.resize_terminal(120, 40)
        await pilot.pause()
        assert str(card(app, "card-watts").border_title) == "GPU watts"


async def test_the_narrow_layout_stacks_and_hides_the_log_first(
    run_tui: RunTui, fakes: FakeServices
) -> None:
    ready_machine(fakes)
    async with run_tui(size=(80, 24)) as (app, pilot):
        screen = dashboard(app)
        await wait_until(pilot, lambda: table(app).keys[:1] == ["p:smol"])
        assert screen.has_class("-narrow")
        servers = screen.query_one("#servers-panel").region
        tokens = screen.query_one("#tokens-panel").region
        hardware = screen.query_one("#hardware-panel").region
        assert tokens.y >= servers.bottom
        assert hardware.x >= tokens.right
        assert hardware.bottom <= 23
        cards = screen.query_one("#cards").region
        assert servers.bottom <= cards.y
        assert cards.bottom <= tokens.y
        # No room for the load chart: the small charts of CPU and GPU load take its place.
        assert not screen.query_one("#load").display
        assert screen.query_one("#cpu").display
        assert screen.query_one(".gpu-load").display
        assert not screen.query_one("#log-panel").display
        # The log is still one key away.
        await pilot.press("l")
        await pilot.pause()
        assert screen.query_one("#log-panel").display
        assert screen.query_one("#log-panel").region.height > 10


async def test_the_large_log_follows_pauses_and_returns(
    run_tui: RunTui, fakes: FakeServices
) -> None:
    ready_machine(fakes)
    async with run_tui() as (app, pilot):
        screen = dashboard(app)
        await wait_until(pilot, lambda: table(app).keys[:1] == ["p:smol"])
        await wait_until(pilot, lambda: screen.check_action("view_log", ()) is True)
        await pilot.press("l")
        assert screen.has_class(LARGE_LOG)
        # The servers and the cards are in the top band.
        assert not screen.query_one("#top").display
        assert not screen.query_one("#charts").display
        log = screen.query_one("#log", Log)
        assert log.has_focus
        assert "following" in str(screen.query_one("#log-panel").border_title)
        await pilot.press("f")
        assert not log.auto_scroll
        assert "paused" in str(screen.query_one("#log-panel").border_title)
        await pilot.press("escape")
        assert not screen.has_class(LARGE_LOG)
        assert log.auto_scroll


async def test_the_url_dialog_shows_the_blocks_of_the_cli(
    run_tui: RunTui, fakes: FakeServices
) -> None:
    ready_machine(fakes)
    async with run_tui() as (app, pilot):
        await wait_until(pilot, lambda: dashboard(app).check_action("show_url", ()) is True)
        await pilot.press("u")
        await wait_until(pilot, lambda: isinstance(app.screen, ConnectionDialog))
        text = "\n".join(str(widget.render()) for widget in app.screen.query(Static))
        assert "OpenAI-compatible base URL: http://127.0.0.1:8161/v1" in text
        assert '$env:OPENAI_BASE_URL = "http://127.0.0.1:8161/v1"' in text
        assert 'export OPENAI_BASE_URL="http://127.0.0.1:8161/v1"' in text
        await pilot.press("escape")
        assert isinstance(app.screen, DashboardScreen)


async def test_the_history_goes_on_while_another_tab_is_open(
    run_tui: RunTui, fakes: FakeServices
) -> None:
    ready_machine(fakes)
    async with run_tui() as (app, pilot):
        chart = dashboard(app).query_one("#tokens", LineChart)
        await wait_until(pilot, lambda: bool(chart.series) and len(chart.series[0].values) >= 3)
        await pilot.press("3")
        await wait_until(pilot, lambda: app.current_mode == "files")
        await pilot.pause(0.1)
        before = fakes.servers.samples
        reads = len(fakes.servers.called("list_servers"))
        await wait_until(pilot, lambda: fakes.servers.samples >= before + 8)
        # On another tab a tick only samples: no list read, no log follow.
        assert len(fakes.servers.called("list_servers")) == reads
        assert all(cancel.is_set() for _, cancel in fakes.servers.follows)
        app.navigation.go("dashboard")
        await wait_until(pilot, lambda: len(chart.series[0].values) >= before + 8)
        # One value per sample: no hole for the time on the Files tab.
        values = chart.series[0].values
        assert None not in values
        assert len(values) >= before + 8


async def test_a_sample_error_is_shown_once(run_tui: RunTui, fakes: FakeServices) -> None:
    fakes.servers.sample_error = YyamaError("state.json is not valid.")
    async with run_tui() as (app, pilot):
        await wait_until(pilot, lambda: fakes.servers.samples >= 4)
        await wait_until(pilot, lambda: "state.json is not valid." in notices(app))
        await pilot.pause(0.1)
        assert notices(app).count("state.json is not valid.") == 1


async def test_actions_are_disabled_when_they_do_not_apply(
    run_tui: RunTui, fakes: FakeServices
) -> None:
    ready_machine(fakes)
    async with run_tui() as (app, pilot):
        screen = dashboard(app)
        await wait_until(pilot, lambda: screen.check_action("stop", ()) is True)
        assert screen.check_action("start", ()) is None
        assert screen.check_action("toggle_follow", ()) is False
        table(app).select_key("p:fast")
        await pilot.pause()
        assert screen.check_action("start", ()) is True
        assert screen.check_action("stop", ()) is None
        assert screen.check_action("show_url", ()) is None


async def test_ascii_mode_draws_with_ascii_symbols(run_tui: RunTui, fakes: FakeServices) -> None:
    ready_machine(fakes)
    async with run_tui(ascii_mode=True) as (app, pilot):
        await wait_until(pilot, lambda: cell_texts(app, "p:smol")[0] == "* ready")
        assert cell_texts(app, "p:fast")[0] == "o stopped"
        assert dashboard(app).has_class("-ascii")


async def _start_fast_with_no_log(app: YyamaApp, pilot: Pilot[None], fakes: FakeServices) -> Log:
    """Select the stopped profile `fast`, which has no log file yet, and wait for the note."""
    del fakes.servers.logs["fast"]
    await wait_until(pilot, lambda: "p:fast" in table(app).keys)
    table(app).select_key("p:fast")
    log = dashboard(app).query_one("#log", Log)
    await wait_until(pilot, lambda: "There is no log for 'fast'." in log.lines)
    return log


async def test_the_log_follows_a_server_that_starts_with_no_log_file_yet(
    run_tui: RunTui, fakes: FakeServices
) -> None:
    ready_machine(fakes)
    async with run_tui() as (app, pilot):
        log = await _start_fast_with_no_log(app, pilot, fakes)
        await pilot.press("s")
        await wait_until(pilot, lambda: fakes.servers.called("start") == ["fast"])
        # The server writes its log file now; the selection does not change.
        fakes.servers.logs["fast"] = ["fast started", "fast listening"]
        await wait_until(pilot, lambda: "fast listening" in log.lines)
        assert "There is no log for 'fast'." not in log.lines
        assert dashboard(app)._selected_key == "p:fast"  # pyright: ignore[reportPrivateUsage]


async def test_the_large_log_follows_a_log_file_that_appears(
    run_tui: RunTui, fakes: FakeServices
) -> None:
    ready_machine(fakes)
    async with run_tui() as (app, pilot):
        log = await _start_fast_with_no_log(app, pilot, fakes)
        await pilot.press("l")
        assert dashboard(app).has_class(LARGE_LOG)
        fakes.servers.logs["fast"] = ["fast started"]
        await wait_until(pilot, lambda: "fast started" in log.lines)
        assert "Log: fast" in str(dashboard(app).query_one("#log-panel").border_title)


async def test_a_server_that_stops_keeps_its_last_log_lines(
    run_tui: RunTui, fakes: FakeServices
) -> None:
    ready_machine(fakes)
    fakes.servers.stop_result = StopResult("smol", 4000, "stopped", False, "")
    async with run_tui() as (app, pilot):
        log = dashboard(app).query_one("#log", Log)
        await wait_until(pilot, lambda: "smol line 2" in log.lines)
        follows = len(fakes.servers.follows)
        await pilot.press("x")
        await wait_until(pilot, lambda: fakes.servers.called("stop") == ["smol"])
        fakes.servers.servers = ServerList([], [], [])
        fakes.servers.stats = []
        await wait_until(pilot, lambda: cell_texts(app, "p:smol")[0] == "○ stopped")
        await pilot.pause(0.1)
        assert "smol line 2" in log.lines
        # The same follow goes on: a new start appends to the same file.
        assert len(fakes.servers.follows) == follows
        assert not fakes.servers.follows[-1][1].is_set()

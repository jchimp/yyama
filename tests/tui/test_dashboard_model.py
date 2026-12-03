"""The plain rules of the Dashboard: rows, texts and the checklist."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta

from tests.tui.fakes.servers import make_external, make_managed, make_stats
from yyama.core.schemas import Profile
from yyama.metrics.llama_server import SlotStats
from yyama.metrics.types import HardwareSample
from yyama.tui.screens.dashboard_model import (
    SetupStatus,
    build_rows,
    checklist,
    combine_series,
    context_text,
    figures_lines,
    format_bytes,
    format_used_of_total,
)
from yyama.tui.services.servers import ServerList, StatsSnapshot

NOW = datetime.now(UTC)


def test_rows_put_running_servers_first_and_external_last() -> None:
    listing = ServerList([make_managed("zeta", 8081)], [make_external(4412)], [])
    profiles = [Profile(name="alpha", model="a"), Profile(name="zeta", model="z")]
    rows = build_rows(profiles, listing, None, {"beta": 100.0}, set(), NOW, 105.0)
    assert [(row.key, row.state) for row in rows] == [
        ("p:beta", "loading"),
        ("p:zeta", "ready"),
        ("p:alpha", "stopped"),
        ("x:4412", "external"),
    ]
    assert rows[0].loading_seconds == 5.0


def test_the_newest_sample_decides_ready_and_loading() -> None:
    listing = ServerList([make_managed("smol", state="loading")], [], [])
    ready = StatsSnapshot(1.0, HardwareSample(1.0), (make_stats("smol"),))
    loading = StatsSnapshot(1.0, HardwareSample(1.0), (make_stats("smol", reason="loading"),))
    assert build_rows([], listing, ready, {}, set(), NOW, 0.0)[0].state == "ready"
    assert build_rows([], listing, loading, {}, set(), NOW, 0.0)[0].state == "loading"
    assert build_rows([], listing, None, {}, set(), NOW, 0.0)[0].state == "loading"


def test_a_failed_start_marks_its_profile() -> None:
    rows = build_rows([Profile(name="fast", model="f")], None, None, {}, {"fast"}, NOW, 0.0)
    assert rows[0].state == "failed"
    assert "failed" in figures_lines(rows[0])[0]


def test_uptime_comes_from_the_record() -> None:
    managed = make_managed("smol")
    now = managed.record.started_at + timedelta(seconds=75)
    rows = build_rows([], ServerList([managed], [], []), None, {}, set(), now, 0.0)
    assert rows[0].uptime_seconds == 75.0


def test_sizes_and_missing_values() -> None:
    assert format_bytes(None) == "n/a"
    assert format_bytes(512 * 1024**2) == "512 MiB"
    assert format_bytes(18.2 * 1024**3) == "18.2 GiB"
    assert format_used_of_total(18 * 1024**3, 24 * 1024**3) == "75% 18.0/24.0 GiB"
    assert format_used_of_total(None, 24 * 1024**3) == "n/a"


def test_context_is_the_fullest_slot() -> None:
    stats = make_stats("smol")
    assert context_text(stats) == "1024/4096 (25%)"
    slots = (SlotStats(0, False, 4096, None), SlotStats(1, True, 4096, 3000))
    assert context_text(replace(stats, slots=slots)) == "3000/4096 (73%)"
    assert context_text(replace(stats, slots=None)) == "n/a"


def test_the_checklist_keeps_the_order_of_the_work() -> None:
    items = checklist(SetupStatus(has_install=True, has_model=False, has_profile=False))
    assert [item.done for item in items] == [True, False, False]
    assert items[1].text == "Download a model: tab Hugging Face (key 2)."
    assert SetupStatus(True, True, True).complete


def test_series_of_several_gpus_are_joined_at_their_end() -> None:
    # The second GPU appeared one sample later; None is a sample with no reading.
    first = [100.0, 200.0, None, None]
    second = [50.0, 60.0, None]
    assert combine_series([first, second], sum) == [100.0, 250.0, 60.0, None]
    assert combine_series([first, second], max) == [100.0, 200.0, 60.0, None]
    assert combine_series([], sum) == []

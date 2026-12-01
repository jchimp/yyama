"""The `stats` command (PRD 4.6)."""

import json
from typing import TYPE_CHECKING, Annotated

import typer

from yyama.core.clock import SYSTEM_CLOCK, Clock
from yyama.core.console import JsonOption, echo, make_console
from yyama.core.paths import load_paths

if TYPE_CHECKING:
    from yyama.metrics.sampler import StatsSampler, StatsSnapshot

INTERVAL_SECONDS = 1.0
"""Time between two samples. A rate and the CPU use need two samples."""


def make_sampler() -> "StatsSampler":
    """Make the sampler of the real machine. Tests replace this function."""
    # The feature, Rich and the hardware libraries are imported in the functions, not at the
    # top: `cli.py` imports this module for every command, also `--help`.
    from yyama.metrics.sampler import create_sampler

    return create_sampler(load_paths())


def take_snapshot(sampler: "StatsSampler", clock: Clock) -> "StatsSnapshot":
    """Take two samples one second apart and return the second.

    The first sample has no CPU use and no rates, because both need a sample before (the
    reference does the same).

    Args:
        sampler: The sampler.
        clock: Used to wait.
    """
    sampler.tick()
    clock.sleep(INTERVAL_SECONDS)
    return sampler.tick()


def watch(
    sampler: "StatsSampler",
    *,
    as_json: bool,
    clock: Clock,
    max_ticks: int | None = None,
) -> None:
    """Show a new snapshot every second until Ctrl+C.

    Args:
        sampler: The sampler.
        as_json: Print one compact JSON object per line, not a table.
        clock: Used to wait.
        max_ticks: Stop after this many samples. None means until Ctrl+C. For tests.
    """
    from rich.live import Live

    from yyama.metrics.report import render_snapshot, snapshot_to_json

    count = 0
    try:
        if as_json:
            while max_ticks is None or count < max_ticks:
                echo(json.dumps(snapshot_to_json(sampler.tick())))
                count += 1
                clock.sleep(INTERVAL_SECONDS)
            return
        first = sampler.tick()
        count = 1
        with Live(render_snapshot(first), console=make_console(), refresh_per_second=4) as live:
            while max_ticks is None or count < max_ticks:
                clock.sleep(INTERVAL_SECONDS)
                live.update(render_snapshot(sampler.tick()))
                count += 1
    except KeyboardInterrupt:
        # Ctrl+C is the normal way to leave `--watch`.
        return


def stats(
    watch_mode: Annotated[
        bool, typer.Option("--watch", help="Redraw every second until Ctrl+C.")
    ] = False,
    as_json: JsonOption = False,
) -> None:
    """Show token rates per server, CPU, RAM and GPU use.

    The command takes about one second, because a rate needs two samples. A value that is
    not available shows as n/a.
    """
    from yyama.metrics.hardware import shutdown_hardware
    from yyama.metrics.report import render_snapshot, snapshot_to_json

    sampler = make_sampler()
    try:
        if watch_mode:
            watch(sampler, as_json=as_json, clock=SYSTEM_CLOCK)
            return
        snapshot = take_snapshot(sampler, SYSTEM_CLOCK)
        if as_json:
            echo(json.dumps(snapshot_to_json(snapshot), indent=2))
        else:
            make_console().print(render_snapshot(snapshot))
    finally:
        sampler.close()
        shutdown_hardware()


def register(app: typer.Typer) -> None:
    """Add the commands of this feature: `stats`.

    Args:
        app: The root application of `cli.py`.
    """
    app.command("stats")(stats)

"""Text and JSON forms of a `StatsSnapshot`, for `yyama stats`."""

from rich.console import Group, RenderableType
from rich.table import Table
from rich.text import Text

from yyama.metrics.sampler import ServerStats, StatsSnapshot
from yyama.metrics.types import GpuSample

NOT_AVAILABLE = "n/a"

_GIB = 1024**3
_MIB = 1024**2


def fmt(value: float | None, digits: int = 1, unit: str = "") -> str:
    """Format a number, or `n/a` when it is None.

    Args:
        value: The number.
        digits: Digits after the decimal point.
        unit: Text after the number, with its space.
    """
    return NOT_AVAILABLE if value is None else f"{value:.{digits}f}{unit}"


def _used_of_total(used: int | None, total: int | None, divisor: int, unit: str) -> str:
    if used is None and total is None:
        return NOT_AVAILABLE
    used_text = fmt(None if used is None else used / divisor)
    total_text = fmt(None if total is None else total / divisor)
    return f"{used_text} / {total_text} {unit}"


def _context(server: ServerStats) -> str:
    # The slot with the most tokens in its context is the one nearest to its limit.
    busiest = None
    for slot in server.slots or ():
        if slot.context_used_tokens is not None and (
            busiest is None or slot.context_used_tokens >= (busiest.context_used_tokens or 0)
        ):
            busiest = slot
    if busiest is not None:
        size = busiest.context_size_tokens
        return f"{busiest.context_used_tokens} / {NOT_AVAILABLE if size is None else size}"
    size = server.slots[0].context_size_tokens if server.slots else None
    return NOT_AVAILABLE if size is None else f"0 / {size}"


def _generated_total(server: ServerStats) -> float | None:
    total = server.counters.generated_tokens_total
    return None if total is None else total + (server.generated_tokens_in_flight or 0)


def _int(value: float | int | None) -> str:
    return fmt(value, 0)


def _table(columns: list[str], rows: list[list[str]], title: str) -> Table:
    table = Table(title=title, title_justify="left", show_edge=False, header_style="bold")
    for column in columns:
        table.add_column(column)
    for row in rows:
        # Cells are data, not markup.
        table.add_row(*(Text(cell) for cell in row))
    return table


def _gpu_row(gpu: GpuSample) -> list[str]:
    return [
        str(gpu.index),
        gpu.name or NOT_AVAILABLE,
        fmt(gpu.load_percent, 0, " %"),
        _used_of_total(gpu.vram_used_bytes, gpu.vram_total_bytes, _GIB, "GiB"),
        fmt(gpu.temperature_c, 0, " C"),
        fmt(gpu.power_w, 0, " W"),
    ]


def _server_row(server: ServerStats) -> list[str]:
    return [
        server.name,
        "ok" if server.reason is None else server.reason,
        str(server.pid),
        _int(server.requests_processing),
        _int(server.requests_deferred),
        fmt(server.rates.prompt_tokens_per_second, 1),
        fmt(server.rates.generated_tokens_per_second, 1),
    ]


def _server_totals_row(server: ServerStats) -> list[str]:
    return [
        server.name,
        _int(server.counters.prompt_tokens_total),
        _int(_generated_total(server)),
        _context(server),
        fmt(None if server.rss_bytes is None else server.rss_bytes / _MIB, 0, " MiB"),
        fmt(None if server.vram_bytes is None else server.vram_bytes / _MIB, 0, " MiB"),
    ]


def render_snapshot(snapshot: StatsSnapshot) -> RenderableType:
    """Build the plain-text view: hardware, GPUs and servers.

    Args:
        snapshot: The figures to show.

    Returns:
        A Rich renderable. Print it with a console, or give it to `rich.live.Live`.
    """
    hardware = snapshot.hardware
    parts: list[RenderableType] = [
        _table(
            ["CPU", "CPU TEMP", "RAM"],
            [
                [
                    fmt(hardware.cpu_percent, 1, " %"),
                    fmt(hardware.cpu_temperature_c, 0, " C"),
                    _used_of_total(hardware.ram_used_bytes, hardware.ram_total_bytes, _GIB, "GiB"),
                ]
            ],
            "System",
        )
    ]
    if hardware.gpus:
        parts.append(
            _table(
                ["GPU", "NAME", "LOAD", "VRAM", "TEMP", "POWER"],
                [_gpu_row(gpu) for gpu in hardware.gpus],
                "GPU",
            )
        )
    else:
        parts.append(Text(f"GPU: {NOT_AVAILABLE} (no NVIDIA GPU or driver found)"))
    if snapshot.servers:
        # Two tables, so that each fits in 80 columns.
        parts.append(
            _table(
                ["SERVER", "STATUS", "PID", "BUSY", "WAITING", "PROMPT T/S", "GEN T/S"],
                [_server_row(server) for server in snapshot.servers],
                "Servers",
            )
        )
        parts.append(
            _table(
                ["SERVER", "PROMPT TOK", "GEN TOK", "CONTEXT", "RAM", "VRAM"],
                [_server_totals_row(server) for server in snapshot.servers],
                "Server totals and memory",
            )
        )
    else:
        parts.append(Text("No server is running. Start one with: yyama run <profile-or-model>"))
    return Group(*parts)


def snapshot_to_json(snapshot: StatsSnapshot) -> dict[str, object]:
    """Convert a snapshot to plain JSON data.

    Every key is always present; a value that is not available is `null`. Memory is in bytes,
    rates are in tokens per second.

    Args:
        snapshot: The figures.
    """
    hardware = snapshot.hardware
    return {
        "timestamp": hardware.timestamp,
        "system": {
            "cpu_percent": hardware.cpu_percent,
            "cpu_temperature_c": hardware.cpu_temperature_c,
            "ram_used_bytes": hardware.ram_used_bytes,
            "ram_total_bytes": hardware.ram_total_bytes,
        },
        "gpus": [
            {
                "index": gpu.index,
                "name": gpu.name,
                "load_percent": gpu.load_percent,
                "vram_used_bytes": gpu.vram_used_bytes,
                "vram_total_bytes": gpu.vram_total_bytes,
                "temperature_c": gpu.temperature_c,
                "power_w": gpu.power_w,
            }
            for gpu in hardware.gpus
        ],
        "servers": [
            {
                "name": server.name,
                "model": server.model,
                "pid": server.pid,
                "url": server.url,
                "available": server.available,
                "reason": server.reason,
                "requests_processing": server.requests_processing,
                "requests_deferred": server.requests_deferred,
                "prompt_tokens_per_second": server.rates.prompt_tokens_per_second,
                "generated_tokens_per_second": server.rates.generated_tokens_per_second,
                "prompt_speed_tokens_per_second": server.rates.prompt_speed,
                "generation_speed_tokens_per_second": server.rates.generation_speed,
                "prompt_tokens_total": server.counters.prompt_tokens_total,
                "generated_tokens_total": server.counters.generated_tokens_total,
                "generated_tokens_in_flight": server.generated_tokens_in_flight,
                "rss_bytes": server.rss_bytes,
                "vram_bytes": server.vram_bytes,
            }
            for server in snapshot.servers
        ],
    }

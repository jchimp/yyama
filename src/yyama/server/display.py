"""Text of the server feature that the CLI and the TUI both show.

Here and not in `commands.py`, so that the TUI can use it without the import of Typer.
"""

from typing import TYPE_CHECKING

from yyama.server.network import openai_base_url

if TYPE_CHECKING:
    # For the type only: the liveness module loads `psutil` and Pydantic, and `commands.py`
    # imports this module for `yyama --help` too.
    from yyama.server.liveness import PrunedRecord

API_KEY_PLACEHOLDER = "sk-no-key-required"
"""llama-server accepts any key unless it was started with `--api-key`. OpenAI clients refuse
to start without one, so the block sets this."""


def format_uptime(seconds: float) -> str:
    """Write a duration with its two largest units, for example `2h 5m`.

    Args:
        seconds: The duration.
    """
    total = int(seconds)
    days, rest = divmod(total, 86_400)
    hours, rest = divmod(rest, 3600)
    minutes, secs = divmod(rest, 60)
    if days:
        return f"{days}d {hours}h"
    if hours:
        return f"{hours}h {minutes}m"
    if minutes:
        return f"{minutes}m {secs}s"
    return f"{secs}s"


def connection_lines(host: str, port: int) -> list[str]:
    """Return the lines that tell how to point an OpenAI-compatible client at a server.

    `OPENAI_BASE_URL` and `OPENAI_API_KEY` are the names that the OpenAI client libraries
    read.

    Args:
        host: The listen address of the server.
        port: Its port.
    """
    base = openai_base_url(host, port)
    return [
        f"OpenAI-compatible base URL: {base}",
        "",
        "PowerShell:",
        f'  $env:OPENAI_BASE_URL = "{base}"',
        f'  $env:OPENAI_API_KEY = "{API_KEY_PLACEHOLDER}"',
        "",
        "Bash:",
        f'  export OPENAI_BASE_URL="{base}"',
        f'  export OPENAI_API_KEY="{API_KEY_PLACEHOLDER}"',
    ]


def pruned_line(item: "PrunedRecord") -> str:
    """Return the notice for a record that was removed because its process ended.

    Args:
        item: The removed record.
    """
    why = (
        "its process does not run any more"
        if item.reason == "gone"
        else "its PID belongs to another program now, which was not touched"
    )
    return f"Removed the record of '{item.server.name}' (PID {item.server.pid}): {why}."

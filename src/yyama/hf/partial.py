"""Names of the partial files of a download, shared by the client and the pull logic.

In its own module so that planning a pull does not load `huggingface_hub`.
"""

import re
from pathlib import Path


def partial_path(destination: Path, key: str) -> Path:
    """Return the name of the partial file for a destination.

    The key (the content hash that the Hub gives) is in the name, so a partial file of an old
    upload is never continued with the bytes of a new one.

    Args:
        destination: The final path of the file.
        key: The ETag of the file on the Hub.
    """
    safe = re.sub(r"[^A-Za-z0-9]", "", key)[:16] or "unknown"
    return destination.with_name(f"{destination.name}.{safe}.incomplete")


def find_partials(destination: Path) -> list[Path]:
    """List the partial files that a destination has on the disk."""
    if not destination.parent.is_dir():
        return []
    prefix = f"{destination.name}."
    return [
        path
        for path in destination.parent.iterdir()
        if path.name.startswith(prefix) and path.name.endswith(".incomplete")
    ]

"""Text for a file record, shared by the commands and the other features."""

_UNITS = ("B", "KiB", "MiB", "GiB", "TiB")


def format_size(size_bytes: int) -> str:
    """Format a byte count with binary units, for example `4.37 GiB`.

    Three significant digits: enough to tell two quantizations of one model apart.

    Args:
        size_bytes: A size in bytes, 0 or more.
    """
    value = float(size_bytes)
    unit = 0
    while value >= 1024 and unit < len(_UNITS) - 1:
        value /= 1024
        unit += 1
    if unit == 0:
        return f"{size_bytes} B"
    digits = 0 if value >= 100 else 1 if value >= 10 else 2
    return f"{value:.{digits}f} {_UNITS[unit]}"

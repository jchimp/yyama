"""Defaults of the server commands that `--help` shows.

They are here and not in `manager.py`, so that `server/commands.py` can show them without the
import of the manager, which loads `httpx`, `psutil` and Pydantic. `manager.py` imports them
from here.
"""

DEFAULT_READY_TIMEOUT = 600
"""Seconds that `run` waits for the model load. A 60 GB model read from a hard disk at
150 MB/s needs about 7 minutes. The wait ends at once when the process ends, and a timeout
does not stop the server, so a long value costs nothing."""

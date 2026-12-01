"""Types that all services modules share."""

from collections.abc import Callable

from yyama.core.paths import Paths

type PathsSource = Callable[[], Paths]
"""Gives the locations now. An adapter calls it for each operation, never once at start: the
Settings tab can change `installs_dir` and `models_dir` while the TUI runs."""

"""The six tabs of the TUI: their ids, titles and keys, in tab bar order (PRD 5.1).

This module knows no screen class, so a screen module can import `TabId` without an import
cycle. `app.py` maps each id to its screen class.
"""

from dataclasses import dataclass
from typing import Literal

type TabId = Literal["dashboard", "hugging-face", "files", "profiles", "llama-cpp", "settings"]


@dataclass(frozen=True)
class TabSpec:
    """One tab of the tab bar.

    Attributes:
        id: The id. It is also the name of the Textual mode of the tab.
        title: The text on the tab bar and in the help.
        key: The number key that opens the tab.
    """

    id: TabId
    title: str
    key: str


TABS: tuple[TabSpec, ...] = (
    TabSpec("dashboard", "Dashboard", "1"),
    TabSpec("hugging-face", "Hugging Face", "2"),
    TabSpec("files", "Files", "3"),
    TabSpec("profiles", "Profiles", "4"),
    TabSpec("llama-cpp", "llama.cpp", "5"),
    TabSpec("settings", "Settings", "6"),
)

TAB_IDS: tuple[TabId, ...] = tuple(tab.id for tab in TABS)


def as_tab_id(text: str) -> TabId | None:
    """Return the tab id that a text names, or None.

    Args:
        text: A text, for example an action parameter or a Textual mode name.
    """
    for tab in TAB_IDS:
        if tab == text:
            return tab
    return None


def tab_spec(tab_id: TabId) -> TabSpec:
    """Return the spec of a tab.

    Args:
        tab_id: The id of the tab.
    """
    return next(tab for tab in TABS if tab.id == tab_id)


def next_tab(current: TabId, step: int) -> TabId:
    """Return the tab `step` places after `current`, around the end of the bar.

    Args:
        current: The tab that is open now.
        step: 1 for the next tab, -1 for the tab before.
    """
    index = TAB_IDS.index(current)
    return TAB_IDS[(index + step) % len(TAB_IDS)]

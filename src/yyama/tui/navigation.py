"""How one screen sends the user to another tab, with a task for the screen of that tab.

Example: the Hugging Face screen pulls a model and offers "new profile with this model". It
calls `navigation.go("profiles", NewProfileTask(model="smol"))`. The app opens the Profiles tab,
and the Profiles screen takes the task (`YyamaScreen.on_task`) and opens its form.

A task is a frozen dataclass that the TARGET screen module defines, so that two screen authors
agree on it in one place. The sender imports it from the target module. The navigation itself
does not know the task types.
"""

from collections.abc import Callable

from yyama.tui.tabs import TabId


class Navigation:
    """Tab changes that a screen asks for, and the task that waits for each target tab.

    One object per app. It keeps at most one task per tab: a new task replaces one that the
    target has not taken.
    """

    def __init__(self, show_tab: Callable[[TabId], None]) -> None:
        """Make the navigation of an app.

        Args:
            show_tab: Opens a tab. The app gives it; it must also hand the waiting task to the
                screen of that tab when that tab is open already.
        """
        self._show_tab = show_tab
        self._tasks: dict[TabId, object] = {}

    def go(self, tab: TabId, task: object | None = None) -> None:
        """Open a tab, and leave a task for its screen.

        Args:
            tab: The tab to open.
            task: A task object that the target screen knows (see the module docstring), or
                None to open the tab only. None also removes a task that waits for the tab.
        """
        if task is None:
            self._tasks.pop(tab, None)
        else:
            self._tasks[tab] = task
        self._show_tab(tab)

    def take(self, tab: TabId) -> object | None:
        """Return the task that waits for a tab and remove it, so that it runs one time.

        Args:
            tab: The tab of the screen that asks.
        """
        return self._tasks.pop(tab, None)

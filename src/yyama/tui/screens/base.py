"""The base class of the six tab screens: the frame, and access to the app's objects.

A tab screen subclasses `YyamaScreen`, sets `TAB_ID`, `CSS_PATH`, `HELP` and `BINDINGS`, and
writes `compose_body()`. The frame (title, tab bar, transfer bar, footer) is built here, so a
screen author writes only the body.
"""

from collections.abc import Callable
from typing import ClassVar

from textual import on
from textual.app import ComposeResult
from textual.containers import Container
from textual.screen import Screen
from textual.widgets import Header
from textual.worker import Worker

from yyama.core.errors import YyamaError
from yyama.tui.context import AppContext, is_ascii, require_context
from yyama.tui.services import Services
from yyama.tui.tabs import TabId, tab_spec
from yyama.tui.transfers import TransferManager
from yyama.tui.widgets.footer import ShellFooter
from yyama.tui.widgets.tab_bar import TabBar
from yyama.tui.widgets.transfer_bar import TransferBar
from yyama.tui.workers import run_blocking

NARROW = "-narrow"
"""Class of a screen that is less than `WIDE_MIN_COLUMNS` wide: panels stack."""
WIDE = "-wide"
"""Class of a screen that is `WIDE_MIN_COLUMNS` or more wide: panels side by side."""
WIDE_MIN_COLUMNS = 100
ASCII = "-ascii"
"""Class of a screen in the ASCII mode (`yyama tui --ascii`). See `YyamaScreen`."""


class YyamaScreen(Screen[None]):
    """A tab screen. Subclass it; see `docs/TUI.md`.

    Class variables to set:

    - `TAB_ID`: the id of the tab (`yyama.tui.tabs.TabId`).
    - `CSS_PATH`: the `.tcss` file of the screen. Every rule in it starts with the screen class
      name, because Textual applies screen CSS to the whole app.
    - `HELP`: the text of the `?` help, in plain sentences.
    - `BINDINGS`: the keys of the screen. The help, the command palette and the `ActionBar`
      show them. The footer shows a screen key only when no `ActionBar` button shows it.

    In the ASCII mode the screen has the class `-ascii` (`ASCII`), so a rule of its `.tcss`
    can draw ASCII borders and still start with the screen class:
    `FilesScreen.-ascii #details { border: ascii $primary; }`.
    """

    TAB_ID: ClassVar[TabId]

    # Not a ClassVar annotation: Textual declares it without one, and pyright would refuse it.
    HORIZONTAL_BREAKPOINTS = [  # noqa: RUF012
        (0, NARROW),
        (WIDE_MIN_COLUMNS, WIDE),
    ]

    def compose(self) -> ComposeResult:
        """Build the frame around the body. Do not override it; write `compose_body()`."""
        # Here and not in `on_mount`: the class is there before the first layout, and before
        # the `on_mount` of a subclass. The mode is fixed for the life of the app.
        self.set_class(is_ascii(self), ASCII)
        yield Header(icon="=" if is_ascii(self) else "≡")
        yield TabBar(self.TAB_ID)
        with Container(classes="screen-body"):
            yield from self.compose_body()
        yield TransferBar()
        yield ShellFooter()

    def compose_body(self) -> ComposeResult:
        """Yield the widgets of the screen, between the tab bar and the transfer bar."""
        yield from ()

    def on_mount(self) -> None:
        """Show the tab title in the header, and take a task that waits for this tab."""
        self.sub_title = tab_spec(self.TAB_ID).title
        self.check_task()

    def on_screen_resume(self) -> None:
        """Take a task that waits for this tab: another screen can have sent the user here."""
        self.check_task()

    @property
    def context(self) -> AppContext:
        """The services, transfers, navigation and options of the app."""
        return require_context(self)

    @property
    def services(self) -> Services:
        """The outside world. Call its functions only from a worker (`run_blocking`)."""
        return self.context.services

    @property
    def transfers(self) -> TransferManager:
        """The pulls and installs of the app."""
        return self.context.transfers

    def go_to(self, tab: TabId, task: object | None = None) -> None:
        """Open another tab, and leave a task for its screen.

        Args:
            tab: The tab to open.
            task: A task dataclass that the target screen module defines, or None.
        """
        self.context.navigation.go(tab, task)

    def check_task(self) -> None:
        """Hand a task that waits for this tab to `on_task`. The app calls it too."""
        task = self.context.navigation.take(self.TAB_ID)
        if task is not None:
            self.on_task(task)

    def on_task(self, task: object) -> None:
        """Do a task that another screen left for this tab. Override it to accept tasks.

        Args:
            task: A task dataclass of this screen module. Check its type with `isinstance`.
        """
        del task

    def run_blocking[R](
        self,
        work: Callable[[], R],
        on_done: Callable[[R], object],
        *,
        on_error: Callable[[YyamaError], object] | None = None,
        group: str = "default",
        exclusive: bool = True,
    ) -> Worker[None]:
        """Run a service call in a thread; get the result on the interface thread.

        See `yyama.tui.workers.run_blocking`.

        Args:
            work: The blocking call.
            on_done: Gets the result.
            on_error: Gets a `YyamaError`. None shows it as an error notification.
            group: The worker group.
            exclusive: Cancel the earlier worker of the same group.
        """
        return run_blocking(
            self, work, on_done, on_error=on_error, group=group, exclusive=exclusive
        )

    @on(TabBar.Chosen)
    def _tab_chosen(self, event: TabBar.Chosen) -> None:
        event.stop()
        self.context.navigation.go(event.tab)

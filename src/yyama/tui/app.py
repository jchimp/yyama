"""The Textual application of `yyama tui` (PRD 5): tabs, keys, themes, help, command palette.

Each tab is a Textual mode with its own screen. A mode keeps its screen when the user changes
tabs, so a screen keeps its state (a selection, a dialog, a chart history) until the app quits.
"""

from collections.abc import Callable, Iterable
from functools import partial
from typing import Any, ClassVar

from textual.app import App, SystemCommand
from textual.binding import Binding, BindingType
from textual.content import Content
from textual.screen import ModalScreen, Screen

from yyama import __version__
from yyama.core.errors import YyamaError
from yyama.core.paths import load_paths
from yyama.core.schemas import THEMES, ThemeName
from yyama.tui.bindings import described_bindings
from yyama.tui.context import AppContext
from yyama.tui.navigation import Navigation
from yyama.tui.screens.base import YyamaScreen
from yyama.tui.screens.dashboard import DashboardScreen
from yyama.tui.screens.help import HelpScreen, screen_keys
from yyama.tui.services import Services, build_services
from yyama.tui.tabs import TAB_IDS, TABS, TabId, as_tab_id, next_tab
from yyama.tui.transfers import TRANSFER_KINDS, TransferManager
from yyama.tui.widgets.glyphs import use_ascii_scrollbars
from yyama.tui.widgets.notice import show_error
from yyama.tui.workers import run_blocking


def screen_class(tab: TabId) -> type[YyamaScreen]:
    """Return the screen class of a tab.

    The Dashboard is the first tab and is imported with the app. The module of another tab
    is imported when that tab opens the first time: the five modules and the Textual widgets
    that they use make the start slower, and many sessions open only some tabs.

    Args:
        tab: The id of the tab.
    """
    match tab:
        case "dashboard":
            return DashboardScreen
        case "hugging-face":
            from yyama.tui.screens.hugging_face import HuggingFaceScreen

            return HuggingFaceScreen
        case "files":
            from yyama.tui.screens.files import FilesScreen

            return FilesScreen
        case "profiles":
            from yyama.tui.screens.profiles import ProfilesScreen

            return ProfilesScreen
        case "llama-cpp":
            from yyama.tui.screens.llama_cpp import LlamaCppScreen

            return LlamaCppScreen
        case "settings":
            from yyama.tui.screens.settings import SettingsScreen

            return SettingsScreen


def _make_screen(tab: TabId) -> Screen[Any]:
    return screen_class(tab)()


TEXTUAL_THEMES: dict[ThemeName, str] = {"dark": "textual-dark", "light": "textual-light"}
"""The Textual theme of each yyama theme. The colors are in Textual; none are in yyama."""

ASCII_CLASS = "-ascii"
"""Class of the app with `--ascii`. CSS selects ASCII borders with `App.-ascii`."""

# Actions that must not run while a dialog is open: they would act behind the dialog.
_BLOCKED_BY_DIALOG = frozenset({"quit", "help", "show_tab", "step_tab", "cancel_transfer"})


def as_theme(text: str) -> ThemeName | None:
    """Return the theme that a text names, or None.

    Args:
        text: `dark` or `light`.
    """
    for theme in THEMES:
        if theme == text:
            return theme
    return None


class YyamaApp(App[None]):
    """The TUI. It owns the services, the transfers and the navigation (`AppContext`)."""

    TITLE = f"yyama {__version__}"
    CSS_PATH = "app.tcss"
    # Textual calls the function of a mode when the mode opens the first time.
    MODES: ClassVar[dict[str, str | Callable[[], Screen[Any]]]] = {
        tab: partial(_make_screen, tab) for tab in TAB_IDS
    }
    DEFAULT_MODE = "dashboard"

    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("q", "quit", "Quit"),
        Binding("question_mark", "help", "Help", key_display="?"),
        # Priority: a text field binds Ctrl+X to cut, and would take it first. While nothing
        # runs, `check_action` refuses the action and the field gets the key (cut) as before.
        Binding("ctrl+x", "cancel_transfer", "Cancel transfer", priority=True),
        Binding("right_square_bracket", "step_tab(1)", "Next tab", show=False),
        Binding("left_square_bracket", "step_tab(-1)", "Tab before", show=False),
        *(Binding(tab.key, f"show_tab('{tab.id}')", tab.title, show=False) for tab in TABS),
    ]

    def __init__(
        self,
        services: Services,
        *,
        ascii_mode: bool = False,
        theme: ThemeName = "dark",
        startup_error: YyamaError | None = None,
    ) -> None:
        """Make the app.

        Args:
            services: The outside world. Tests give fakes.
            ascii_mode: Draw with ASCII characters only (`yyama tui --ascii`).
            theme: The theme at start, from `config.toml`.
            startup_error: An error to show when the app has started, for example a
                `config.toml` that is not valid.
        """
        super().__init__()
        self.transfers = TransferManager(self)
        self.navigation = Navigation(self._show_tab)
        self.context = AppContext(services, self.transfers, self.navigation, ascii_mode)
        self._startup_error = startup_error
        self.yyama_theme: ThemeName = theme
        self.theme = TEXTUAL_THEMES[theme]

    def on_mount(self) -> None:
        """Start the transfer timer and show an error from the start."""
        self.set_class(self.context.ascii, ASCII_CLASS)
        self.transfers.attach()
        # The Cancel key shows in the footer only while a transfer runs.
        self.transfers.changed.subscribe(self, self._on_transfers_changed)
        if self._startup_error is not None:
            show_error(self, self._startup_error)

    def format_title(self, title: str, sub_title: str) -> Content:
        """Join the title and the tab name for the header, with `-` in the ASCII mode.

        Args:
            title: The title.
            sub_title: The sub title.
        """
        if not self.context.ascii or not sub_title:
            return super().format_title(title, sub_title)
        # Textual joins them with an em dash, which is not ASCII.
        return Content.assemble(Content(title), (" - ", "dim"), Content(sub_title).stylize("dim"))

    def on_unmount(self) -> None:
        """Stop the transfers also when the app ends without `action_quit` (an error, a test)."""
        self.transfers.shutdown()

    def _on_transfers_changed(self, data: None) -> None:
        del data
        self.refresh_bindings()

    def apply_theme(self, name: ThemeName) -> None:
        """Draw with a theme at once. It does not store the theme; see `action_set_theme`.

        Args:
            name: `dark` or `light`.
        """
        self.yyama_theme = name
        self.theme = TEXTUAL_THEMES[name]

    def action_set_theme(self, name: str) -> None:
        """Apply a theme at once and store it in `config.toml` (Settings and the palette).

        Args:
            name: `dark` or `light`.
        """
        theme = as_theme(name)
        if theme is None:
            show_error(self, YyamaError(f"Unknown theme '{name}'.", "Use dark or light."))
            return
        self.apply_theme(theme)
        settings = self.context.services.settings
        run_blocking(self, lambda: settings.set_theme(theme), lambda _: None, group="theme")

    def _show_tab(self, tab: TabId) -> None:
        if self.current_mode != tab:
            # The screen of the tab takes its task when it resumes.
            self.switch_mode(tab)
            return
        for screen in self.screen_stack:
            if isinstance(screen, YyamaScreen):
                screen.check_task()

    def _current_tab(self) -> TabId:
        return as_tab_id(self.current_mode) or TAB_IDS[0]

    def action_show_tab(self, tab: str) -> None:
        """Open a tab.

        Args:
            tab: The id of the tab.
        """
        target = as_tab_id(tab)
        if target is not None:
            self.navigation.go(target)

    def action_step_tab(self, step: int) -> None:
        """Open the next tab, or the tab before.

        Args:
            step: 1 for the next tab, -1 for the tab before.
        """
        self.navigation.go(next_tab(self._current_tab(), step))

    def action_help(self) -> None:
        """Show the keys and the text of the current tab."""
        screen = self.screen
        if isinstance(screen, YyamaScreen):
            title = next(tab.title for tab in TABS if tab.id == screen.TAB_ID)
            self.push_screen(HelpScreen(title, screen.HELP or "", screen_keys(screen)))

    def action_cancel_transfer(self) -> None:
        """Cancel the pull that runs, or else the install that runs."""
        for kind in TRANSFER_KINDS:
            if self.transfers.cancel(kind):
                return

    async def action_quit(self) -> None:
        """Quit. The servers go on; a download that runs is cancelled."""
        self.transfers.shutdown()
        self.exit()

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        """Hide the Cancel key while nothing runs; block tab keys while a dialog is open.

        Args:
            action: The action name.
            parameters: The action parameters.
        """
        if action in _BLOCKED_BY_DIALOG and isinstance(self.screen, ModalScreen):
            return False
        if action == "cancel_transfer":
            return self.transfers.busy
        return True

    def get_system_commands(self, screen: Screen[object]) -> Iterable[SystemCommand]:
        """List the commands of the palette: the tabs, the themes, transfers, screen actions.

        Args:
            screen: The screen under the palette.
        """
        for tab in TABS:
            yield SystemCommand(
                f"Open {tab.title}",
                f"Open the {tab.title} tab (key {tab.key})",
                partial(self.navigation.go, tab.id),
            )
        if isinstance(screen, YyamaScreen):
            yield from self._screen_commands(screen)
        for name in THEMES:
            yield SystemCommand(
                f"Theme {name}",
                f"Draw with the {name} theme and store it in config.toml",
                partial(self.action_set_theme, name),
            )
        for active in self.transfers.all_active():
            yield SystemCommand(
                f"Cancel {active.kind}",
                f"Cancel: {active.title}",
                partial(self.transfers.cancel, active.kind),
            )
        yield SystemCommand("Help", "Show the keys of this tab", self.action_help)
        # Textual's own theme picker lists themes that yyama does not store; it is left out.
        # Textual types the parameter as a bare `Screen`, so pyright sees an unknown in it.
        for command in super().get_system_commands(screen):  # pyright: ignore[reportUnknownMemberType]
            if command.title != "Theme":
                yield command

    def _screen_commands(self, screen: YyamaScreen) -> Iterable[SystemCommand]:
        title = next(tab.title for tab in TABS if tab.id == screen.TAB_ID)
        for binding in described_bindings(screen):
            yield SystemCommand(
                f"{title}: {binding.description}",
                f"Key {self.get_key_display(binding)}",
                partial(screen.run_action, binding.action),
            )


def read_start_theme(services: Services) -> tuple[ThemeName, YyamaError | None]:
    """Read the theme for the start of the app.

    A `config.toml` that cannot be read does not stop the app: it starts dark and shows the
    error.

    Args:
        services: The services.

    Returns:
        The theme, and the error when there was one.
    """
    try:
        return services.settings.theme(), None
    except YyamaError as error:
        return "dark", error


def run_app(*, ascii_mode: bool = False) -> None:
    """Run the TUI until the user quits. The servers go on running.

    Args:
        ascii_mode: Draw with ASCII characters only.

    Raises:
        YyamaError: `config.toml` is not valid, so the folders are not known.
    """
    services = build_services(load_paths())
    if ascii_mode:
        use_ascii_scrollbars()
    theme, error = read_start_theme(services)
    app = YyamaApp(services, ascii_mode=ascii_mode, theme=theme, startup_error=error)
    try:
        app.run()
    finally:
        services.hardware.shutdown()

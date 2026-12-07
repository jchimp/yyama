"""The Settings tab (PRD 4.7, 5.1, 5.3): the settings of `config.toml`.

Each setting has one field. A text field is saved with Enter or Ctrl+S, a choice is saved when
it changes, and Unset (Ctrl+R, or the button of the row) returns a setting to its default. The
theme applies at once. Nothing here moves files: a folder change only points yyama at another
folder.
"""

from dataclasses import dataclass
from typing import ClassVar, Literal

from textual import events, on
from textual.app import ComposeResult
from textual.binding import Binding, BindingType
from textual.containers import Grid, HorizontalGroup, Vertical, VerticalScroll
from textual.content import Content
from textual.dom import DOMNode
from textual.widgets import Button, Input, Select, Static

from yyama.core.errors import YyamaError
from yyama.core.schemas import DASHBOARD_LAYOUTS, THEMES
from yyama.tui.app_access import app_of
from yyama.tui.screens.base import YyamaScreen
from yyama.tui.screens.settings_move import MoveAnswer, MoveDialog
from yyama.tui.services.settings import (
    MoveOffer,
    MoveResult,
    Setting,
    SettingChange,
    SettingKey,
    SettingsSnapshot,
)
from yyama.tui.transfers import TransferJob, TransferOutcome
from yyama.tui.widgets.action_bar import ActionBar
from yyama.tui.widgets.controls import GlyphSelect
from yyama.tui.widgets.glyphs import glyphs_for
from yyama.tui.widgets.notice import show_error, show_info, show_warning
from yyama.tui.widgets.path_text import PathText

NOT_SET = ""
"""The value of the "(not set)" choice. An install id or a profile name is never empty."""

type RowKind = Literal["folder", "text", "theme", "layout", "choice"]

_FIXED_CHOICES: dict[RowKind, tuple[str, ...]] = {"theme": THEMES, "layout": DASHBOARD_LAYOUTS}
"""The values of a setting whose choices never change. The first one is the default."""


@dataclass(frozen=True)
class _Row:
    """One setting on the screen."""

    key: SettingKey
    label: str
    kind: RowKind
    about: str


ROWS: tuple[_Row, ...] = (
    _Row(
        "installs_dir",
        "Installs folder",
        "folder",
        "The folder of the llama.cpp installs. The default is bin/ in the data folder.",
    ),
    _Row(
        "models_dir",
        "Models folder",
        "folder",
        "The folder of the GGUF files. Pulls go here, and the Files tab reads from here. "
        "The default is models/ in the data folder.",
    ),
    _Row(
        "theme",
        "Theme",
        "theme",
        "dark or light. The change applies at once and is stored in config.toml.",
    ),
    _Row(
        "dashboard_layout",
        "Dashboard layout",
        "layout",
        "How the Dashboard uses a screen of 100 columns or more. classic: four cards, the "
        "line charts and the log. log: eight cards in two rows, and the log on half of the "
        "height. charts: eight cards and the line charts, with no log panel. The v key of "
        "the Dashboard changes it too.",
    ),
    _Row(
        "default_install",
        "Default install",
        "choice",
        "The llama.cpp install that profiles use when they name none. The llama.cpp tab sets "
        "it too.",
    ),
    _Row(
        "default_profile",
        "Default profile",
        "choice",
        "The profile that `yyama run` starts when you name none.",
    ),
    _Row(
        "port_range_start",
        "First port",
        "text",
        "The first port tried for a server whose profile has no fixed port. A whole number "
        "from 1 to 65535. The default is 8080.",
    ),
)

_FOLDER_NOTE = (
    "When the old folder has files of the records, a folder change asks: move them, or set "
    "the folder only. A move copies, then sets the folder, then deletes the originals. A "
    "running download blocks a change."
)

_RECORD_KIND = {"installs_dir": "install", "models_dir": "model"}


class ChoiceSelect(GlyphSelect[str]):
    """A choice field of the Settings screen."""


def _row_of(widget_id: str | None) -> _Row | None:
    """Return the row whose field or button has this widget id."""
    if widget_id is None:
        return None
    for row in ROWS:
        if widget_id in (f"field-{row.key}", f"unset-{row.key}"):
            return row
    return None


class SettingsScreen(YyamaScreen):
    """The Settings tab: folders, theme, defaults, port, and the facts about this install."""

    TAB_ID = "settings"
    CSS_PATH = "settings.tcss"
    HELP = (
        "The settings of config.toml. Type a folder or a port and press Enter (or Ctrl+S) "
        "to save it; the rules of `yyama config set` apply, and a refusal says why. A choice "
        "is saved when you change it, and the theme applies at once. Unset (Ctrl+R, or the "
        "button of the row) returns the focused setting to its default. Tab moves to the next "
        "field. A folder change asks whether to move the files of the records to the new "
        "folder: Move (with progress in the bar above the footer; Ctrl+X cancels, and the "
        "setting then stays), Set the folder only (no file moves), or Cancel. A file that is "
        "in the new folder already with the same size is not copied again; a file with "
        "another size, a running server that uses a file, or too little space stops the "
        "move before it starts. A folder change is refused while a download runs."
    )
    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("ctrl+s", "save", "Save"),
        Binding("ctrl+r", "unset", "Unset"),
    ]

    def __init__(self) -> None:
        """Make the screen."""
        super().__init__()
        self._current: dict[SettingKey, Setting] = {}
        self._snapshot: SettingsSnapshot | None = None
        self._dirty: set[SettingKey] = set()
        self._shown: dict[SettingKey, str] = {}
        self._about_key: SettingKey | None = None
        self._loading = False

    # -- layout ---------------------------------------------------------------------------

    def compose_body(self) -> ComposeResult:
        """Make the panels with one row per setting, the status line and the action bar."""
        yield Static("Settings", classes="screen-title", markup=False)
        with VerticalScroll(id="columns"):
            with Vertical(id="left"):
                with Vertical(id="folders-panel", classes="panel"):
                    yield from self._row_widgets(ROWS[0])
                    yield from self._row_widgets(ROWS[1])
                    yield Static(_FOLDER_NOTE, id="folder-note", markup=False)
                with Vertical(id="general-panel", classes="panel"):
                    for row in ROWS[2:]:
                        yield from self._row_widgets(row)
            with Vertical(id="right"):
                with Vertical(id="about-panel", classes="panel"):
                    yield Static("", id="about-setting", markup=False)
                    with HorizontalGroup(id="about-now-row"):
                        yield Static("Now:", id="about-now-label", markup=False)
                        yield PathText(id="about-now")
                        yield Static("", id="about-now-mark", markup=False)
                with Vertical(id="installation-panel", classes="panel"), Grid(id="installation"):
                    yield Static("Data folder", classes="install-label", markup=False)
                    yield PathText(id="install-data")
                    yield Static("YYAMA_HOME", classes="install-label", markup=False)
                    yield PathText(id="install-env")
                    yield Static("Version", classes="install-label", markup=False)
                    yield Static("", id="install-version", markup=False)
        yield Static("", id="status", markup=False)
        yield ActionBar("ctrl+s", "ctrl+r")

    def _row_widgets(self, row: _Row) -> ComposeResult:
        with HorizontalGroup(classes="setting-row"):
            yield Static(row.label, classes="setting-label", markup=False)
            if row.kind in _FIXED_CHOICES:
                names = _FIXED_CHOICES[row.kind]
                yield ChoiceSelect(
                    [(name, name) for name in names],
                    id=f"field-{row.key}",
                    allow_blank=False,
                    value=names[0],
                    compact=True,
                )
            elif row.kind == "choice":
                yield ChoiceSelect(
                    [("(not set)", NOT_SET)],
                    id=f"field-{row.key}",
                    allow_blank=False,
                    compact=True,
                )
            else:
                yield Input(id=f"field-{row.key}", compact=True)
            yield Static("", id=f"status-{row.key}", classes="setting-status", markup=False)
            yield Button(
                Content("Unset"),
                id=f"unset-{row.key}",
                classes="setting-unset",
                compact=True,
                disabled=True,
            )

    def on_mount(self) -> None:
        """Set the panel titles, and read the settings."""
        for panel, title in (
            ("#folders-panel", "Folders"),
            ("#general-panel", "General"),
            ("#about-panel", "About this setting"),
            ("#installation-panel", "This installation"),
        ):
            self.query_one(panel).border_title = title
        self.transfers.finished.subscribe(self, self._on_transfer_finished)
        # The first read is in `on_screen_resume`, which runs when the tab is first shown.

    def on_screen_resume(self) -> None:
        """Read the settings again: the palette or the llama.cpp tab can have changed them."""
        super().on_screen_resume()
        self.load()

    # -- data -----------------------------------------------------------------------------

    def load(self) -> None:
        """Read the settings in a worker and show them.

        A newer call replaces a read that is in work: `run_blocking` drops the older one and
        always runs the handlers of the newest, so the newest state shows and `_loading` is
        always cleared. Textual sends the resume event twice when the tab first opens; the
        second read replaces the first.
        """
        self._loading = True
        self.run_blocking(
            self.services.settings.snapshot,
            self._loaded,
            on_error=self._load_failed,
            group="load",
        )

    def _end_load(self) -> None:
        self._loading = False

    def _loaded(self, snapshot: SettingsSnapshot) -> None:
        self.show_snapshot(snapshot)
        self._end_load()

    def _load_failed(self, error: YyamaError) -> None:
        show_error(self, error)
        self._end_load()

    def show_snapshot(self, snapshot: SettingsSnapshot) -> None:
        """Show the settings. A field that the user has changed and not saved keeps its text.

        Args:
            snapshot: What the screen shows.
        """
        self._snapshot = snapshot
        self._current = {item.key: item for item in snapshot.settings}
        for row in ROWS:
            self._show_row(row)
        home = str(snapshot.home)
        env = snapshot.home_env or "(not set)"
        self.query_one("#install-data", PathText).set_value(home)
        # The usual case is that both are the same folder: do not print it twice.
        self.query_one("#install-env", PathText).set_value(
            "same as the data folder" if snapshot.home_env == home else env
        )
        self.query_one("#install-version", Static).update(snapshot.version)
        self._show_about()
        self.refresh_bindings()

    def _choices(self, row: _Row, current: Setting) -> list[tuple[str, str]]:
        snapshot = self._snapshot
        if snapshot is None:
            return [("(not set)", NOT_SET)]
        names = snapshot.install_ids if row.key == "default_install" else snapshot.profile_names
        options = [("(not set)", NOT_SET), *((name, name) for name in names)]
        if current.value is not None and current.value not in names:
            # The setting names something that is gone. Show it, so the screen does not lie.
            options.append((f"{current.value} (missing)", current.value))
        return options

    def _show_row(self, row: _Row) -> None:
        setting = self._current.get(row.key)
        if setting is None:
            return
        field = self.query_one(f"#field-{row.key}")
        if isinstance(field, Input):
            # `_dirty` is set when the `Changed` message is handled, which can be after this
            # read ends. The text that this screen last put in is the safer proof of an edit.
            edited = field.value != self._shown.get(row.key, field.value)
            if row.key not in self._dirty and not edited:
                with self.prevent(Input.Changed):
                    field.value = setting.value or ""
                self._shown[row.key] = field.value
        elif isinstance(field, ChoiceSelect):
            # A programmatic change is not a choice of the user, so it must not save.
            with self.prevent(Select.Changed):
                if row.kind in _FIXED_CHOICES:
                    field.value = setting.value or _FIXED_CHOICES[row.kind][0]
                else:
                    field.set_options(self._choices(row, setting))
                    field.value = setting.value or NOT_SET
        marks_default = row.kind in ("folder", "text", "theme", "layout")
        self.query_one(f"#status-{row.key}", Static).update(
            "(default)" if marks_default and setting.is_default else ""
        )
        self.query_one(f"#unset-{row.key}", Button).disabled = setting.is_default

    # -- focus ----------------------------------------------------------------------------

    def _focused_row(self) -> _Row | None:
        node: DOMNode | None = self.focused
        while node is not None:
            row = _row_of(node.id)
            if row is not None:
                return row
            node = node.parent
        return None

    def on_descendant_focus(self, event: events.DescendantFocus) -> None:
        """Show the text of the focused setting, and update the keys.

        Args:
            event: The focus event.
        """
        row = _row_of(event.widget.id)
        if row is not None:
            self._about_key = row.key
            self._show_about()
        self.refresh_bindings()

    def _show_about(self) -> None:
        row = next((item for item in ROWS if item.key == self._about_key), ROWS[0])
        setting = self._current.get(row.key)
        if setting is None:
            return
        value = setting.value if setting.value is not None else "(not set)"
        mark = "  (default)" if setting.is_default and setting.value is not None else ""
        self.query_one("#about-setting", Static).update(f"{row.label}\n{row.about}\n")
        self.query_one("#about-now", PathText).set_value(value)
        self.query_one("#about-now-mark", Static).update(mark)

    # -- actions --------------------------------------------------------------------------

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        """Enable Save and Unset only while a setting field has the focus.

        Args:
            action: The action name.
            parameters: The action parameters.
        """
        row = self._focused_row()
        match action:
            case "save":
                return None if row is None else True
            case "unset":
                setting = None if row is None else self._current.get(row.key)
                return None if setting is None or setting.is_default else True
            case _:
                return True

    async def action_save(self) -> None:
        """Save the setting that has the focus."""
        row = self._focused_row()
        if row is not None:
            await self._save(row)

    async def action_unset(self) -> None:
        """Return the setting that has the focus to its default."""
        row = self._focused_row()
        if row is not None:
            self._unset(row)

    @on(Input.Changed)
    def _input_changed(self, event: Input.Changed) -> None:
        row = _row_of(event.input.id)
        if row is None:
            return
        saved = self._current.get(row.key)
        if saved is None:
            # The field has just been made, before the first read: nothing to compare with.
            return
        if event.value == (saved.value or ""):
            self._dirty.discard(row.key)
        else:
            self._dirty.add(row.key)

    @on(Input.Submitted)
    async def _input_submitted(self, event: Input.Submitted) -> None:
        row = _row_of(event.input.id)
        if row is not None:
            await self._save(row)

    @on(Select.Changed)
    async def _select_changed(self, event: Select.Changed) -> None:
        row = _row_of(event.select.id)
        saved = None if row is None else self._current.get(row.key)
        if row is None or saved is None or not isinstance(event.value, str):
            return
        # A select posts `Changed` when it is made, and the message can arrive after the first
        # read has put the stored value in. Only a value that the select still shows, and that
        # differs from the stored one, is a choice of the user. Saving anything else could
        # unset a setting or reset the theme by itself.
        if event.value != event.select.value or event.value == (saved.value or NOT_SET):
            return
        await self._save(row)

    @on(Button.Pressed, ".setting-unset")
    def _unset_pressed(self, event: Button.Pressed) -> None:
        row = _row_of(event.button.id)
        if row is not None:
            self._unset(row)

    # -- saving ---------------------------------------------------------------------------

    def _typed(self, row: _Row) -> str:
        field = self.query_one(f"#field-{row.key}")
        if isinstance(field, Input):
            return field.value.strip()
        if isinstance(field, ChoiceSelect):
            value = field.value
            return value if isinstance(value, str) else NOT_SET
        return ""

    def _refuse_during_transfer(self, row: _Row) -> bool:
        """Refuse a folder change while a download runs: its target path is fixed at its start."""
        if row.kind != "folder" or not self.transfers.busy:
            return False
        self._refused(
            row,
            YyamaError(
                "A download runs, so the folder cannot change now.",
                "Wait until it has ended, or cancel it with Ctrl+X.",
            ),
        )
        return True

    async def _save(self, row: _Row) -> None:
        value = self._typed(row)
        if row.kind == "theme":
            await self._apply_theme(row, value)
            return
        if row.kind == "choice" and value == NOT_SET:
            self._unset(row)
            return
        if self._refuse_during_transfer(row):
            return
        if value == "":
            hint = "Use Unset to return to the default."
            self._refused(row, YyamaError(f"Type a value for '{row.label}'.", hint))
            return
        if row.kind == "folder":
            self._offer_move(row, value)
            return
        self._store(row, value)

    def _unset(self, row: _Row) -> None:
        if self._refuse_during_transfer(row):
            return
        if row.kind == "folder":
            self._offer_move(row, None)
            return
        self._store(row, None)

    def _store(self, row: _Row, value: str | None) -> None:
        """Write a setting; None returns it to its default. No file moves."""
        settings = self.services.settings

        def work() -> SettingChange:
            return settings.unset(row.key) if value is None else settings.set(row.key, value)

        self.run_blocking(
            work,
            lambda change: self._saved(row, change),
            on_error=lambda error: self._refused(row, error),
            group=f"save-{row.key}",
        )

    # -- move of the files to a new folder ----------------------------------------------------

    def _offer_move(self, row: _Row, value: str | None) -> None:
        """Ask what to do with the files of the old folder, when it has files of the records."""
        settings = self.services.settings

        def offered(offer: MoveOffer | None) -> None:
            if offer is None:
                self._store(row, value)
                return

            def answered(answer: MoveAnswer | None) -> None:
                if answer == "move":
                    self._start_move(row, value)
                elif answer == "set":
                    self._store(row, value)

            app_of(self).push_screen(MoveDialog(offer), answered)

        self.run_blocking(
            lambda: settings.plan_move(row.key, value),
            offered,
            on_error=lambda error: self._refused(row, error),
            group=f"save-{row.key}",
        )

    def _start_move(self, row: _Row, value: str | None) -> None:
        settings = self.services.settings
        name = row.label.lower()

        def describe(result: MoveResult) -> str:
            text = f"{result.moved} files moved to {result.change.setting.value}."
            if result.not_deleted:
                text += (
                    f" {len(result.not_deleted)} original files could not be deleted; "
                    "delete them yourself."
                )
            return text

        job = TransferJob(
            kind="move",
            label=f"the files of the {name}",
            title=f"Move of the {name}",
            run=lambda context: settings.move(row.key, value, context),
            describe_success=describe,
            cancel_note=(
                "The setting was not changed, and the original files are complete. Files "
                "that were copied already stay in the new folder; a new move continues there."
            ),
        )
        try:
            self.transfers.start(job)
        except YyamaError as error:
            self._refused(row, error)
            return
        self._say("ok", f"The move of the {name} runs. Ctrl+X cancels it.", word="Started")

    def _on_transfer_finished(self, outcome: TransferOutcome) -> None:
        if outcome.kind != "move":
            return
        if outcome.status == "done":
            # The fields show the folder of the file, not the text that was typed.
            for row in ROWS:
                if row.kind == "folder":
                    self._dirty.discard(row.key)
                    self._shown.pop(row.key, None)
            self._say("ok", outcome.message)
        else:
            hint = "" if outcome.hint is None else f" {outcome.hint}"
            self._say("problem", f"{outcome.title}: {outcome.status}. {outcome.message}{hint}")
        self.load()

    async def _apply_theme(self, row: _Row, name: str) -> None:
        # The app applies the theme at once and stores it. The row follows without a read.
        await self.run_action(f"app.set_theme('{name}')")
        self._current[row.key] = Setting(row.key, name, False)
        self._show_row(row)
        self._show_about()
        self.refresh_bindings()
        self._say("ok", f"Theme: {name}. It applies at once and is stored.")

    def _saved(self, row: _Row, change: SettingChange) -> None:
        self._dirty.discard(row.key)
        self._shown.pop(row.key, None)
        self._current[row.key] = change.setting
        self._show_row(row)
        self._show_about()
        self.refresh_bindings()
        setting = change.setting
        value = setting.value if setting.value is not None else "(not set)"
        mark = " (default)" if setting.is_default and setting.value is not None else ""
        if row.kind != "folder":
            text = f"{row.label}: {value}{mark}."
            self._say("ok", text)
            show_info(self, text)
            return
        text = f"{row.label}: {value}{mark}. No files were moved."
        warning: str | None = None
        if change.missing > 0:
            warning = (
                f"{change.missing} of {change.total} {_RECORD_KIND[row.key]} records point to "
                f"a file or folder that is not in {value}. Copy the files there with the same "
                "subfolders, or set the folder back."
            )
        self._say("ok", text, warning)
        show_info(self, text)
        if warning is not None:
            show_warning(self, warning)

    def _refused(self, row: _Row, error: YyamaError) -> None:
        hint = "" if error.hint is None else f" {error.hint}"
        self._say("problem", f"Not saved. {row.label}: {error.message}{hint}")
        show_error(self, error)
        # A choice goes back to what is stored. A typed text stays, so a typo is not lost.
        if row.kind in ("theme", "layout", "choice"):
            self._show_row(row)

    def _say(
        self,
        kind: Literal["ok", "problem"],
        text: str,
        warning: str | None = None,
        *,
        word: str | None = None,
    ) -> None:
        glyphs = glyphs_for(self)
        word = word or ("Saved" if kind == "ok" else "Error")
        symbol = glyphs.ok if kind == "ok" else glyphs.problem
        lines = [f"{symbol} {word}: {text}"]
        if warning is not None:
            lines.append(f"{glyphs.problem} Warning: {warning}")
        self.query_one("#status", Static).update("\n".join(lines))

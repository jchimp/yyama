"""The llama.cpp tab (PRD 4.1, 5.1): the installs, install a release, set the default, remove.

The install runs on the app's `TransferManager`, not in this screen, so it goes on when the
user changes tabs and shows in the transfer bar of every tab. This screen also shows its
progress in place.
"""

from dataclasses import dataclass, field
from typing import ClassVar

from textual import on
from textual.app import ComposeResult
from textual.binding import Binding, BindingType
from textual.containers import Container, HorizontalGroup, Vertical
from textual.content import Content
from textual.screen import ModalScreen
from textual.widgets import Button, Checkbox, DataTable, Input, Select, Static

from yyama.core.errors import YyamaError
from yyama.core.schemas import Backend
from yyama.installer.install import InstallResult, RemoveResult
from yyama.tui.app_access import app_of
from yyama.tui.context import require_context
from yyama.tui.screens.base import YyamaScreen
from yyama.tui.services.installs import (
    InstallRequest,
    InstallRow,
    InstallsOverview,
    ReleaseInfo,
)
from yyama.tui.transfers import (
    ActiveTransfer,
    TransferContext,
    TransferJob,
    TransferOutcome,
    describe_transfer,
)
from yyama.tui.widgets.action_bar import ActionBar
from yyama.tui.widgets.controls import GlyphCheckbox, GlyphSelect
from yyama.tui.widgets.dialogs import ConfirmDialog
from yyama.tui.widgets.glyphs import Glyphs, glyphs_for
from yyama.tui.widgets.notice import show_error, show_info, show_warning
from yyama.tui.widgets.path_text import PathText
from yyama.tui.widgets.transfer_bar import progress_bar_text

LOOKUP_TITLE = "Release lookup"
"""Title of the transfer job that looks up a release. The screen does not show it as an install."""

PROGRESS_BAR_WIDTH = 30
REFRESH_SECONDS = 5.0
"""Time between two reads of the installs. A server can start or stop in another window, and
the "in use by" column must follow."""

_EMPTY_TEXT = (
    "No llama.cpp is installed yet.\n\n"
    "A server cannot start without one: yyama runs the llama-server program of a llama.cpp "
    "release. Install the newest release now. The build for this machine and its GPU is looked "
    "up first, and nothing is downloaded before you confirm.\n\n"
    "Next: pull a model on the Hugging Face tab, then make a profile."
)


def _relative_program(row: InstallRow) -> str:
    """Return the program of an install relative to its folder, as the record stores it."""
    try:
        return str(row.server.relative_to(row.folder))
    except ValueError:
        return str(row.server)


class InstallsTable(DataTable[str]):
    """The table of installs. A row key is the install id."""


class BackendSelect(GlyphSelect[Backend]):
    """The backend choice of the install form."""


@dataclass
class _PendingLookup:
    """A release lookup that runs for the install dialog.

    The transfer outcome carries only text, so the job thread puts its result here.
    """

    text: str
    found: list[ReleaseInfo] = field(default_factory=lambda: [])


class InstallDialog(ModalScreen[InstallRequest | None]):
    """The install form: tag, backend, force. Returns the request, or None for Cancel.

    The dialog looks up the release on the transfer manager, as an install-kind job, so that
    "one install at a time" holds from the first network call. It shows the backends that the
    release has for this machine, with the detected one chosen. Install is possible only after
    a lookup of the tag that is in the field.
    """

    DEFAULT_CSS = """
    InstallDialog {
        align: center middle;
    }
    InstallDialog > Vertical {
        width: 72;
        max-width: 100%;
        height: auto;
        border: round $primary;
        background: $surface;
        padding: 0 1;
    }
    InstallDialog.-ascii > Vertical {
        border: ascii $primary;
    }
    InstallDialog .dialog--title {
        text-style: bold;
        margin-bottom: 1;
    }
    InstallDialog .dialog--row {
        height: auto;
    }
    InstallDialog .dialog--label {
        width: 10;
    }
    InstallDialog .dialog--row > Input, InstallDialog .dialog--row > Select {
        width: 1fr;
    }
    InstallDialog #install-status {
        height: auto;
        min-height: 3;
        margin-top: 1;
        color: $text-muted;
    }
    InstallDialog .dialog--buttons {
        height: auto;
        align-horizontal: right;
        margin-top: 1;
    }
    InstallDialog .dialog--buttons Button {
        margin-left: 1;
    }
    """

    BINDINGS: ClassVar[list[BindingType]] = [Binding("escape", "cancel", "Cancel")]

    def __init__(self) -> None:
        """Make the dialog."""
        super().__init__()
        self._info: ReleaseInfo | None = None
        self._info_text = ""
        self._pending: _PendingLookup | None = None
        self._failure: str | None = None

    def compose(self) -> ComposeResult:
        """Make the fields, the status text and the buttons."""
        with Vertical():
            yield Static("Install llama.cpp", classes="dialog--title", markup=False)
            with HorizontalGroup(classes="dialog--row"):
                yield Static("Tag", classes="dialog--label", markup=False)
                yield Input(
                    id="tag",
                    compact=True,
                    placeholder="empty = the newest release",
                    max_length=64,
                )
            with HorizontalGroup(classes="dialog--row"):
                yield Static("Backend", classes="dialog--label", markup=False)
                # One placeholder choice: without `allow_blank=False`, the list gets a blank line
                # that is no backend. It is disabled, and replaced by the lookup.
                yield BackendSelect(
                    [("Looking up the release", "cpu")],
                    id="backend",
                    allow_blank=False,
                    compact=True,
                    disabled=True,
                )
            yield GlyphCheckbox(
                "Force: download again when this install exists", id="force", compact=True
            )
            yield Static("", id="install-status", markup=False)
            with HorizontalGroup(classes="dialog--buttons"):
                yield Button(Content("Look up"), id="lookup", compact=True)
                yield Button(Content("Install"), id="install", variant="primary", compact=True)
                yield Button(Content("[Esc] Cancel"), id="cancel", compact=True)

    def on_mount(self) -> None:
        """Look up the newest release at once, and follow the end of transfers."""
        context = require_context(self)
        self.set_class(context.ascii, "-ascii")
        context.transfers.finished.subscribe(self, self._on_finished)
        self.query_one("#tag", Input).focus()
        self._lookup()

    # -- lookup ---------------------------------------------------------------------------

    def _typed_tag(self) -> str:
        return self.query_one("#tag", Input).value.strip()

    def _lookup(self) -> None:
        if self._pending is not None:
            return
        context = require_context(self)
        installs = context.services.installs
        pending = _PendingLookup(self._typed_tag())
        tag = pending.text or None

        def run(transfer: TransferContext) -> ReleaseInfo:
            info = installs.lookup_release(tag, transfer)
            pending.found.append(info)
            return info

        job = TransferJob(
            kind="install",
            label=pending.text or "newest",
            title=LOOKUP_TITLE,
            run=run,
            describe_success=lambda info: (
                f"Release {info.tag} found. Backend detected: {info.detected}."
            ),
            cancel_note="Nothing was changed.",
        )
        try:
            context.transfers.start(job)
        except YyamaError as error:
            self._failure = error.message if error.hint is None else f"{error.message} {error.hint}"
            self._refresh()
            return
        self._failure = None
        self._pending = pending
        self._refresh()

    def _on_finished(self, outcome: TransferOutcome) -> None:
        pending = self._pending
        if pending is None or outcome.title != LOOKUP_TITLE:
            return
        self._pending = None
        if outcome.status == "done" and pending.found:
            self._info = pending.found[0]
            self._info_text = pending.text
            self._failure = None
            self._fill_backends(self._info)
        elif outcome.status == "cancelled":
            self._failure = "The lookup was cancelled."
        else:
            hint = "" if outcome.hint is None else f" {outcome.hint}"
            self._failure = f"{outcome.message}{hint}"
        self._refresh()
        if self._ready():
            self.query_one("#install", Button).focus()

    def _fill_backends(self, info: ReleaseInfo) -> None:
        select = self.query_one(BackendSelect)
        options: list[tuple[str, Backend]] = [(f"{info.detected} (detected)", info.detected)]
        options.extend((name, name) for name in info.backends if name != info.detected)
        # Changing the options must not count as a choice of the user.
        with self.prevent(Select.Changed):
            select.set_options(options)
            select.value = info.detected

    # -- state ----------------------------------------------------------------------------

    def _fresh(self) -> bool:
        """True when the lookup that is shown belongs to the tag that is in the field."""
        return self._info is not None and self._typed_tag() == self._info_text

    def _ready(self) -> bool:
        return self._fresh() and self._pending is None and self._chosen_backend() is not None

    def _chosen_backend(self) -> Backend | None:
        value = self.query_one(BackendSelect).value
        return value if isinstance(value, str) else None

    def _refresh(self) -> None:
        glyphs = glyphs_for(self)
        pending = self._pending
        fresh = self._fresh()
        self.query_one(BackendSelect).disabled = not fresh or pending is not None
        self.query_one("#install", Button).disabled = not self._ready()
        self.query_one("#lookup", Button).disabled = pending is not None or fresh
        status = self.query_one("#install-status", Static)
        if pending is not None:
            status.update(
                f"Looking up the release '{pending.text}' and the GPU."
                if pending.text
                else "Looking up the newest release and the GPU."
            )
        elif self._failure is not None:
            status.update(f"{glyphs.problem} Error: {self._failure}")
        elif self._info is not None and fresh:
            status.update(self._describe(self._info, glyphs))
        else:
            status.update("Press Enter in the tag field to look up this release.")

    def _describe(self, info: ReleaseInfo, glyphs: Glyphs) -> str:
        release = f"Release {info.tag}"
        if info.pointed_from is not None:
            release += f", the build that release {info.pointed_from} points to"
        lines = [f"{glyphs.ok} {release}. Detected backend: {info.detected}. {info.reason}"]
        backend = self._chosen_backend()
        if backend is not None:
            install_id = f"{info.tag}-{backend}"
            force = self.query_one("#force", Checkbox).value
            if install_id in info.installed and not force:
                lines.append(
                    f"'{install_id}' is installed already. Tick Force to download it again."
                )
            elif install_id in info.installed:
                lines.append(f"'{install_id}' is replaced when the new one is ready.")
            else:
                lines.append(f"The install gets the id '{install_id}'.")
        return "\n".join(lines)

    # -- events ---------------------------------------------------------------------------

    @on(Input.Changed, "#tag")
    def _tag_changed(self) -> None:
        self._failure = None
        self._refresh()

    @on(Input.Submitted, "#tag")
    def _tag_submitted(self) -> None:
        if self._ready():
            self._submit()
        else:
            self._lookup()

    @on(Select.Changed, "#backend")
    @on(Checkbox.Changed, "#force")
    def _choice_changed(self) -> None:
        self._refresh()

    @on(Button.Pressed, "#lookup")
    def _lookup_pressed(self) -> None:
        self._lookup()

    @on(Button.Pressed, "#install")
    def _install_pressed(self) -> None:
        self._submit()

    @on(Button.Pressed, "#cancel")
    def _cancel_pressed(self) -> None:
        self.action_cancel()

    def _submit(self) -> None:
        info = self._info
        backend = self._chosen_backend()
        if info is None or backend is None or not self._ready():
            return
        force = self.query_one("#force", Checkbox).value
        # The tag of the release that has the binaries: the install then gets the very build
        # that the backends on this form belong to, also when "newest" has moved on.
        self.dismiss(InstallRequest(tag=info.tag, backend=backend, force=force))

    def action_cancel(self) -> None:
        """Close the dialog with no request. A lookup that runs is cancelled."""
        if self._pending is not None:
            self._pending = None
            require_context(self).transfers.cancel("install")
        self.dismiss(None)


def _describe_install(result: InstallResult) -> str:
    install_id = result.install.id
    if result.status == "exists":
        return f"'{install_id}' is installed already. Nothing was changed."
    if result.became_default:
        return f"Installed llama.cpp '{install_id}'. It is the default install."
    return f"Installed llama.cpp '{install_id}'. The default install did not change."


def _removal_detail(plan: RemoveResult) -> str:
    lines = [
        "This folder is deleted with everything in it:"
        if plan.dir_exists
        else "The folder is gone already. Only the record is removed:",
        str(plan.dir),
    ]
    if plan.was_default:
        lines.append("It is the default install. No default is set after the removal.")
    lines.append("Profiles that name this install cannot start until they get another one.")
    return "\n".join(lines)


class LlamaCppScreen(YyamaScreen):
    """The llama.cpp tab: the installs, with install, set default and remove."""

    TAB_ID = "llama-cpp"
    CSS_PATH = "llama_cpp.tcss"
    HELP = (
        "The llama.cpp installs: prebuilt releases of ggml-org/llama.cpp, one folder each. "
        "Install downloads a release after you pick the tag and the backend. The default "
        "install is used by profiles that name none. An install that a running server uses "
        "cannot be removed. The install goes on when you change the tab, and its progress "
        "shows on every tab."
    )
    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("i", "install", "Install"),
        Binding("f", "make_default", "Set default"),
        Binding("d", "remove", "Remove"),
        Binding("x", "cancel_install", "Cancel install"),
        Binding("u", "refresh", "Refresh"),
    ]

    def __init__(self) -> None:
        """Make the screen."""
        super().__init__()
        self._overview: InstallsOverview | None = None
        self._loading = False
        self._load_again = False

    def compose_body(self) -> ComposeResult:
        """Make the title, the table with its empty state, the details, and the action bar."""
        yield Static("llama.cpp", id="summary", classes="screen-title", markup=False)
        with Container(id="panels"):
            with Vertical(id="installs-panel", classes="panel"):
                yield InstallsTable(id="installs", cursor_type="row", zebra_stripes=True)
                with Vertical(id="empty"):
                    yield Static(_EMPTY_TEXT, markup=False)
                    yield Button(
                        Content("[i] Install llama.cpp"),
                        id="empty-install",
                        action="screen.install",
                        variant="primary",
                    )
            with Vertical(id="side"):
                with Vertical(id="details-panel", classes="panel"):
                    yield Static("", id="details-title", markup=False)
                    with HorizontalGroup(id="folder-row"):
                        yield Static("Folder:", id="folder-label", markup=False)
                        yield PathText(id="folder")
                    yield Static("", id="details", markup=False)
                with Vertical(id="progress-panel", classes="panel"):
                    yield Static("", id="progress-head", markup=False)
                    yield Static("", id="progress-bar", markup=False)
        yield ActionBar("i", "f", "d", "x", "u")

    def on_mount(self) -> None:
        """Set up the table, follow the transfers, and read the installs."""
        self.query_one("#installs-panel").border_title = "Installs"
        self.query_one("#details-panel").border_title = "Selected install"
        self.query_one("#progress-panel").border_title = "Install in progress"
        table = self.query_one(InstallsTable)
        for label in ("Default", "ID", "Tag", "Backend", "Installed", "In use by"):
            table.add_column(label)
        self.query_one("#empty").display = False
        self.query_one("#progress-panel").display = False
        self.transfers.changed.subscribe(self, self._on_transfers_changed)
        self.transfers.finished.subscribe(self, self._on_transfer_finished)
        self.set_interval(REFRESH_SECONDS, self._tick, name="installs-refresh")
        # The first read is in `on_screen_resume`, which runs when the tab is first shown.
        self._show_progress()

    def on_screen_resume(self) -> None:
        """Read the installs again: the user can come back after a change elsewhere."""
        super().on_screen_resume()
        self.load()

    # -- data -----------------------------------------------------------------------------

    def load(self) -> None:
        """Read the installs in a worker and show them.

        One read runs at a time. A call during a read asks for one more read when it ends, so
        the newest state always shows, and no worker is cancelled before it has started.
        """
        if self._loading:
            self._load_again = True
            return
        self._loading = True
        self.run_blocking(
            self.services.installs.overview,
            self._loaded,
            on_error=self._load_failed,
            group="load",
            exclusive=False,
        )

    def _end_load(self) -> None:
        self._loading = False
        if self._load_again:
            self._load_again = False
            self.load()

    def _loaded(self, overview: InstallsOverview) -> None:
        self.show_overview(overview)
        self._end_load()

    def _load_failed(self, error: YyamaError) -> None:
        show_error(self, error)
        self._end_load()

    def _tick(self) -> None:
        # Only while this tab is the one on the screen: no work for a tab nobody sees.
        if self.is_current:
            self.load()

    def show_overview(self, overview: InstallsOverview) -> None:
        """Show the installs. The selection stays on the same install when it still exists.

        Args:
            overview: The installs.
        """
        previous = self._selected_id()
        self._overview = overview
        glyphs = glyphs_for(self)
        table = self.query_one(InstallsTable)
        table.clear()
        for row in overview.rows:
            install = row.install
            servers = ", ".join(f"{item.name} :{item.port}" for item in row.used_by)
            table.add_row(
                f"{glyphs.ok} yes" if row.is_default else "",
                install.id,
                install.tag,
                install.backend,
                install.installed_at.astimezone().strftime("%Y-%m-%d %H:%M"),
                servers or "-",
                key=install.id,
            )
        ids = [row.install.id for row in overview.rows]
        if previous in ids:
            table.move_cursor(row=ids.index(previous), animate=False)
        empty = not overview.rows
        table.display = not empty
        self.query_one("#empty").display = empty
        self.query_one("#details-panel").display = not empty
        count = len(overview.rows)
        word = "install" if count == 1 else "installs"
        default = overview.default_install or "none"
        self.query_one("#summary", Static).update(
            f"llama.cpp   {count} {word}   default: {default}"
        )
        self._show_details()
        self.refresh_bindings()

    def _selected_row(self) -> InstallRow | None:
        overview = self._overview
        # The footer asks for the state of the actions before the body of the screen exists.
        if overview is None or not self.query(InstallsTable):
            return None
        table = self.query_one(InstallsTable)
        if table.row_count == 0:
            return None
        index = table.cursor_row
        return overview.rows[index] if 0 <= index < len(overview.rows) else None

    def _selected_id(self) -> str | None:
        row = self._selected_row()
        return None if row is None else row.install.id

    @on(DataTable.RowHighlighted)
    def _row_highlighted(self) -> None:
        self._show_details()
        self.refresh_bindings()

    def _show_details(self) -> None:
        row = self._selected_row()
        title = self.query_one("#details-title", Static)
        folder = self.query_one("#folder", PathText)
        details = self.query_one("#details", Static)
        self.query_one("#folder-row").display = row is not None
        if row is None:
            title.update("")
            folder.set_value("")
            details.update("")
            return
        glyphs = glyphs_for(self)
        title.update(
            f"{row.install.id}   {glyphs.ok} default" if row.is_default else row.install.id
        )
        folder.set_value(str(row.folder))
        if row.used_by:
            names = ", ".join(f"{item.name} (port {item.port})" for item in row.used_by)
            used = f"In use by: {names}"
        else:
            used = "In use by: no running server"
        missing = [] if row.folder_exists else [f"{glyphs.problem} The folder is missing."]
        # The record stores the program relative to the folder, so the folder is not repeated.
        program = f"Program: {_relative_program(row)}"
        details.update("\n".join([program, used, *missing]))

    # -- transfers ------------------------------------------------------------------------

    def _install_active(self) -> ActiveTransfer | None:
        return self.transfers.active("install")

    def _on_transfers_changed(self, data: None) -> None:
        del data
        # The call to action of the empty state must not start a second install.
        self.query_one("#empty-install", Button).disabled = self._install_active() is not None
        self._show_progress()
        self.refresh_bindings()

    def _on_transfer_finished(self, outcome: TransferOutcome) -> None:
        if outcome.kind == "install" and outcome.title != LOOKUP_TITLE:
            self.load()

    def _show_progress(self) -> None:
        active = self._install_active()
        panel = self.query_one("#progress-panel")
        if active is None or active.title == LOOKUP_TITLE:
            panel.display = False
            return
        panel.display = True
        fraction = None if active.progress is None else active.progress.fraction
        self.query_one("#progress-head", Static).update(describe_transfer(active))
        self.query_one("#progress-bar", Static).update(
            progress_bar_text(fraction, PROGRESS_BAR_WIDTH, glyphs_for(self))
        )

    # -- actions --------------------------------------------------------------------------

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        """Disable the actions that do not apply now.

        Args:
            action: The action name.
            parameters: The action parameters.
        """
        row = self._selected_row()
        active = self._install_active()
        match action:
            case "install":
                return None if active is not None else True
            case "make_default":
                return None if row is None or row.is_default else True
            case "remove":
                return None if row is None else True
            case "cancel_install":
                return None if active is None or active.cancelling else True
            case _:
                return True

    def action_install(self) -> None:
        """Open the install form."""
        if self._install_active() is not None:
            show_warning(
                self,
                "One install at a time. Wait until it has ended, or cancel it with x.",
                title="An install runs",
            )
            return
        app_of(self).push_screen(InstallDialog(), self._install_chosen)

    def _install_chosen(self, request: InstallRequest | None) -> None:
        if request is None:
            return
        installs = self.services.installs
        install_id = f"{request.tag}-{request.backend}"
        job = TransferJob(
            kind="install",
            label=install_id,
            title=f"Install of '{install_id}'",
            run=lambda context: installs.install(request, context),
            describe_success=_describe_install,
            cancel_note="Nothing was installed. The files that were downloaded are removed.",
        )
        try:
            self.transfers.start(job)
        except YyamaError as error:
            show_error(self, error)
            return
        show_info(self, f"Installing '{install_id}'. It goes on when you change the tab.")

    def action_cancel_install(self) -> None:
        """Cancel the install that runs."""
        if not self.transfers.cancel("install"):
            show_info(self, "No install runs.")

    def action_refresh(self) -> None:
        """Read the installs again."""
        self.load()

    def action_make_default(self) -> None:
        """Make the selected install the default."""
        install_id = self._selected_id()
        if install_id is None:
            return
        installs = self.services.installs
        self.run_blocking(
            lambda: installs.set_default(install_id),
            lambda _: self._made_default(install_id),
            group="default",
        )

    def _made_default(self, install_id: str) -> None:
        show_info(self, f"'{install_id}' is the default install. Profiles that name none use it.")
        self.load()

    def action_remove(self) -> None:
        """Ask whether to remove the selected install. A live server that uses it refuses."""
        install_id = self._selected_id()
        if install_id is None:
            return
        installs = self.services.installs
        # The plan runs first: it refuses an install that a live server uses, before any question.
        self.run_blocking(
            lambda: installs.plan_removal(install_id), self._ask_remove, group="remove"
        )

    def _ask_remove(self, plan: RemoveResult) -> None:
        install_id = plan.install.id

        def answered(confirmed: bool | None) -> None:
            if confirmed:
                self._remove(install_id)

        app_of(self).push_screen(
            ConfirmDialog(
                f"Remove the llama.cpp install '{install_id}'?",
                detail=_removal_detail(plan),
                yes_label="Remove",
            ),
            answered,
        )

    def _remove(self, install_id: str) -> None:
        installs = self.services.installs

        def removed(result: RemoveResult) -> None:
            note = (
                " It was the default. No default install is set now." if result.was_default else ""
            )
            show_info(self, f"Removed the llama.cpp install '{install_id}'.{note}")
            self.load()

        def failed(error: YyamaError) -> None:
            # A server can have started since the question: show why, and read the list again.
            show_error(self, error)
            self.load()

        self.run_blocking(
            lambda: installs.remove(install_id), removed, on_error=failed, group="remove"
        )

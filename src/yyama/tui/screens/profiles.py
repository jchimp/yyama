"""The Profiles tab (PRD 4.4, 5.1): list, details, form, rename, delete, default, start.

The form is `profiles_form.ProfileFormScreen`. The pure parts (checks, change of the form texts
into a profile) are in `profiles_model`; the extra-argument line is in `profiles_args`.
"""

from dataclasses import dataclass
from typing import ClassVar, cast

from textual import on
from textual.app import ComposeResult
from textual.binding import Binding, BindingType
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.widgets import DataTable, Static

from yyama.core.errors import YyamaError
from yyama.core.schemas import Profile
from yyama.tui.app_access import app_of
from yyama.tui.context import is_ascii
from yyama.tui.screens.base import YyamaScreen
from yyama.tui.screens.dashboard import StartProfileTask
from yyama.tui.screens.profiles_args import format_arg_line
from yyama.tui.screens.profiles_form import ProfileFormScreen
from yyama.tui.screens.profiles_model import (
    ListItem,
    list_items,
    name_error,
    settings_text,
)
from yyama.tui.services.profiles import DeletePlan, FormChoices, ProfileList, RenameResult
from yyama.tui.widgets.action_bar import ActionBar
from yyama.tui.widgets.dialogs import ConfirmDialog, TextInputDialog
from yyama.tui.widgets.glyphs import glyphs_for
from yyama.tui.widgets.notice import show_error, show_info, show_warning


def _shorten(text: str, limit: int, *, ascii_mode: bool) -> str:
    """Cut a text to `limit` characters, so that one long message cannot widen a column."""
    first = text.splitlines()[0] if text else ""
    if len(first) <= limit and first == text:
        return first
    mark = "..." if ascii_mode else "…"
    return first[: limit - len(mark)] + mark


@dataclass(frozen=True)
class NewProfileTask:
    """A task from another screen for this tab: open the form for a new profile with this model.

    Send it with `go_to("profiles", NewProfileTask(...))`. `ProfilesScreen.on_task` handles it.
    """

    model: str
    """The alias of the model."""


@dataclass(frozen=True)
class _Loaded:
    """What one read of the list gives."""

    listing: ProfileList
    model_count: int | None
    """Number of local model files, or None when the records could not be read."""


@dataclass(frozen=True)
class _FormData:
    """What the form needs, read in one worker."""

    choices: FormChoices
    listing: ProfileList
    current: Profile | None


class ProfilesScreen(YyamaScreen):
    """The Profiles tab."""

    TAB_ID = "profiles"
    CSS_PATH = "profiles.tcss"
    HELP = (
        "A profile is a model with the settings to run it. Select one to see its settings and "
        "the llama-server arguments that it gives. n makes a profile; e (or Enter) changes one. "
        "The form has one field for each common llama-server flag. An empty field is not "
        "passed, so llama-server uses its own default. Start opens the Dashboard and starts the "
        "profile there."
    )
    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("n", "new", "New"),
        Binding("e", "edit", "Edit"),
        Binding("r", "rename", "Rename"),
        Binding("d", "delete", "Delete"),
        Binding("f", "default", "Default"),
        Binding("s", "start", "Start"),
        # Hidden from the footer: it is rarely needed and the footer is short at 80 columns.
        Binding("u", "refresh", "Reload", show=False),
    ]

    def __init__(self) -> None:
        """Make the screen."""
        super().__init__()
        self._items: list[ListItem] = []
        self._selected_name: str | None = None
        self._form_open = False
        self._loaded_once = False
        # One read at a time. A second request while one runs is remembered and done after it:
        # an exclusive worker would cancel the first before it starts.
        self._loading = False
        self._load_again = False

    # --- layout -----------------------------------------------------------------------------

    def compose_body(self) -> ComposeResult:
        """Make the list, the details panel and the action bar."""
        yield Static("Profiles", classes="screen-title", markup=False)
        with Horizontal(id="panels"):
            list_panel = Vertical(id="list-panel")
            list_panel.border_title = "Profiles"
            with list_panel:
                yield DataTable[str](id="profiles", cursor_type="row", zebra_stripes=True)
                yield Static("", id="empty", markup=False)
                yield Static("", id="summary", markup=False)
            details_panel = VerticalScroll(id="details-panel")
            details_panel.border_title = "Selected profile"
            with details_panel:
                yield Static("", id="details", markup=False)
        yield ActionBar("n", "e", "r", "d", "f", "s", "u")

    def on_mount(self) -> None:
        """Make the columns and read the profiles."""
        self.set_class(is_ascii(self), "-ascii")
        table = self._table()
        table.add_columns("Status", "Name", "Model", "Port", "Context", "GPU layers")
        self.load()

    def _table(self) -> DataTable[str]:
        # `query_one` cannot check a subscripted generic, so the type is stated here.
        return cast("DataTable[str]", self.query_one("#profiles", DataTable))

    def on_screen_resume(self) -> None:
        """Read the list again: the Dashboard can have started or stopped a server."""
        # Not at the first resume: `on_mount` reads the list, and a second read would cancel it.
        if self._loaded_once:
            self.load()

    # --- list -------------------------------------------------------------------------------

    def load(self) -> None:
        """Read the profiles again, keeping the selection."""
        if self._loading:
            self._load_again = True
            return
        self._loading = True
        profiles = self.services.profiles

        def read() -> _Loaded:
            listing = profiles.list_profiles()
            try:
                count: int | None = len(profiles.form_choices().models)
            except YyamaError:
                count = None
            return _Loaded(listing, count)

        self.run_blocking(
            read, self._show_list, on_error=self._load_failed, group="load", exclusive=False
        )

    def _load_failed(self, error: YyamaError) -> None:
        self._loading = False
        self._load_again = False
        show_error(self, error)

    def _show_list(self, loaded: _Loaded) -> None:
        self._loaded_once = True
        self._loading = False
        if self._load_again:
            self._load_again = False
            self.load()
        listing = loaded.listing
        items = list_items(listing.rows, listing.broken)
        self._items = items
        table = self._table()
        glyphs = glyphs_for(self)
        table.clear()
        for item in items:
            if item.row is not None:
                profile = item.row.profile
                status = (
                    f"{glyphs.running} running" if item.row.running else f"{glyphs.stopped} stopped"
                )
                name = f"{profile.name} (default)" if item.row.is_default else profile.name
                cells = (
                    status,
                    name,
                    profile.model,
                    "auto" if profile.port is None else str(profile.port),
                    "default" if profile.ctx_size is None else str(profile.ctx_size),
                    "default" if profile.gpu_layers is None else str(profile.gpu_layers),
                )
            else:
                assert item.broken is not None
                cells = (
                    f"{glyphs.problem} unreadable",
                    item.name,
                    _shorten(item.broken.error, 30, ascii_mode=is_ascii(self)),
                    "",
                    "",
                    "",
                )
            table.add_row(*cells, key=item.name)
        names = [item.name for item in items]
        wanted = self._selected_name if self._selected_name in names else None
        if wanted is None and names:
            wanted = names[0]
        self._selected_name = wanted
        if wanted is not None:
            table.move_cursor(row=names.index(wanted))
        has_items = bool(items)
        table.display = has_items
        empty = self.query_one("#empty", Static)
        empty.display = not has_items
        empty.update(self._empty_text(loaded.model_count))
        self._show_selection()

    def _empty_text(self, model_count: int | None) -> str:
        text = (
            "No profiles yet.\n\n"
            "A profile is a model with the settings to run it. Press n to make one."
        )
        if model_count == 0:
            text += (
                "\n\nThere is no model file either. Get one on the Hugging Face tab (key 2) first."
            )
        return text

    def _selected(self) -> ListItem | None:
        for item in self._items:
            if item.name == self._selected_name:
                return item
        return None

    @on(DataTable.RowHighlighted)
    def _row_highlighted(self, event: DataTable.RowHighlighted) -> None:
        event.stop()
        key = event.row_key.value
        if key is not None and key != self._selected_name:
            self._selected_name = key
            self._show_selection()

    @on(DataTable.RowSelected)
    def _row_selected(self, event: DataTable.RowSelected) -> None:
        event.stop()
        self.action_edit()

    def _show_selection(self) -> None:
        item = self._selected()
        details = self.query_one("#details", Static)
        summary = self.query_one("#summary", Static)
        if item is None:
            details.update("No profile is selected.")
            summary.update("")
        else:
            details.update(self._details_text(item))
            summary.update(self._summary_text(item))
        self.refresh_bindings()

    def _summary_text(self, item: ListItem) -> str:
        """Return a line for the narrow layout, which has no details panel."""
        if item.broken is not None:
            return f"{item.name}: {item.broken.error}"
        assert item.row is not None
        profile = item.row.profile
        host = f"{profile.host}:{profile.port if profile.port is not None else 'auto'}"
        return f"{profile.name}: {host}, {settings_text(profile)}"

    def _details_text(self, item: ListItem) -> str:
        if item.broken is not None:
            return (
                f"{item.name}\n\nThis file cannot be read:\n{item.broken.error}\n\n"
                f"File: {item.broken.file}\n\n"
                "It cannot start or be edited here. Delete it (d), or repair the file by hand."
            )
        assert item.row is not None
        profile = item.row.profile
        glyphs = glyphs_for(self)
        marks = [f"{glyphs.running} running" if item.row.running else f"{glyphs.stopped} stopped"]
        if item.row.is_default:
            marks.append("default")
        flags = ", ".join(f"{key} {value}" for key, value in profile.flags.items())
        port = profile.port if profile.port is not None else "auto"
        rows = (
            ("Name", f"{profile.name} ({', '.join(marks)})"),
            ("Model", profile.model),
            ("Projector", profile.mmproj or "(none)"),
            ("Draft model", profile.draft_model or "(none)"),
            ("llama.cpp", profile.install or "(default install)"),
            ("Listens on", f"{profile.host}:{port}"),
            ("Context size", "(default)" if profile.ctx_size is None else str(profile.ctx_size)),
            ("GPU layers", "(default)" if profile.gpu_layers is None else str(profile.gpu_layers)),
            ("Threads", "(default)" if profile.threads is None else str(profile.threads)),
            ("Flags", flags or "(none)"),
            ("Extra args", format_arg_line(profile.extra_args) or "(none)"),
        )
        lines = [f"{label:<13}{value}" for label, value in rows]
        arguments = format_arg_line(self.services.profiles.preview(profile))
        return "\n".join([*lines, "", "llama-server arguments:", f"llama-server {arguments}"])

    # --- actions ----------------------------------------------------------------------------

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        """Disable the actions that need a profile when none can be used.

        Args:
            action: The action name.
            parameters: The action parameters.
        """
        del parameters
        item = self._selected()
        if action in ("edit", "rename", "default"):
            return True if item is not None and item.row is not None else None
        if action == "start":
            # A running profile is started already: Start would only fail on the Dashboard.
            usable = item is not None and item.row is not None and not item.row.running
            return True if usable else None
        if action == "delete":
            return True if item is not None else None
        return True

    def action_refresh(self) -> None:
        """Read the profiles again."""
        self.load()

    def action_new(self) -> None:
        """Open the form for a new profile."""
        self._open_form(None, None)

    def action_edit(self) -> None:
        """Open the form for the selected profile."""
        item = self._selected()
        if item is not None and item.row is not None:
            self._open_form(item.name, None)

    def on_task(self, task: object) -> None:
        """Open the form for a new profile with the model that another tab chose.

        Args:
            task: A `NewProfileTask`.
        """
        if isinstance(task, NewProfileTask):
            self._open_form(None, task.model)

    def _open_form(self, name: str | None, preset_model: str | None) -> None:
        if self._form_open:
            return
        profiles = self.services.profiles

        def read() -> _FormData:
            choices = profiles.form_choices()
            listing = profiles.list_profiles()
            return _FormData(choices, listing, None if name is None else profiles.get(name))

        def done(data: _FormData) -> None:
            if name is None and not data.choices.models:
                show_warning(
                    self,
                    "There is no model file yet. Get one on the Hugging Face tab (key 2), then "
                    "press n again.",
                )
                return
            if self._form_open:
                return
            self._form_open = True
            taken = tuple(row.profile.name for row in data.listing.rows) + tuple(
                item.name for item in data.listing.broken
            )
            was_running = name is not None and any(
                row.running for row in data.listing.rows if row.profile.name == name
            )

            def closed(saved: str | None) -> None:
                self._form_open = False
                if saved is None:
                    return
                if name is None:
                    show_info(self, f"Created the profile '{saved}'. Press s to start it.")
                elif was_running:
                    show_info(
                        self,
                        f"Saved the profile '{saved}'. Its server runs with the old settings "
                        "until it is started again.",
                    )
                else:
                    show_info(self, f"Saved the profile '{saved}'.")
                self._selected_name = saved
                self.load()

            app_of(self).push_screen(
                ProfileFormScreen(
                    data.choices,
                    current=data.current,
                    taken_names=taken,
                    preset_model=preset_model,
                ),
                closed,
            )

        self.run_blocking(read, done, group="form")

    def action_rename(self) -> None:
        """Ask for a new name for the selected profile, then rename it."""
        item = self._selected()
        if item is None or item.row is None:
            return
        old = item.name
        if item.row.running:
            show_error(
                self,
                YyamaError(
                    f"Cannot rename the profile '{old}': a running server was started from it.",
                    f"Stop it first: yyama stop {old}",
                ),
            )
            return
        others = tuple(other.name for other in self._items if other.name != old)

        def validate(text: str) -> str | None:
            if text.strip() == old:
                return "Type a name that is not the same."
            return name_error(text.strip(), others)

        def answered(text: str | None) -> None:
            if text is None:
                return
            new = text.strip()
            profiles = self.services.profiles
            self.run_blocking(
                lambda: profiles.rename(old, new),
                lambda result: self._renamed(old, result),
                group="action",
            )

        app_of(self).push_screen(
            TextInputDialog(
                f"New name for the profile '{old}'",
                value=old,
                validate=validate,
                submit_label="Rename",
            ),
            answered,
        )

    def _renamed(self, old: str, result: RenameResult) -> None:
        note = " It is still the default." if result.default_updated else ""
        show_info(self, f"Renamed '{old}' to '{result.profile.name}'.{note}")
        self._selected_name = result.profile.name
        self.load()

    def action_delete(self) -> None:
        """Check that the selected profile can go, ask, then delete it."""
        item = self._selected()
        if item is None:
            return
        name = item.name
        profiles = self.services.profiles

        def planned(plan: DeletePlan) -> None:
            lines = [f"This file is deleted: {plan.file}"]
            if plan.was_default:
                lines.append(f"'{name}' is the default profile. After this, there is no default.")
            lines.append("The model, the llama.cpp install and the server log are not removed.")

            def answered(confirmed: bool | None) -> None:
                if confirmed:
                    self.run_blocking(
                        lambda: profiles.delete(name),
                        lambda _: self._deleted(name),
                        group="action",
                    )

            app_of(self).push_screen(
                ConfirmDialog(
                    f"Delete the profile '{name}'?", detail="\n".join(lines), yes_label="Delete"
                ),
                answered,
            )

        # The check comes first: a running profile is refused before any question.
        self.run_blocking(lambda: profiles.plan_delete(name), planned, group="action")

    def _deleted(self, name: str) -> None:
        show_info(self, f"Deleted the profile '{name}'.")
        self.load()

    def action_default(self) -> None:
        """Make the selected profile the default."""
        item = self._selected()
        if item is None or item.row is None:
            return
        name = item.name
        profiles = self.services.profiles
        self.run_blocking(
            lambda: profiles.set_default(name), lambda _: self._made_default(name), group="action"
        )

    def _made_default(self, name: str) -> None:
        show_info(self, f"'{name}' is the default profile.")
        self.load()

    def action_start(self) -> None:
        """Open the Dashboard and ask it to start the selected profile."""
        item = self._selected()
        if item is not None and item.row is not None and not item.row.running:
            self.go_to("dashboard", StartProfileTask(item.name))

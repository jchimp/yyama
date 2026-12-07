"""The Files tab (PRD 4.3, 5.1): the local GGUF files, their details, rename and remove."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import ClassVar, cast

from rich.text import Text
from textual import on
from textual.app import ComposeResult
from textual.binding import Binding, BindingType
from textual.containers import Grid, HorizontalGroup, Vertical, VerticalScroll
from textual.widgets import DataTable, Static

from yyama.core.errors import YyamaError
from yyama.core.schemas import check_name
from yyama.files.display import format_size
from yyama.tui.app_access import app_of
from yyama.tui.screens.base import YyamaScreen
from yyama.tui.screens.profiles import NewProfileTask
from yyama.tui.services import Services
from yyama.tui.services.files import FileUsage, ModelEntry, RemovalPlan, RenameResult, ScanResult
from yyama.tui.widgets.action_bar import ActionBar
from yyama.tui.widgets.dialogs import ConfirmDialog, TextInputDialog
from yyama.tui.widgets.glyphs import ASCII, Glyphs, glyphs_for
from yyama.tui.widgets.notice import error_text, show_error, show_info, show_warning
from yyama.tui.widgets.path_text import PathText

NOT_AVAILABLE = "n/a"
"""Shown for a value that the file does not give, as everywhere in yyama."""
LOCAL = "local"
"""The source of a file that the user copied in."""
MAX_LISTED_FILES = 4
"""Files that the remove question lists one by one; the rest is counted."""
MIN_SOURCE_WIDTH = 20
"""The least room that the Source column needs to be useful. It takes more when there is room."""
MAX_NAMED_NEW_FILES = 3
"""New aliases that the notice of a scan names; the rest is counted."""


@dataclass(frozen=True)
class Loaded:
    """The result of one read of the models folder."""

    folder: str
    entries: list[ModelEntry]
    scan: ScanResult | None
    """None when the folder was not scanned."""


def load(services: Services, *, scan: bool) -> Loaded:
    """Read the models folder, and the records. Blocks: call it from a worker.

    Args:
        services: The services of the app.
        scan: Give a record to each file that has none first.

    Raises:
        YyamaError: A file of the data folder is not valid.
    """
    result = services.files.scan() if scan else None
    return Loaded(str(services.files.models_dir()), services.files.list_files(), result)


def kind_label(entry: ModelEntry) -> str:
    """Return the kind of a file as a word."""
    return "projector" if entry.model.kind == "mmproj" else "model"


def quantization(entry: ModelEntry) -> str:
    """Return the quantization: the label that was pulled, else the one in the file."""
    source = entry.model.source
    pulled = source.quant if source is not None else None
    return pulled or entry.model.quantization or NOT_AVAILABLE


def status_text(entry: ModelEntry, glyphs: Glyphs) -> str:
    """Return the status with a symbol and a word, so that color is not the only sign."""
    symbol = glyphs.problem if entry.missing else glyphs.ok
    return f"{symbol} {entry.status}"


@dataclass(frozen=True)
class Column:
    """One column of the table."""

    label: str
    right: bool
    """Right-aligned: the numbers."""
    priority: int
    """Columns with a lower number stay when the table is narrow."""
    cell: Callable[[ModelEntry, Glyphs], str]
    min_width: int = 0
    """Not 0: the column can be cut to this width, and it takes the room that is left over."""


def shorten(text: str, width: int, glyphs: Glyphs) -> str:
    """Cut a text to `width` characters with an ellipsis; the details show the whole text."""
    if len(text) <= width:
        return text
    mark = "..." if glyphs is ASCII else "\u2026"
    return text[: width - len(mark)] + mark


def _source(entry: ModelEntry, glyphs: Glyphs) -> str:
    del glyphs
    source = entry.model.source
    return source.repo if source else LOCAL


def _context(entry: ModelEntry, glyphs: Glyphs) -> str:
    del glyphs
    length = entry.model.context_length
    return f"{length:,}" if length else NOT_AVAILABLE


COLUMNS = (
    Column("Alias", False, 0, lambda e, g: e.model.alias),
    Column("Kind", False, 5, lambda e, g: kind_label(e)),
    Column("Size", True, 1, lambda e, g: format_size(e.model.size_bytes)),
    Column("Quant", False, 3, lambda e, g: quantization(e)),
    Column("Arch", False, 7, lambda e, g: e.model.architecture or NOT_AVAILABLE),
    Column("Context", True, 6, _context),
    Column("Source", False, 4, _source, MIN_SOURCE_WIDTH),
    Column("Status", False, 2, status_text),
)
"""The columns in display order. The less important ones go first when the table is narrow."""


def removal_detail(plan: RemovalPlan) -> str:
    """Return the text of the remove question: each file, and the total.

    Args:
        plan: What the removal deletes.
    """
    if not plan.files:
        return (
            "The file was not found, so no file is deleted. Only the record is removed.\n"
            "Profiles that name this alias stay."
        )
    lines = ["These files are deleted from the disk. This cannot be undone:"]
    for file in plan.files[:MAX_LISTED_FILES]:
        lines.append(f"{file.path}  ({format_size(file.size_bytes)})")
    if len(plan.files) > MAX_LISTED_FILES:
        lines.append(f"... and {len(plan.files) - MAX_LISTED_FILES} more parts of the same model")
    noun = "file" if len(plan.files) == 1 else "files"
    lines.append(f"Total: {len(plan.files)} {noun}, {format_size(plan.total_bytes)}.")
    return "\n".join(lines)


FIELD_LABELS = (
    "Path",
    "Status",
    "Source",
    "Used by",
    "Size",
    "Kind",
    "Quant",
    "Arch",
    "Layers",
    "Context",
    "Added",
    "Name",
    "Projector",
)
"""The fields of the details panel, in order. The alias is in the title of the panel. The most
useful fields are first, because the panel shows only the first rows without a scroll."""

FULL_ROW_LABELS = frozenset({"Path", "Status", "Source", "Used by", "Projector"})
"""The fields with a long value: each takes a full row. The others go two to a row."""


PATH_LABELS = frozenset({"Path"})
"""The rows that show a long path in one line, cut in the middle; the tooltip has all of it."""


def field_id(label: str) -> str:
    """Return the id suffix of a details row: `Used by` gives `used-by`."""
    return label.lower().replace(" ", "-")


def details_fields(
    entry: ModelEntry, usage: FileUsage | None, usage_error: str | None
) -> dict[str, str]:
    """Return the value of each row of the details panel for one file.

    A row that is not in the result is hidden (`Status`, for a file that is there).

    Args:
        entry: The file.
        usage: Who uses it, or None while that is not known.
        usage_error: Why `usage` could not be read, or None.
    """
    model = entry.model
    source = model.source
    if usage_error is not None:
        used_by = f"could not check: {usage_error}"
    elif usage is None:
        used_by = "checking..."
    elif not usage.users:
        used_by = "nothing"
    else:
        used_by = "\n".join(user.describe() for user in usage.users)
    fields = {
        "Path": str(entry.path),
        "Kind": kind_label(entry),
        "Size": f"{format_size(model.size_bytes)} ({model.size_bytes:,} bytes)",
        "Source": f"{source.repo} ({source.filename})" if source else LOCAL,
        "Name": model.display_name or NOT_AVAILABLE,
        "Arch": model.architecture or NOT_AVAILABLE,
        "Layers": str(model.block_count) if model.block_count else NOT_AVAILABLE,
        "Quant": quantization(entry),
        "Context": f"{model.context_length:,}" if model.context_length else NOT_AVAILABLE,
        "Projector": model.mmproj or "none",
        "Added": model.added_at.astimezone().strftime("%Y-%m-%d %H:%M"),
        "Used by": used_by,
    }
    if entry.missing:
        fields["Status"] = "file missing: put the file back, or remove the record"
    return fields


def users_warning(result: RenameResult) -> str | None:
    """Return the warning for profiles that still name the old alias, or None.

    The text follows `yyama files rename`.

    Args:
        result: The result of a rename.
    """
    usage = result.still_named_by
    if not usage.in_use:
        return None
    lines = [f"{user.describe()} still names '{result.old_alias}'." for user in usage.users]
    lines.append(
        f"Profiles were not changed. Edit them to use '{result.model.alias}'; a running "
        "server keeps working until it is stopped."
    )
    return "\n".join(lines)


def scan_notice(scan: ScanResult) -> str | None:
    """Return the notice for files that a scan found, or None when it found none."""
    if not scan.added:
        return None
    aliases = [model.alias for model in scan.added]
    named = ", ".join(f"'{alias}'" for alias in aliases[:MAX_NAMED_NEW_FILES])
    if len(aliases) > MAX_NAMED_NEW_FILES:
        named += f" and {len(aliases) - MAX_NAMED_NEW_FILES} more"
    noun = "file" if len(aliases) == 1 else "files"
    return f"Found {len(aliases)} new {noun} in the models folder: {named}."


class FilesScreen(YyamaScreen):
    """The Files tab: a table of the local GGUF files and the details of the selected one."""

    TAB_ID = "files"
    CSS_PATH = "files.tcss"
    HELP = (
        "The GGUF files in the models folder. Select a file to see its details and who uses "
        "it. The folder is scanned when the tab opens and when you refresh: a file that you "
        "copied in gets an alias from its file name. Rename changes the alias, not the file. "
        "Remove deletes the file and its record, after a question that lists what goes; a "
        "file that a profile or a running server uses is refused."
    )
    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("r", "rename", "Rename"),
        Binding("d", "remove", "Remove"),
        Binding("p", "new_profile", "New profile"),
        Binding("u", "rescan", "Refresh"),
    ]

    def __init__(self) -> None:
        super().__init__()
        self._entries: list[ModelEntry] = []
        self._loaded = False
        self._shown_columns: tuple[tuple[str, int], ...] = ()
        self._usage_alias: str | None = None
        self._usage: FileUsage | None = None
        self._usage_error: str | None = None
        self._busy = False

    def compose_body(self) -> ComposeResult:
        """Make the summary line, the file table and the details, and the action bar."""
        yield Static("Files", id="summary", markup=False)
        with Vertical(id="panels"):
            with Vertical(id="files-panel") as panel:
                panel.border_title = "Local GGUF files"
                yield DataTable(id="files", cursor_type="row", zebra_stripes=True)
                yield Static("", id="empty", markup=False)
            with VerticalScroll(id="details") as details:
                details.border_title = "Details"
                yield Static("", id="details-empty", markup=False)
                with Vertical(id="details-fields"):
                    yield from self._field_rows()
        yield ActionBar("r", "d", "p", "u", id="actions")

    def on_mount(self) -> None:
        """Start the first scan, and follow the transfers that add files."""
        super().on_mount()
        self.query_one("#empty", Static).display = False
        self.query_one("#files", DataTable).focus()
        self._set_summary("Reading the models folder.")
        self._show_details()
        self.transfers.finished.subscribe(self, self._transfer_finished)
        self.reload(scan=True)

    def on_resize(self) -> None:
        """Fit the columns of the table to the new width, after the layout is done."""
        self.call_after_refresh(self._refit)

    def _refit(self) -> None:
        if self._loaded and self._shown_columns != self._fitting_columns():
            self._fill_table(self._current_file())

    def _available_width(self) -> int:
        """Return the width that the table can use, with a guess before the first layout."""
        panel = self.query_one("#files-panel").size.width
        if panel > 0:
            # The border takes 2 columns, and a vertical scrollbar can take 2 more.
            return panel - 4
        return self.size.width - 6

    def _fitting_columns(self) -> tuple[tuple[str, int], ...]:
        """Return the label and the width of each column that fits.

        The less important columns go first when the table is narrow. The widths are those of
        the content, so a short list keeps more columns. A column with a `min_width` is first
        counted at that width; it takes the room that is left over, up to its content.
        """
        glyphs = glyphs_for(self)
        available = self._available_width()
        used = 0
        natural: dict[str, int] = {}
        counted: dict[str, int] = {}
        for column in sorted(COLUMNS, key=lambda c: c.priority):
            width = max(
                [len(column.label)] + [len(column.cell(entry, glyphs)) for entry in self._entries]
            )
            least = min(width, column.min_width) if column.min_width else width
            # Each cell has one column of padding on each side.
            if counted and used + least + 2 > available:
                break
            used += least + 2
            natural[column.label] = width
            counted[column.label] = least
        spare = available - used
        for column in COLUMNS:
            if column.min_width and column.label in counted:
                counted[column.label] = min(natural[column.label], counted[column.label] + spare)
        return tuple(
            (column.label, counted[column.label]) for column in COLUMNS if column.label in counted
        )

    # Loading ------------------------------------------------------------------------------

    def reload(self, *, scan: bool, announce: bool = False, select: str | None = None) -> None:
        """Read the models folder in a worker, and show the result.

        Args:
            scan: Scan the folder for files that have no record.
            announce: Say it when the read finds nothing new (for the refresh key).
            select: The file (record path) to select after the read. None keeps the selection.
        """
        keep = select or self._current_file()

        def done(loaded: Loaded) -> None:
            self._show_loaded(loaded, keep, announce)

        self.run_blocking(
            lambda: load(self.services, scan=scan), done, on_error=self._load_failed, group="load"
        )

    def _load_failed(self, error: YyamaError) -> None:
        show_error(self, error)
        if not self._loaded:
            self._set_summary("The models folder could not be read. Press u to try again.")

    def _show_loaded(self, loaded: Loaded, keep: str | None, announce: bool) -> None:
        self._entries = loaded.entries
        self._loaded = True
        self._usage_alias = None
        total = sum(entry.model.size_bytes for entry in loaded.entries)
        noun = "file" if len(loaded.entries) == 1 else "files"
        self._set_summary(f"{len(loaded.entries)} {noun}, {format_size(total)}  in {loaded.folder}")
        self._fill_table(keep)
        self.call_after_refresh(self._refit)
        empty = self.query_one("#empty", Static)
        empty.update(self._empty_text(loaded.folder))
        empty.display = not loaded.entries
        self.query_one("#files", DataTable).display = bool(loaded.entries)
        self._show_details()
        self.refresh_bindings()
        if loaded.scan is None:
            return
        notice = scan_notice(loaded.scan)
        if notice is not None:
            show_info(self, notice)
        elif announce:
            show_info(self, "Read the models folder again. No new files.")
        if loaded.scan.warnings:
            more = len(loaded.scan.warnings) - 1
            suffix = f"\n(and {more} more)" if more else ""
            show_warning(self, loaded.scan.warnings[0] + suffix, title="Models folder")

    def _transfer_finished(self, outcome: object) -> None:
        del outcome
        # A pull registers its file itself; only the list must be read again.
        self.reload(scan=False)

    def _empty_text(self, folder: str) -> str:
        return (
            "There is no GGUF file yet.\n\n"
            "Two ways to get one:\n"
            "  1. Hugging Face tab (key 2): search, open a repository, pull a file.\n"
            "  2. Copy a .gguf file into the models folder, then press u here:\n"
            f"     {folder}"
        )

    def _set_summary(self, text: str) -> None:
        self.query_one("#summary", Static).update(text)

    # Table --------------------------------------------------------------------------------

    def _fill_table(self, keep: str | None) -> None:
        table = self._table()
        glyphs = glyphs_for(self)
        shown = self._fitting_columns()
        self._shown_columns = shown
        widths = dict(shown)
        columns = [column for column in COLUMNS if column.label in widths]
        table.clear(columns=True)
        # Numbers are right-aligned, in the header too.
        for column in columns:
            table.add_column(Text(column.label, justify="right" if column.right else "left"))
        for entry in self._entries:
            table.add_row(
                *(
                    Text(
                        self._cell(column, entry, widths[column.label], glyphs),
                        justify="right" if column.right else "left",
                    )
                    for column in columns
                ),
                key=entry.model.file,
            )
        if keep is not None and any(entry.model.file == keep for entry in self._entries):
            table.move_cursor(row=table.get_row_index(keep))
        elif self._entries:
            table.move_cursor(row=0)

    @staticmethod
    def _cell(column: Column, entry: ModelEntry, width: int, glyphs: Glyphs) -> str:
        text = column.cell(entry, glyphs)
        return shorten(text, width, glyphs) if column.min_width else text

    def _table(self) -> DataTable[Text]:
        # Textual types a queried table as `DataTable[Unknown]`; the cells here are `Text`.
        return cast("DataTable[Text]", self.query_one("#files", DataTable))

    def _current_file(self) -> str | None:
        # The footer asks for the state of the actions before the body of the screen exists.
        if not self.query("#files"):
            return None
        table = self._table()
        if not self._entries or table.row_count == 0:
            return None
        return table.coordinate_to_cell_key(table.cursor_coordinate).row_key.value

    def current_entry(self) -> ModelEntry | None:
        """Return the selected file, or None when the list is empty."""
        file = self._current_file()
        return next((entry for entry in self._entries if entry.model.file == file), None)

    # Details ------------------------------------------------------------------------------

    @on(DataTable.RowHighlighted)
    def _row_highlighted(self, event: DataTable.RowHighlighted) -> None:
        event.stop()
        self._show_details()
        self.refresh_bindings()

    def _field_rows(self) -> ComposeResult:
        """Make one row per full-row field, and one grid per run of short fields.

        Not one grid with a column span for the full rows: Textual gives a spanned cell the
        height that its text needs in one column, which left blank lines under each long value.
        """
        pairs: list[str] = []

        def cells(label: str) -> ComposeResult:
            yield Static(label, id=f"label-{field_id(label)}", classes="field-label")
            if label in PATH_LABELS:
                yield PathText(id=f"value-{field_id(label)}", classes="field-value")
            else:
                yield Static("", id=f"value-{field_id(label)}", classes="field-value", markup=False)

        def grid() -> ComposeResult:
            if pairs:
                with Grid(classes="field-pairs"):
                    for label in pairs:
                        yield from cells(label)
                pairs.clear()

        for label in FIELD_LABELS:
            if label not in FULL_ROW_LABELS:
                pairs.append(label)
                continue
            yield from grid()
            with HorizontalGroup(classes="field-row"):
                yield from cells(label)
        yield from grid()

    def _show_details(self) -> None:
        entry = self.current_entry()
        panel = self.query_one("#details", VerticalScroll)
        placeholder = self.query_one("#details-empty", Static)
        grid = self.query_one("#details-fields", Vertical)
        # With no file, the panel would only hold a sentence and take room that the empty state
        # of the list needs.
        panel.display = entry is not None
        placeholder.display = entry is None
        grid.display = entry is not None
        if entry is None:
            panel.border_title = "Details"
            placeholder.update("No file is selected.")
            return
        panel.border_title = f"Details: {entry.model.alias}"
        alias = entry.model.alias
        if self._usage_alias != alias:
            self._usage_alias = alias
            self._usage = None
            self._usage_error = None
            self.run_blocking(
                lambda: self.services.files.usage(alias),
                lambda usage: self._usage_known(alias, usage),
                on_error=lambda error: self._usage_failed(alias, error),
                group="usage",
            )
        self._show_fields(entry)

    def _show_fields(self, entry: ModelEntry) -> None:
        fields = details_fields(entry, self._usage, self._usage_error)
        for label in FIELD_LABELS:
            value = fields.get(label)
            self.query_one(f"#label-{field_id(label)}", Static).display = value is not None
            widget = self.query_one(f"#value-{field_id(label)}", Static)
            widget.display = value is not None
            if isinstance(widget, PathText):
                widget.set_value(value or "")
            else:
                widget.update(value or "")

    def _usage_known(self, alias: str, usage: FileUsage) -> None:
        if self._usage_alias == alias:
            self._usage = usage
            self._show_usage()

    def _usage_failed(self, alias: str, error: YyamaError) -> None:
        if self._usage_alias == alias:
            self._usage_error = error.message
            self._show_usage()

    def _show_usage(self) -> None:
        entry = self.current_entry()
        if entry is not None and entry.model.alias == self._usage_alias:
            self._show_fields(entry)

    # Actions ------------------------------------------------------------------------------

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        """Disable the actions that need a selected file, or a file that a profile can use."""
        del parameters
        entry = self.current_entry()
        if action in {"rename", "remove"}:
            return None if entry is None or self._busy else True
        if action == "new_profile":
            usable = entry is not None and not entry.missing and entry.model.kind == "model"
            return True if usable else None
        return True

    def action_rescan(self) -> None:
        """Scan the models folder again."""
        self.reload(scan=True, announce=True)

    def action_new_profile(self) -> None:
        """Open the Profiles tab with a new profile for the selected model."""
        entry = self.current_entry()
        if entry is not None and not entry.missing and entry.model.kind == "model":
            self.go_to("profiles", NewProfileTask(model=entry.model.alias))

    def action_rename(self) -> None:
        """Ask for a new alias for the selected file."""
        entry = self.current_entry()
        if entry is not None:
            self._ask_rename(entry.model.alias, entry.model.alias)

    def _ask_rename(self, alias: str, value: str) -> None:
        taken = {e.model.alias.lower() for e in self._entries if e.model.alias != alias}

        def validate(text: str) -> str | None:
            text = text.strip()
            if not text:
                return "Type the new alias."
            if text == alias:
                return "That is the alias the file has now."
            try:
                check_name(text, "alias")
            except YyamaError as error:
                return error_text(error).replace("\n", " ")
            if text.lower() in taken:
                return f"Another file has the alias '{text}'."
            return None

        def answered(text: str | None) -> None:
            if text is not None:
                self._rename(alias, text.strip())

        app_of(self).push_screen(
            TextInputDialog(
                f"New alias for '{alias}'",
                value=value,
                placeholder="alias",
                validate=validate,
                submit_label="Rename",
            ),
            answered,
        )

    def _rename(self, alias: str, new_alias: str) -> None:
        def done(result: RenameResult) -> None:
            show_info(self, f"Renamed '{result.old_alias}' to '{result.model.alias}'.")
            warning = users_warning(result)
            if warning is not None:
                show_warning(self, warning)
            self.reload(scan=False, select=result.model.file)

        def failed(error: YyamaError) -> None:
            show_error(self, error)
            # The text is kept, so that one wrong letter is not a start from zero.
            self._ask_rename(alias, new_alias)

        self.run_blocking(
            lambda: self.services.files.rename(alias, new_alias),
            done,
            on_error=failed,
            group="change",
            exclusive=False,
        )

    def action_remove(self) -> None:
        """Check that the selected file is not in use, then ask before it is deleted."""
        entry = self.current_entry()
        if entry is None:
            return
        alias = entry.model.alias
        self._busy = True
        self.refresh_bindings()

        def planned(plan: RemovalPlan) -> None:
            self._idle()
            self._confirm_remove(plan)

        def refused(error: YyamaError) -> None:
            self._idle()
            show_error(self, error)

        self.run_blocking(
            lambda: self.services.files.plan_removable(alias),
            planned,
            on_error=refused,
            group="change",
            exclusive=False,
        )

    def _idle(self) -> None:
        self._busy = False
        self.refresh_bindings()

    def _confirm_remove(self, plan: RemovalPlan) -> None:
        alias = plan.model.alias

        def answered(confirmed: bool | None) -> None:
            if confirmed:
                self._remove(alias)

        app_of(self).push_screen(
            ConfirmDialog(f"Remove '{alias}'?", detail=removal_detail(plan), yes_label="Remove"),
            answered,
        )

    def _remove(self, alias: str) -> None:
        def done(plan: RemovalPlan) -> None:
            show_info(self, f"Removed '{plan.model.alias}'.")
            self.reload(scan=False)

        def failed(error: YyamaError) -> None:
            show_error(self, error)
            # A delete that failed half way can have removed a file.
            self.reload(scan=False)

        self.run_blocking(
            lambda: self.services.files.remove(alias),
            done,
            on_error=failed,
            group="change",
            exclusive=False,
        )

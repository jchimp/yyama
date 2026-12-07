"""The Hugging Face tab (PRD 5.1): search, the files of a repository, and the pull of one file.

The search runs on Enter and never while the user types, so that the rate limit of the Hub is
not used up. The pull runs on the transfer manager of the app, not in this screen: it goes on
when the user changes the tab, and the transfer bar shows it everywhere. This screen shows the
state of its pull in place too.
"""

from dataclasses import dataclass, replace
from typing import ClassVar

from rich.text import Text
from textual import on
from textual.app import ComposeResult
from textual.binding import Binding, BindingType
from textual.containers import Horizontal, Vertical
from textual.events import DescendantFocus, Key, Resize
from textual.message import Message
from textual.widgets import DataTable, Input, Static

from yyama.core.errors import YyamaError
from yyama.files.display import format_size
from yyama.hf.files import RepoEntry
from yyama.hf.model import SearchHit
from yyama.hf.pull import PullResult
from yyama.tui.context import is_ascii
from yyama.tui.screens.base import YyamaScreen
from yyama.tui.screens.profiles import NewProfileTask
from yyama.tui.services.hub import PullRequest
from yyama.tui.transfers import TransferJob, TransferOutcome, describe_transfer
from yyama.tui.widgets.action_bar import ActionBar
from yyama.tui.widgets.glyphs import glyphs_for
from yyama.tui.widgets.notice import show_error, show_info, show_warning
from yyama.tui.widgets.transfer_bar import progress_bar_text

PULL_CANCEL_NOTE = (
    "The partial file is kept in the models folder, and a new pull of the same file continues it."
)
PROGRESS_BAR_WIDTH = 16
SCROLLBAR_WIDTH = 2
CELL_PADDING = 2
"""A table column has one space of padding on each side."""

SEARCH_HINT = (
    "Type a model name in the search field and press Enter. For example: smollm2 135m. "
    "Press / to go to the field."
)
FILES_HINT = "Open a repository with Enter to see its GGUF files."
PULL_HINT = "No pull runs. Open a repository and press Enter on a file to pull it."


@dataclass(frozen=True)
class _Column:
    """One table column. `width` None is the flexible column: it gets what the others leave."""

    label: str
    width: int | None
    right: bool = False
    drop_rank: int = 0
    """Columns with a higher rank are dropped first when the table is too narrow. 0: keep."""
    min_width: int = 0
    """For the flexible column: the least width worth showing. Under it, the column is dropped
    (when its rank allows it) and the others keep their width."""
    hide_empty: bool = False
    """Leave the column out while no row has a value in it, so that the name gets its room."""


RESULT_COLUMNS = (
    _Column("Repository", None, min_width=20),
    _Column("Downloads", 9, right=True),
    _Column("Likes", 6, right=True, drop_rank=2),
    _Column("Updated", 10, drop_rank=3),
    _Column("Gated", 5, drop_rank=1, hide_empty=True),
)
FILE_COLUMNS = (
    _Column("Quant", 10),
    _Column("Size", 9, right=True),
    _Column("Parts", 5, right=True, drop_rank=1),
    _Column("State", 11, hide_empty=True),
    # The file name is long and the quantization tells the files apart, so it goes first. The
    # name of the selected file is shown under the table.
    _Column("File", None, drop_rank=2, min_width=14),
)


def fit_to_content(columns: tuple[_Column, ...], rows: list[dict[str, str]]) -> tuple[_Column, ...]:
    """Shrink each fixed column to its content, and leave out the empty ones that may go.

    The width of a fixed column is the most that it takes. A table of short values then gives
    the room that is left to the flexible column.

    Args:
        columns: All columns, in order.
        rows: The cells of the rows, by column label.
    """
    result: list[_Column] = []
    for column in columns:
        cells = [len(row[column.label]) for row in rows]
        if column.hide_empty and not any(cells):
            continue
        if column.width is not None:
            column = replace(column, width=min(column.width, max([len(column.label), *cells])))
        result.append(column)
    return tuple(result)


def fit_columns(columns: tuple[_Column, ...], available: int) -> list[_Column]:
    """Choose the columns that fit, and give the flexible one the rest.

    Args:
        columns: All columns, in order. At most one has `width` None.
        available: The width of the table in characters.

    Returns:
        The columns to show, with the flexible one made fixed.
    """
    chosen = list(columns)

    def flex_column() -> _Column | None:
        return next((c for c in chosen if c.width is None), None)

    def flex_width() -> int:
        fixed = sum((c.width or 0) + CELL_PADDING for c in chosen if c.width is not None)
        return available - fixed - CELL_PADDING - SCROLLBAR_WIDTH

    while (flex := flex_column()) is not None and flex_width() < flex.min_width:
        droppable = [c for c in chosen if c.drop_rank > 0]
        if not droppable:
            break
        chosen.remove(max(droppable, key=lambda c: c.drop_rank))
    flex = flex_column()
    width = None if flex is None else max(flex.min_width, flex_width())
    return [c if c.width is not None else _Column(c.label, width, c.right) for c in chosen]


def clip(text: str, width: int, *, ascii_mode: bool) -> str:
    """Cut a text to a width, with an ellipsis, so a long name does not widen the table.

    Args:
        text: The text.
        width: The most characters to return.
        ascii_mode: Use `...` and not the ellipsis character.
    """
    if len(text) <= width:
        return text
    mark = "..." if ascii_mode else "…"
    return text[: max(0, width - len(mark))] + mark


def format_count(value: int) -> str:
    """Format a download or like count short: `1.2M`, `34.5k`, `812`.

    Args:
        value: The count, 0 or more.
    """
    if value >= 1_000_000:
        return f"{value / 1_000_000:.1f}M"
    if value >= 1_000:
        return f"{value / 1_000:.1f}k"
    return str(value)


def pull_success_message(repo: str, alias: str, result: PullResult) -> str:
    """Make the message for a pull that ended well.

    Args:
        repo: `user/repo`.
        alias: The alias that the pull used.
        result: What the pull did.
    """
    if result.status == "exists":
        return f"'{alias}' is local already ({repo}). Nothing was downloaded."
    size = format_size(result.model.size_bytes)
    projector = (
        ""
        if result.projector is None
        else f" The projector '{result.projector.alias}' came with it."
    )
    return f"Pulled '{alias}' ({size}) from {repo}.{projector}"


class _FitTable(DataTable[Text]):
    """A table that tells its screen when its width changed, so the columns can be fitted."""

    class WidthChanged(Message):
        """The width of the table is not the width that its columns were made for."""

        def __init__(self, table: "_FitTable") -> None:
            super().__init__()
            self.table = table

    built_width = -1

    def on_resize(self, event: Resize) -> None:
        """Ask the screen to build the columns again for the new width."""
        if event.size.width != self.built_width:
            self.post_message(self.WidthChanged(self))


@dataclass(frozen=True)
class _Pulling:
    """The pull that this screen started."""

    repo: str
    alias: str


class HuggingFaceScreen(YyamaScreen):
    """The Hugging Face tab: a search field, the results, the files of a repository, the pull."""

    TAB_ID = "hugging-face"
    CSS_PATH = "hugging_face.tcss"
    # No focus on the search field at start: it would take the keys 1 to 6 and [ ] that change
    # the tab. `/` goes to the field.
    AUTO_FOCUS = ""
    HELP = (
        "Search Hugging Face for GGUF models. The cursor is in the search field when the tab "
        "opens, and a letter typed in a list starts a new search. Type the search and press "
        "Enter; the search never runs while you type. Press Esc to leave the field, so that the "
        "keys of the app (1 to 6, q) work again. Press Enter on a repository to see its "
        "files, and Enter on a file to pull it. One pull runs at a time, and it goes on when "
        "you change the tab. A file marked 'local' is in your models folder. When a pull has "
        "ended, press n to make a profile for the model."
    )
    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("slash", "focus_search", "Search"),
        Binding("o", "open_repo", "Open"),
        Binding("p", "pull", "Pull"),
        Binding("escape", "back", "Back"),
        Binding("n", "new_profile", "New profile"),
    ]

    def __init__(self) -> None:
        super().__init__()
        self._query = ""
        self._hits: list[SearchHit] = []
        self._searching = False
        self._search_failed = False
        self._repo: SearchHit | None = None
        self._entries: list[RepoEntry] = []
        self._local: dict[str, str] = {}
        self._loading_files = False
        self._files_failed = False
        self._pulling: _Pulling | None = None
        self._outcome: TransferOutcome | None = None
        self._pulled_alias: str | None = None

    def compose_body(self) -> ComposeResult:
        """Make the search field, the two panels, the pull state and the action bar."""
        yield Input(placeholder="Search GGUF models, then press Enter", id="search")
        with Horizontal(id="panels"):
            with Vertical(id="results-panel", classes="panel"):
                yield Static(SEARCH_HINT, id="results-note", classes="note", markup=False)
                yield _FitTable(id="results", cursor_type="row", zebra_stripes=True)
            with Vertical(id="files-panel", classes="panel"):
                yield Static(FILES_HINT, id="files-note", classes="note", markup=False)
                yield _FitTable(id="files", cursor_type="row", zebra_stripes=True)
                yield Static("", id="file-detail", markup=False)
        with Vertical(id="pull-panel", classes="panel"):
            yield Static(PULL_HINT, id="pull-status", markup=False)
        yield ActionBar("slash", "o", "p", "escape", "n")

    def on_mount(self) -> None:
        """Set the panel titles and follow the transfers."""
        super().on_mount()
        self.query_one("#search", Input).border_title = "Search"
        self.query_one("#pull-panel").border_title = "Pull"
        self.transfers.changed.subscribe(self, self._on_transfers_changed)
        self.transfers.finished.subscribe(self, self._on_transfer_finished)
        self._show_results()
        self._show_files()
        self._show_pull()

    def on_screen_resume(self) -> None:
        """Put the cursor in the search field, so that typing does not run the keys of the app.

        Not while a repository is open: then the user came back to its files.
        """
        super().on_screen_resume()
        if self._repo is None:
            self.action_focus_search()

    def on_key(self, event: Key) -> None:
        """Send a letter typed in a list to the search field, as the start of a new search.

        Without it, a search typed while a list has the focus runs the keys it meets, and `q`
        quits. A key that a binding uses (`q`, `o`, `p`, `n`) keeps its binding.

        Args:
            event: The key. The screen sees it before the bindings do.
        """
        character = event.character
        if (
            not isinstance(self.focused, _FitTable)
            or character is None
            or len(character) != 1
            or not character.isalpha()
            or event.key in self.active_bindings
        ):
            return
        event.stop()
        event.prevent_default()
        search = self.query_one("#search", Input)
        search.value = character
        search.cursor_position = len(character)
        # The field selects all of its text when it gets the focus, and the next key typed
        # would replace the letter. `on_descendant_focus` turns it on again.
        search.select_on_focus = False
        search.focus()

    def on_descendant_focus(self, event: DescendantFocus) -> None:
        """Turn on the select-all of the search field again; see `on_key`.

        Args:
            event: The focus of a widget of the screen.
        """
        # After the focus handler of the field, which is where the selection is made.
        if isinstance(event.widget, Input) and event.widget.id == "search":
            event.widget.select_on_focus = True

    # Actions and state

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        """Enable an action only when it has something to act on."""
        del parameters
        detail = self._repo is not None
        if action == "open_repo":
            return True if self._hits and not detail else None
        if action == "pull":
            return True if detail and self._entries else None
        # Back is always on: it also leaves the search field, and the focus is not a state that
        # the bindings follow.
        if action == "new_profile":
            return True if self._pulled_alias is not None else None
        return True

    def action_focus_search(self) -> None:
        """Put the cursor in the search field."""
        self.query_one("#search", Input).focus()

    def action_back(self) -> None:
        """Leave the file list of a repository, or leave the search field."""
        if self._repo is not None:
            self._repo = None
            self._entries = []
            self._local = {}
            self._loading_files = False
            self._files_failed = False
            self.remove_class("-detail")
            self._show_files()
            self.query_one("#results", _FitTable).focus()
            self.refresh_bindings()
        elif isinstance(self.focused, Input):
            # Leave the field, so that the keys of the app work again.
            results = self.query_one("#results", _FitTable)
            if results.display:
                results.focus()
            else:
                self.set_focus(None)

    def action_open_repo(self) -> None:
        """Open the repository under the cursor of the results."""
        table = self.query_one("#results", _FitTable)
        if self._hits and 0 <= table.cursor_row < len(self._hits):
            self._open(self._hits[table.cursor_row])

    def action_pull(self) -> None:
        """Pull the file under the cursor of the file list."""
        table = self.query_one("#files", _FitTable)
        if not self._entries or not 0 <= table.cursor_row < len(self._entries):
            show_warning(self, "Open a repository and select a file first.", title="No file")
            return
        self._pull(self._entries[table.cursor_row])

    def action_new_profile(self) -> None:
        """Go to the Profiles tab with a new profile for the model that was pulled last."""
        if self._pulled_alias is not None:
            self.go_to("profiles", NewProfileTask(model=self._pulled_alias))

    # Search

    @on(Input.Submitted, "#search")
    def _search_submitted(self, event: Input.Submitted) -> None:
        event.stop()
        query = event.value.strip()
        if not query:
            show_warning(self, "Type what to search for, then press Enter.", title="Empty search")
            return
        self._query = query
        self._searching = True
        self._search_failed = False
        self._hits = []
        self._show_results()
        self.refresh_bindings()
        self.run_blocking(
            lambda: self.services.hub.search(query),
            lambda hits: self._search_done(query, hits),
            on_error=lambda error: self._search_failed_with(query, error),
            group="search",
        )

    def _search_done(self, query: str, hits: list[SearchHit]) -> None:
        if query != self._query:
            return
        self._searching = False
        self._hits = hits
        self._show_results()
        self.refresh_bindings()
        if hits:
            self.query_one("#results", _FitTable).focus()

    def _search_failed_with(self, query: str, error: YyamaError) -> None:
        if query != self._query:
            return
        self._searching = False
        self._search_failed = True
        self._show_results()
        show_error(self, error)

    # Repository

    @on(DataTable.RowSelected, "#results")
    def _result_selected(self, event: DataTable.RowSelected) -> None:
        event.stop()
        if 0 <= event.cursor_row < len(self._hits):
            self._open(self._hits[event.cursor_row])

    @on(DataTable.RowHighlighted, "#files")
    def _file_highlighted(self, event: DataTable.RowHighlighted) -> None:
        event.stop()
        self._show_file_detail()

    def _show_file_detail(self) -> None:
        """Show the full name of the selected file: the table can have no room for it."""
        detail = self.query_one("#file-detail", Static)
        row = self.query_one("#files", _FitTable).cursor_row
        if not self._entries or not 0 <= row < len(self._entries):
            detail.update("")
            detail.display = False
            return
        entry = self._entries[row]
        parts = f" ({entry.part_count} parts)" if entry.part_count > 1 else ""
        alias = self._local.get(entry.file)
        local = "" if alias is None else f"  Local as '{alias}'."
        detail.update(f"{entry.file}{parts}{local}")
        detail.display = True

    @on(DataTable.RowSelected, "#files")
    def _file_selected(self, event: DataTable.RowSelected) -> None:
        event.stop()
        if 0 <= event.cursor_row < len(self._entries):
            self._pull(self._entries[event.cursor_row])

    def _open(self, hit: SearchHit) -> None:
        self._repo = hit
        self._entries = []
        self._local = {}
        self._loading_files = True
        self._files_failed = False
        self.add_class("-detail")
        self._show_files()
        self.query_one("#files", _FitTable).focus()
        self.refresh_bindings()
        self.run_blocking(
            lambda: self._read_repo(hit.repo),
            lambda found: self._repo_done(hit, found),
            on_error=lambda error: self._repo_failed(hit, error),
            group="repo",
        )

    def _read_repo(self, repo: str) -> tuple[list[RepoEntry], dict[str, str]]:
        _, entries = self.services.hub.repo_files(repo)
        return entries, self.services.hub.local_models(repo)

    def _repo_done(self, hit: SearchHit, found: tuple[list[RepoEntry], dict[str, str]]) -> None:
        if self._repo != hit:
            return
        self._entries, self._local = found
        self._loading_files = False
        self._show_files()
        self.refresh_bindings()

    def _repo_failed(self, hit: SearchHit, error: YyamaError) -> None:
        if self._repo != hit:
            return
        self._loading_files = False
        self._files_failed = True
        self._show_files()
        show_error(self, error)

    def _refresh_local(self) -> None:
        """Read again which files are local, after a pull."""
        hit = self._repo
        if hit is None:
            return

        def done(local: dict[str, str]) -> None:
            if self._repo == hit:
                self._local = local
                self._show_files()

        self.run_blocking(lambda: self.services.hub.local_models(hit.repo), done, group="local")

    # Pull

    def _pull(self, entry: RepoEntry) -> None:
        repo = self._repo
        if repo is None:
            return
        if not entry.complete:
            show_error(
                self,
                YyamaError(
                    f"{entry.file} has only {len(entry.parts)} of its {entry.part_count} parts "
                    "on Hugging Face.",
                    "A model with a missing part cannot load. Choose another file.",
                ),
            )
            return
        running = self.transfers.active("pull")
        if running is not None:
            show_error(
                self,
                YyamaError(
                    f"One pull at a time: {running.title} runs now.",
                    "Wait until it has ended, or cancel it with Ctrl+X.",
                ),
            )
            return
        # The alias is found before the job starts: the transfer bar names the model from the
        # first moment. There is no alias question; the Files tab can rename it.
        self.run_blocking(
            lambda: self.services.hub.pull_alias(repo.repo, entry.file),
            lambda alias: self._start_pull(repo, entry, alias),
            group="alias",
        )

    def _start_pull(self, repo: SearchHit, entry: RepoEntry, alias: str) -> None:
        request = PullRequest(ref=repo.repo, alias=alias, file=entry.file)
        job = TransferJob(
            kind="pull",
            label=alias,
            title=f"Pull of '{alias}'",
            run=lambda context: self.services.hub.pull(request, context),
            describe_success=lambda result: pull_success_message(repo.repo, alias, result),
            cancel_note=PULL_CANCEL_NOTE,
        )
        try:
            self.transfers.start(job)
        except YyamaError as error:
            show_error(self, error)
            return
        self._pulling = _Pulling(repo.repo, alias)
        self._outcome = None
        self._pulled_alias = None
        show_info(self, f"Pulling '{alias}'. The pull goes on when you change the tab.")
        self._show_pull()
        self.refresh_bindings()

    def _on_transfers_changed(self, data: None) -> None:
        del data
        self._show_pull()

    def _on_transfer_finished(self, outcome: TransferOutcome) -> None:
        pulling = self._pulling
        if outcome.kind != "pull" or pulling is None:
            return
        self._pulling = None
        self._outcome = outcome
        if outcome.status == "done":
            self._pulled_alias = pulling.alias
        self._show_pull()
        self.refresh_bindings()
        if outcome.status == "done":
            self._refresh_local()

    # Drawing

    @on(_FitTable.WidthChanged)
    def _width_changed(self, event: _FitTable.WidthChanged) -> None:
        event.stop()
        if event.table.id == "results":
            self._show_results()
        else:
            self._show_files()

    def _set_table(
        self, table: _FitTable, columns: tuple[_Column, ...], rows: list[dict[str, str]]
    ) -> None:
        """Rebuild a table for its width and keep the row under the cursor."""
        ascii_mode = is_ascii(self)
        shown = fit_columns(fit_to_content(columns, rows), table.size.width)
        cursor = table.cursor_row
        table.clear(columns=True)
        for column in shown:
            label = Text(column.label, justify="right" if column.right else "left")
            table.add_column(label, width=column.width)
        for row in rows:
            table.add_row(
                *(
                    Text(
                        clip(row[column.label], column.width or 0, ascii_mode=ascii_mode),
                        justify="right" if column.right else "left",
                        no_wrap=True,
                    )
                    for column in shown
                )
            )
        table.built_width = table.size.width
        if rows:
            table.move_cursor(row=min(cursor, len(rows) - 1))

    def _show_results(self) -> None:
        table = self.query_one("#results", _FitTable)
        note = self.query_one("#results-note", Static)
        if self._searching:
            text = f"Searching Hugging Face for '{self._query}'. Please wait."
        elif self._search_failed:
            text = "The search failed. Fix the problem named in the error, then press Enter."
        elif not self._query:
            text = SEARCH_HINT
        elif not self._hits:
            text = (
                f"No GGUF repository matches '{self._query}'. Try fewer words, or the model "
                "family and size, for example: qwen3 4b."
            )
        else:
            text = ""
        note.update(text)
        note.display = bool(text)
        table.display = not text
        panel = self.query_one("#results-panel")
        panel.border_title = f"Results ({len(self._hits)})" if self._hits else "Results"
        if not self._hits:
            table.clear(columns=True)
            table.built_width = -1
            return
        rows = [
            {
                "Repository": hit.repo,
                "Downloads": format_count(hit.downloads),
                "Likes": format_count(hit.likes),
                "Updated": (
                    "n/a" if hit.last_modified is None else hit.last_modified.date().isoformat()
                ),
                "Gated": "gated" if hit.gated else "",
            }
            for hit in self._hits
        ]
        self._set_table(table, RESULT_COLUMNS, rows)

    def _file_state(self, entry: RepoEntry) -> str:
        glyphs = glyphs_for(self)
        if not entry.complete:
            return f"{glyphs.problem} {len(entry.parts)}/{entry.part_count} parts"
        if entry.file in self._local:
            return f"{glyphs.ok} local"
        return "projector" if entry.mmproj else ""

    def _show_files(self) -> None:
        table = self.query_one("#files", _FitTable)
        note = self.query_one("#files-note", Static)
        hit = self._repo
        gated = (
            " Gated: accept its terms on huggingface.co and set HF_TOKEN, or a pull fails."
            if hit is not None and hit.gated
            else ""
        )
        if hit is None:
            text = FILES_HINT
        elif self._loading_files:
            text = f"Reading the files of {hit.repo}. Please wait.{gated}"
        elif self._files_failed:
            text = "The files could not be read. Press Escape, then try again."
        elif not self._entries:
            text = f"{hit.repo} has no GGUF file. Press Escape to go back.{gated}"
        else:
            text = ""
        note.update(text)
        note.display = bool(text)
        table.display = not text
        self.query_one("#files-panel").border_title = "Files" if hit is None else hit.repo
        if not self._entries:
            table.clear(columns=True)
            table.built_width = -1
            self._show_file_detail()
            return
        rows = [
            {
                "Quant": entry.quant or "n/a",
                "Size": format_size(entry.size_bytes),
                "Parts": str(entry.part_count),
                "State": self._file_state(entry),
                "File": entry.file,
            }
            for entry in self._entries
        ]
        self._set_table(table, FILE_COLUMNS, rows)
        self._show_file_detail()

    def _show_pull(self) -> None:
        glyphs = glyphs_for(self)
        status = self.query_one("#pull-status", Static)
        active = self.transfers.active("pull")
        outcome = self._outcome
        if active is not None:
            fraction = None if active.progress is None else active.progress.fraction
            bar = progress_bar_text(fraction, PROGRESS_BAR_WIDTH, glyphs)
            status.update(f"{bar}  {describe_transfer(active)}  (Ctrl+X cancels)")
        elif outcome is not None and outcome.status == "done":
            status.update(f"{glyphs.ok} Done: {outcome.message} Press n for a new profile.")
        elif outcome is not None:
            word = "Cancelled" if outcome.status == "cancelled" else "Failed"
            hint = "" if outcome.hint is None else f" {outcome.hint}"
            status.update(f"{glyphs.problem} {word}: {outcome.title}. {outcome.message}{hint}")
        else:
            status.update(PULL_HINT)

# How to write a TUI screen

This page is for the authors of the six tab screens (ROADMAP rows 11 to 15). Read `CLAUDE.md`
(section TUI) and PRD section 5 first. The code is in `src/yyama/tui/`.

## What you own

Each screen author changes only these files:

| File | Contents |
|---|---|
| `tui/screens/<tab>.py` | The screen class. Other screens and widgets of the tab can go here too. |
| `tui/screens/<tab>.tcss` | The layout and colors of the screen. |
| `tui/services/<feature>.py` | The protocol and the real adapter of your feature. |
| `tests/tui/fakes/<feature>.py` | The fake of your feature. |
| `tests/tui/test_<tab>.py` | Your tests. |

Do not change `app.py`, `screens/base.py`, the shared widgets or another feature's files. If
you need a change there, say so in your PR.

## The structure

- `YyamaApp` (`app.py`) has one Textual mode per tab. A mode keeps its screen while the user is
  on another tab, so the state of your screen (a selection, a dialog, a chart history) stays
  until the app quits.
- `YyamaScreen` (`screens/base.py`) builds the frame: title, tab bar, transfer bar, footer. You
  write only the body.
- `AppContext` (`self.context`) holds the services, the transfers, the navigation and the
  `ascii` option.

## Write the screen

```python
class FilesScreen(YyamaScreen):
    TAB_ID = "files"
    CSS_PATH = "files.tcss"
    HELP = "The GGUF files in the models folder. Select a file to see its details."
    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("r", "rename", "Rename"),
        Binding("d", "remove", "Remove"),
    ]

    def compose_body(self) -> ComposeResult:
        yield Static("Files", classes="screen-title")
        yield DataTable(id="files")
        yield ActionBar("r", "d")

    def on_mount(self) -> None:
        self.load()
```

- Override `compose_body()`, never `compose()`.
- `on_mount` of the base class runs too. You do not call it.
- Read your data in `on_mount`, or in `on_screen_resume` when it can change while the user
  is on another tab; not in both (call `super().on_screen_resume()` first). Textual sends
  `ScreenResume` when the tab is first shown, and Textual 8.2 sends it twice in a row then.
  So start the read with `run_blocking` and the default `exclusive=True` in one group: the
  second call replaces the first, and one read runs. A queue of your own ("read again when
  this read ends") makes two reads.
- `HELP` is plain text. The `?` help shows it with the keys.

## Keys

Declare every action as a `Binding` with a description in `BINDINGS` of the screen. Then the
`?` help, the command palette and the `ActionBar` show it. Do not repeat a key in another place.

- The footer (`widgets/footer.py`) shows the keys of the app and the screen keys that have no
  `ActionBar` button, for example `Esc Back`. A key with a button shows only on the button,
  just above the footer, so the footer fits in 80 columns. A test checks every tab at 80
  columns, also while a transfer runs: keep it green when you add a key with no button.

- `ActionBar("r", "d")` makes the buttons `[r] Rename  [d] Remove`. A click runs the same action
  as the key.
- To disable an action, implement `check_action(action, parameters)`: return `True` (enabled),
  `None` (shown, disabled) or `False` (hidden). After the state changes, call
  `self.refresh_bindings()`. The footer and the action bar follow.
- Keys of the app: `1` to `6`, `]`, `[`, `?`, `q`, `Ctrl+X`, `Ctrl+P`. Do not use them on a
  screen. `Tab` moves the focus; do not take it.
- A letter key does not work while a text field has the focus. That is correct: the field gets
  the letter.

## Layout and color

- Put all CSS in your `.tcss` file. Start every rule with your screen class name, for example
  `FilesScreen DataTable { ... }`. Textual applies screen CSS to the whole app, and a test
  (`test_every_rule_of_a_screen_css_file_starts_with_its_screen`) fails when a rule does not.
- Use theme variables only (`$primary`, `$accent`, `$success`, `$warning`, `$error`,
  `$text-muted`, `$panel`, `$surface`). Do not write a color in Python or in CSS.
- A tab with a list and the details of its selected row puts the details below the list, at the
  full width, with a fixed height (llama.cpp, Profiles, Files). The list gets the rest.
- Under 100 columns the screen has the class `-narrow`; from 100 columns, `-wide`. Use them
  when a layout must change with the width, for example
  `HuggingFaceScreen.-narrow #files-panel { display: none; }`.
- Make the screen usable at 80 x 24.
- Color is never the only sign of a state. Add a word and a symbol from `glyphs_for(self)`
  (`running`, `stopped`, `external`, `ok`, `problem`).
- ASCII mode (`yyama tui --ascii`): get characters from `glyphs_for(self)`, not as literals.
  The base class gives the screen the class `-ascii` (`screens.base.ASCII`) before its first
  layout; you do not set it. A border needs one more rule, which starts with the screen class
  like every other rule: `FilesScreen.-ascii #details { border: ascii $primary; }`.
- A dialog (`ModalScreen`) of your tab is not a `YyamaScreen`: set the class in its own
  `on_mount` with `self.set_class(is_ascii(self), ASCII)`, and write
  `MyDialog.-ascii > Vertical { border: ascii $primary; }` in its `DEFAULT_CSS`.
- Use `GlyphSelect` and `GlyphCheckbox` (`widgets/controls.py`), not Textual's `Select` and
  `Checkbox`: Textual draws their arrows and sides with characters that are not ASCII.
  `tests/tui/test_ascii.py` draws every tab in the ASCII mode and finds such characters.

## Services and workers

Every service function blocks. Never call one in an event handler. Use `run_blocking`:

```python
def load(self) -> None:
    self.run_blocking(self.services.files.list_files, self.show_files, group="load")


def show_files(self, entries: list[ModelEntry]) -> None: ...
```

- `on_done` runs on the interface thread. Change widgets there.
- A `YyamaError` is shown with `show_error` (message, then hint). Give `on_error=` to handle it
  yourself.
- `exclusive=True` (the default): a new call drops the older calls of the same group. It is
  safe to call twice in one tick. The newest call always runs, and its `on_done` or
  `on_error` always runs. A dropped call that has not started never runs; one that has
  started ends in its thread, and its result is thrown away. None of its handlers run. So a
  "busy" flag that you set at each call and clear in both handlers is always cleared, and you
  do not need your own queue of reads.
- `exclusive=False`: every call runs and gets its handler. Use it for writes (rename, delete)
  that must all happen.
- Another exception is a bug. It is not caught.

To add a service function: add it to the protocol and to the real adapter in
`services/<feature>.py`, and to the fake in `tests/tui/fakes/<feature>.py`. The adapter calls
the plain function of the feature. Do not import a feature module in a screen.

Strict pyright does not accept `self.app.<x>`, because Textual types it `App[Unknown]`. Use
`app_of(self).<x>` (`yyama.tui.app_access`).

## Messages and dialogs

- Errors: `show_error(self, error)`. Information: `show_info(self, "Removed 'smol'.")`.
  Warnings: `show_warning(...)`. These are in `widgets/notice.py`.
- A question: `app_of(self).push_screen(ConfirmDialog("Remove 'smol'?", detail=...,
  yes_label="Remove"), callback)`. The callback gets `True` or `False`. The focus starts on No.
- A line of text: `TextInputDialog(title, value=..., validate=...)`. The callback gets the text,
  or `None` for Escape. `validate` returns a problem as one sentence, or `None`.
- Ask "in use" first (the `plan_...` service function), then ask the question, then delete.

## Transfers (pulls, installs, folder moves)

A download must not belong to a screen. Start it on the transfer manager:

```python
job = TransferJob(
    kind="pull",
    label=alias,
    title=f"Pull of '{alias}'",
    run=lambda context: self.services.hub.pull(request, context),
    describe_success=lambda result: f"Pulled '{result.model.alias}'.",
    cancel_note="The partial file is kept. A new pull continues it.",
)
try:
    self.transfers.start(job)
except YyamaError as error:
    show_error(self, error)
```

- One pull and one install can run at the same time; a second of the same kind is refused.
- The third kind, `move` (the Settings tab moves the files of the records to a new folder),
  runs alone: `start` refuses a pull or an install while a move runs, and a move while a
  download runs.
- The transfer bar shows it on every tab as a spinner and a short message
  (`Downloading smol...`). Show the full progress on your own tab (`describe_transfer`,
  `progress_bar_text`). `Ctrl+X` cancels, also while a text field has the focus: then it does
  not cut. While no transfer runs, `Ctrl+X` in a text field cuts, as usual. While a dialog is open, no app key works: close it first.
- `self.transfers.finished.subscribe(self, callback)` tells you when a transfer ended; read
  your list again then. `self.transfers.changed` fires on each progress step.
- `self.transfers.busy` is True while one runs. Settings must refuse a folder change then.

## Send the user to another tab

```python
self.go_to("profiles", NewProfileTask(model=alias))
```

The target screen module defines the task dataclass; the sender imports it. Two exist now:
`StartProfileTask` (Dashboard) and `NewProfileTask` (Profiles). The target screen overrides
`on_task(task)` and checks the type with `isinstance`.

## Shared widgets

Use these. Do not copy them.

| Widget | Use |
|---|---|
| `LineChart` | A line chart with axes. `set_series([ChartSeries("gen", ring.to_list())])`. `y_max=100` fixes the scale. |
| `SparklinePanel` | Label, current value (`n/a` for None) and a one-line chart. An empty label shows the value only (the Dashboard cards). |
| `ActionBar` | Buttons for screen keys. |
| `ConfirmDialog`, `TextInputDialog` | Modal questions. |
| `show_error`, `show_info`, `show_warning` | Messages. |
| `glyphs_for(node)` | Symbols and chart characters, Unicode or ASCII. |
| `GlyphSelect`, `GlyphCheckbox` | `Select` and `Checkbox` that draw ASCII in the ASCII mode. |

## Tests

The fixtures are in `tests/tui/conftest.py`. `fakes` is a `FakeServices`; set its data before
the app starts. `run_tui` runs the real app headless with the fakes.

```python
async def test_files_are_listed(run_tui: RunTui, fakes: FakeServices) -> None:
    fakes.files.entries = [make_entry("smol")]
    async with run_tui(size=(80, 24)) as (app, pilot):
        await pilot.press("3")
        await wait_until(pilot, lambda: len(app.screen.query_one(DataTable).rows) == 1)
```

- Use `wait_until(pilot, condition)` for work in a worker, not a fixed sleep.
- Test at 80 x 24 and at 120 x 40. Test the main action and one error.
- A fake records its `calls`. Set `error` on a fake to make its calls raise.
- No network, no process, no real data folder.

"""The form of the Profiles tab: one screen for a new profile and for an edit.

It is a modal screen, so the tab keys and `q` do nothing while the form is open (a `q` typed
on a `Select` must not quit the app and lose the form). It returns the name of the profile that
it saved, or None.

The fields of the common flags are made from the catalog (`yyama.core.flags.FLAGS`), grouped
by `FLAG_GROUPS` in collapsible sections. An empty field means "not passed".
"""

from typing import ClassVar

from textual import on
from textual.app import ComposeResult
from textual.binding import Binding, BindingType
from textual.containers import Horizontal, HorizontalGroup, Vertical, VerticalScroll
from textual.content import Content
from textual.css.query import NoMatches
from textual.screen import ModalScreen
from textual.widget import Widget
from textual.widgets import Button, Collapsible, Footer, Input, Label, Select, Static

from yyama.core.errors import YyamaError
from yyama.core.flags import FLAG_GROUPS, FLAGS, FlagGroup, FlagSpec
from yyama.core.schemas import Profile
from yyama.profiles.suggest import Suggestion
from yyama.tui.app_access import app_of
from yyama.tui.context import is_ascii, require_context
from yyama.tui.screens.profiles_args import format_arg_line, parse_arg_line
from yyama.tui.screens.profiles_model import (
    CTX_SIZE,
    DRAFT_MODEL,
    EXTRA_ARGS,
    GPU_LAYERS,
    HOST,
    INSTALL,
    MMPROJ,
    MODEL,
    NAME,
    NONE_VALUE,
    PORT,
    THREADS,
    FormContext,
    FormValues,
    changes_between,
    field_errors,
    flag_field_id,
    flag_words,
    initial_values,
    preview_profile,
    profile_from,
)
from yyama.tui.services.profiles import FormChoices
from yyama.tui.widgets.controls import GlyphSelect
from yyama.tui.widgets.dialogs import ConfirmDialog
from yyama.tui.widgets.glyphs import glyphs_for
from yyama.tui.widgets.notice import error_text, show_info
from yyama.tui.workers import run_blocking

_GIB = 1024**3

_BASIC_HELP: dict[str, str] = {
    NAME: "Letters, digits, '.', '_' or '-'. It is the file name of the profile.",
    MODEL: "A local model file (the Files tab lists them).",
    MMPROJ: "The multimodal projector for images, llama-server --mmproj. None: text only.",
    DRAFT_MODEL: "A small model for speculative decoding, llama-server --model-draft.",
    INSTALL: "The llama.cpp install. The default follows the llama.cpp tab.",
    HOST: "127.0.0.1 is this machine only; 0.0.0.0 is every network.",
    PORT: "A fixed port from 1 to 65535. Empty: a free port is chosen at each start.",
    CTX_SIZE: "Tokens of context, llama-server -c. Empty: the llama-server default.",
    GPU_LAYERS: "Layers on the GPU, llama-server -ngl: a number, auto or all.",
    THREADS: "CPU threads, llama-server -t. Empty: the llama-server default.",
    EXTRA_ARGS: "More llama-server arguments, divided by spaces. Quote a value with spaces.",
}


def _gib(value: int) -> str:
    return f"{value / _GIB:.1f} GiB"


class ProfileFormScreen(ModalScreen[str | None]):
    """The form for a new profile or for an edit. Returns the saved name, or None."""

    DEFAULT_CSS = """
    ProfileFormScreen {
        align-horizontal: center;
    }
    ProfileFormScreen > #form-frame {
        width: 100%;
        max-width: 120;
        height: 1fr;
        border: round $primary;
        background: $surface;
        padding: 0 1;
    }
    ProfileFormScreen.-ascii > #form-frame {
        border: ascii $primary;
    }
    ProfileFormScreen #form-scroll {
        height: 1fr;
        padding-right: 1;
    }
    ProfileFormScreen .section-header {
        text-style: bold;
        color: $text-accent;
        margin-top: 1;
        border-bottom: solid $primary;
        width: 100%;
    }
    ProfileFormScreen.-ascii .section-header {
        border-bottom: ascii $primary;
    }
    ProfileFormScreen .field {
        height: auto;
    }
    ProfileFormScreen .section-header.-first {
        margin-top: 0;
    }
    ProfileFormScreen .field-line {
        height: 1;
    }
    ProfileFormScreen .field-label {
        width: 24;
        height: 1;
    }
    ProfileFormScreen .field-line > Input,
    ProfileFormScreen .field-line > Select {
        width: 1fr;
        max-width: 60;
    }
    ProfileFormScreen .field-line > Input:focus,
    ProfileFormScreen .field-line > Select:focus {
        background: $primary 30%;
    }
    ProfileFormScreen .field-note {
        height: auto;
        padding-left: 24;
        color: $text-muted;
    }
    ProfileFormScreen .field.-invalid .field-label {
        text-style: bold;
    }
    ProfileFormScreen .field.-invalid .field-note {
        color: $text-error;
    }
    ProfileFormScreen Collapsible {
        padding: 0;
        margin-top: 1;
        border-top: none;
        background: transparent;
    }
    ProfileFormScreen Collapsible > Collapsible > Contents,
    ProfileFormScreen Collapsible > Contents {
        padding: 0 0 0 2;
    }
    ProfileFormScreen #suggest {
        height: auto;
        margin-top: 1;
        padding: 0 1;
        border: round $accent;
    }
    ProfileFormScreen.-ascii #suggest {
        border: ascii $accent;
    }
    ProfileFormScreen .suggest-row {
        height: auto;
    }
    ProfileFormScreen .suggest-row Button {
        width: 11;
        min-width: 11;
        margin-right: 1;
    }
    ProfileFormScreen .suggest-text {
        width: 1fr;
        height: auto;
    }
    ProfileFormScreen #parsed {
        height: auto;
        padding-left: 24;
    }
    ProfileFormScreen #form-error {
        height: auto;
        color: $text-error;
        text-style: bold;
        display: none;
    }
    ProfileFormScreen #form-error.-shown {
        display: block;
    }
    ProfileFormScreen #preview {
        height: auto;
        max-height: 4;
        border: round $primary;
        border-title-color: $text-accent;
        padding: 0 1;
    }
    ProfileFormScreen.-ascii #preview {
        border: ascii $primary;
    }
    ProfileFormScreen #form-buttons {
        height: auto;
        align-horizontal: right;
    }
    ProfileFormScreen #form-buttons Button {
        margin-left: 1;
    }
    """

    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("ctrl+s", "save", "Save", priority=True),
        Binding("escape", "cancel", "Cancel"),
    ]

    def __init__(
        self,
        choices: FormChoices,
        *,
        current: Profile | None,
        taken_names: tuple[str, ...],
        preset_model: str | None = None,
    ) -> None:
        """Make the form.

        Args:
            choices: The local files and the installs to choose from.
            current: The profile to edit, or None for a new profile.
            taken_names: The names of all profile files, also broken ones.
            preset_model: For a new profile, the alias of the model to start with (from
                another tab). None starts with the first local model.
        """
        super().__init__()
        self._choices = choices
        self._current = current
        self._taken = taken_names
        aliases = tuple(entry.model.alias for entry in choices.models)
        self._form_context = FormContext(current, taken_names, aliases)
        model = preset_model if preset_model is not None else (aliases[0] if aliases else "")
        projector = next(
            (entry.model.mmproj for entry in choices.models if entry.model.alias == model), None
        )
        known_projectors = {entry.model.alias for entry in choices.projectors}
        self._initial = initial_values(
            current,
            model=model,
            projector=projector if projector in known_projectors and projector else "",
            taken_names=taken_names,
            preset=preset_model is not None,
        )
        self._controls: dict[str, Input | Select[str]] = {}
        self._touched: set[str] = set()
        self._submitted = False
        self._saving = False
        self._suggestion: tuple[str, Suggestion] | None = None
        # The model that the suggestion was asked for. A change message that does not change the
        # model must not start a second worker: it would cancel the first before it runs.
        self._suggest_alias: str | None = None
        # The projector that the form chose by itself, from the model. A projector that the user
        # chose is kept when the model changes.
        self._auto_projector = self._initial[MMPROJ]
        self._projector_by_user = False
        self._snapshot: FormValues = dict(self._initial)
        # Flag fields are made when their group opens (about 30 widgets less at the start, and
        # the form opens faster). Until then their texts are here, and `values()` reads them.
        self._pending: FormValues = {
            flag_field_id(spec): self._initial[flag_field_id(spec)] for spec in FLAGS
        }
        self._built_groups: set[str] = set()
        # The texts that the last change message saw. A message that changes nothing (Textual
        # sends one when a `Select` is set up) must not clear an error or start a worker.
        self._seen: FormValues = dict(self._initial)

    # --- building ---------------------------------------------------------------------------

    def compose(self) -> ComposeResult:
        """Make the sections, the preview and the buttons."""
        title = "New profile" if self._current is None else f"Edit profile '{self._current.name}'"
        frame = Vertical(id="form-frame")
        frame.border_title = title
        with frame:
            with VerticalScroll(id="form-scroll", can_focus=False):
                yield Static("Model files", classes="section-header -first", markup=False)
                if self._current is None:
                    yield from self._input(NAME, "Name", placeholder="(required)")
                yield from self._select(MODEL, "Model", self._model_options())
                yield from self._select(MMPROJ, "Projector", self._projector_options())
                yield from self._select(DRAFT_MODEL, "Draft model", self._draft_options())
                yield Static("Server", classes="section-header", markup=False)
                yield from self._select(INSTALL, "llama.cpp install", self._install_options())
                yield from self._input(HOST, "Host")
                yield from self._input(PORT, "Port", placeholder="(auto)")
                yield Static("Resources", classes="section-header", markup=False)
                yield from self._input(CTX_SIZE, "Context size", placeholder="(default)")
                yield from self._input(GPU_LAYERS, "GPU layers", placeholder="(default)")
                yield from self._input(THREADS, "Threads", placeholder="(default)")
                yield from self._suggestion_panel()
                yield Static("Flags", classes="section-header", markup=False)
                for group in FLAG_GROUPS:
                    yield self._group(group)
                yield Static("Extra arguments", classes="section-header", markup=False)
                yield from self._input(EXTRA_ARGS, "Arguments", placeholder="(none)")
                yield Static("", id="parsed", markup=False)
            yield Static("", id="form-error", markup=False)
            preview = Static("", id="preview", markup=False)
            preview.border_title = "llama-server arguments"
            yield preview
            with HorizontalGroup(id="form-buttons"):
                yield Button(Content("[Ctrl+S] Save"), id="save", variant="primary", compact=True)
                yield Button(Content("[Esc] Cancel"), id="cancel", compact=True)
        yield Footer()

    def _input(
        self, field_id: str, label: str, *, placeholder: str = "", help_text: str | None = None
    ) -> ComposeResult:
        control = Input(
            value=self._initial[field_id], placeholder=placeholder, id=field_id, compact=True
        )
        self._controls[field_id] = control
        yield from self._field(field_id, label, control, help_text or _BASIC_HELP[field_id])

    def _select(
        self,
        field_id: str,
        label: str,
        options: list[tuple[str, str]],
        *,
        help_text: str | None = None,
    ) -> ComposeResult:
        value = self._initial[field_id]
        control: Select[str] = GlyphSelect(
            options,
            allow_blank=not options,
            value=value if any(option[1] == value for option in options) else Select.NULL,
            prompt="(no model files)",
            id=field_id,
            compact=True,
        )
        self._controls[field_id] = control
        yield from self._field(field_id, label, control, help_text or _BASIC_HELP[field_id])

    def _field(self, field_id: str, label: str, control: Widget, help_text: str) -> ComposeResult:
        with Vertical(classes="field", id=f"row-{field_id}"):
            with Horizontal(classes="field-line"):
                yield Label(label, classes="field-label")
                yield control
            yield Static(help_text, classes="field-note", id=f"note-{field_id}", markup=False)

    def _group(self, group: FlagGroup) -> Collapsible:
        specs = [spec for spec in FLAGS if spec.group == group]
        ascii_mode = is_ascii(self)
        used = any(self._initial[flag_field_id(spec)] != "" for spec in specs)
        fields: list[Widget] = []
        if used:
            # A group that has a value is open at the start, so its fields are made now.
            fields = self._group_fields(group)
        return Collapsible(
            *fields,
            title=self._group_title(group),
            collapsed=not used,
            collapsed_symbol=">" if ascii_mode else "▶",
            expanded_symbol="v" if ascii_mode else "▼",
            id=f"group-{group}",
        )

    def _group_fields(self, group: FlagGroup) -> list[Widget]:
        self._built_groups.add(group)
        fields: list[Widget] = []
        for spec in FLAGS:
            if spec.group == group:
                fields.extend(self._flag_field(spec))
        return fields

    async def _ensure_group(self, group: FlagGroup) -> None:
        """Make the fields of a group when they do not exist yet."""
        if group in self._built_groups:
            return
        contents = self.query_one(f"#group-{group}", Collapsible).query_one(Collapsible.Contents)
        await contents.mount(*self._group_fields(group))
        self._refresh_all()

    @on(Collapsible.Expanded)
    async def _group_expanded(self, event: Collapsible.Expanded) -> None:
        event.stop()
        group = (event.collapsible.id or "").removeprefix("group-")
        for name in FLAG_GROUPS:
            if name == group:
                await self._ensure_group(name)

    def _flag_field(self, spec: FlagSpec) -> list[Widget]:
        field_id = flag_field_id(spec)
        words = flag_words(spec)
        text = self._pending.pop(field_id)
        control: Input | Select[str]
        if words is None:
            control = Input(value=text, placeholder="(default)", id=field_id, compact=True)
        else:
            options = [("(default)", NONE_VALUE), *((word, word) for word in words)]
            control = GlyphSelect(
                options,
                allow_blank=False,
                value=text,
                id=field_id,
                compact=True,
            )
        self._controls[field_id] = control
        line = Horizontal(Label(spec.label, classes="field-label"), control, classes="field-line")
        note = Static(spec.help, classes="field-note", id=f"note-{field_id}", markup=False)
        # Built with children, not with `with`: a Collapsible takes its contents as arguments.
        return [Vertical(line, note, classes="field", id=f"row-{field_id}")]

    def _suggestion_panel(self) -> ComposeResult:
        panel = Vertical(id="suggest")
        panel.border_title = "Suggestion"
        with panel:
            yield Static("", id="suggest-head", markup=False)
            for key in ("ctx", "gpu"):
                with Horizontal(classes="suggest-row"):
                    yield Button("Apply", id=f"apply-{key}", compact=True)
                    yield Static("", id=f"suggest-{key}", classes="suggest-text", markup=False)

    def _model_options(self) -> list[tuple[str, str]]:
        options = [
            (
                self._model_label(
                    entry.model.alias, entry.model.size_bytes, entry.model.quantization
                )
                + (" (file missing)" if entry.missing else ""),
                entry.model.alias,
            )
            for entry in self._choices.models
        ]
        return self._with_stale(options, self._initial[MODEL], "(not a local model)")

    def _projector_options(self) -> list[tuple[str, str]]:
        options = [("(none)", NONE_VALUE)] + [
            (entry.model.alias, entry.model.alias) for entry in self._choices.projectors
        ]
        return self._with_stale(options, self._initial[MMPROJ], "(not a local projector)")

    def _draft_options(self) -> list[tuple[str, str]]:
        options = [("(none)", NONE_VALUE)] + [
            (entry.model.alias, entry.model.alias) for entry in self._choices.models
        ]
        return self._with_stale(options, self._initial[DRAFT_MODEL], "(not a local model)")

    def _install_options(self) -> list[tuple[str, str]]:
        fallback = self._choices.default_install
        default_label = (
            "(default install: none is set)"
            if fallback is None
            else f"(default install: now {fallback})"
        )
        options = [(default_label, NONE_VALUE)] + [
            (install.id, install.id) for install in self._choices.installs
        ]
        return self._with_stale(options, self._initial[INSTALL], "(not installed)")

    @staticmethod
    def _model_label(alias: str, size_bytes: int, quantization: str | None) -> str:
        details = [_gib(size_bytes)] + ([quantization] if quantization else [])
        return f"{alias}  ({', '.join(details)})"

    @staticmethod
    def _with_stale(options: list[tuple[str, str]], value: str, note: str) -> list[tuple[str, str]]:
        """Keep a value that is not a choice any more, so that a save does not drop it silently."""
        if value and not any(option[1] == value for option in options):
            return [*options, (f"{value} {note}", value)]
        return options

    def _group_title(self, group: FlagGroup, values: FormValues | None = None) -> str:
        specs = [spec for spec in FLAGS if spec.group == group]
        source = values if values is not None else self._initial
        count = sum(1 for spec in specs if source.get(flag_field_id(spec), "") != "")
        return f"{group}  ({count} set)" if count else group

    # --- state ------------------------------------------------------------------------------

    def on_mount(self) -> None:
        """Start the checks, the preview and the suggestion; put the focus on the first field."""
        self.set_class(is_ascii(self), "-ascii")
        self._snapshot = self.values()
        self._refresh_all()
        self._start_suggestion()
        first = NAME if self._current is None else MODEL
        self._controls[first].focus()

    def values(self) -> FormValues:
        """Return the text of each field now."""
        values: FormValues = {}
        for field_id, control in self._controls.items():
            if isinstance(control, Input):
                values[field_id] = control.value
            else:
                value = control.value
                values[field_id] = value if isinstance(value, str) else NONE_VALUE
        values.update(self._pending)
        if self._current is not None:
            values[NAME] = self._current.name
        return values

    def set_value(self, field_id: str, text: str) -> None:
        """Set one field, as the user does by typing or choosing.

        Args:
            field_id: The id of the field (`profiles_model.MODEL`, `flag_field_id(spec)`, ...).
            text: The text, or the value of a `Select` entry.
        """
        if field_id in self._pending:
            # The group is closed and its fields do not exist yet: no change message will come.
            self._pending[field_id] = text
            self._touched.add(field_id)
            self._set_form_error(None)
            self._refresh_all()
            return
        self._controls[field_id].value = text

    def is_dirty(self) -> bool:
        """Return True when a field differs from the start."""
        return self.values() != self._snapshot

    @on(Input.Changed)
    def _input_changed(self, event: Input.Changed) -> None:
        event.stop()
        self._field_changed(event.input.id)

    @on(Select.Changed)
    def _select_changed(self, event: Select.Changed) -> None:
        event.stop()
        self._field_changed(event.select.id)

    @on(Input.Submitted)
    def _input_submitted(self, event: Input.Submitted) -> None:
        event.stop()
        self.focus_next()

    def _field_changed(self, field_id: str | None) -> None:
        if field_id is None or field_id not in self._controls:
            return
        values = self.values()
        if values[field_id] == self._seen.get(field_id):
            return
        self._seen[field_id] = values[field_id]
        if field_id == MMPROJ and values[MMPROJ] != self._auto_projector:
            self._projector_by_user = True
        if field_id != MMPROJ or self._projector_by_user:
            self._touched.add(field_id)
        self._set_form_error(None)
        if field_id == MODEL and self._current is None and not self._projector_by_user:
            self._follow_model_projector(values[MODEL])
        self._refresh_all()
        if field_id == MODEL:
            self._start_suggestion()

    def _follow_model_projector(self, alias: str) -> None:
        """Choose the projector that was pulled with the model, as the form did at the start."""
        pulled = next(
            (entry.model.mmproj for entry in self._choices.models if entry.model.alias == alias),
            None,
        )
        known = {entry.model.alias for entry in self._choices.projectors}
        wanted = pulled if pulled is not None and pulled in known else NONE_VALUE
        self._auto_projector = wanted
        projector = self._controls[MMPROJ]
        if projector.value != wanted:
            projector.value = wanted

    def _refresh_all(self) -> None:
        values = self.values()
        errors = field_errors(values, self._form_context)
        glyph = glyphs_for(self).problem
        for field_id in self._controls:
            try:
                note = self.query_one(f"#note-{field_id}", Static)
                row = self.query_one(f"#row-{field_id}", Vertical)
            except NoMatches:
                # The fields of a group that opens now are not mounted yet; the group asks for
                # another refresh when they are.
                continue
            shown = field_id in errors and (self._submitted or field_id in self._touched)
            if shown:
                note.update(f"{glyph} {errors[field_id]}")
            else:
                note.update(self._help_of(field_id))
            row.set_class(shown, "-invalid")
            control = self._controls[field_id]
            control.set_class(shown, "-invalid")
        for group in FLAG_GROUPS:
            specs = [spec for spec in FLAGS if spec.group == group]
            title = self._group_title(group, values)
            if any(flag_field_id(spec) in errors for spec in specs):
                title += f"  {glyph} error"
            self.query_one(f"#group-{group}", Collapsible).title = title
        line = parse_arg_line(values.get(EXTRA_ARGS, ""))
        parsed = self.query_one("#parsed", Static)
        if line.error is not None:
            parsed.update("")
        elif line.args:
            shown_args = " ".join(f"[{arg}]" for arg in line.args)
            plural = "" if len(line.args) == 1 else "s"
            parsed.update(f"{len(line.args)} argument{plural}: {shown_args}")
        else:
            parsed.update("No extra arguments.")
        self._refresh_preview(values)
        self._refresh_suggestion_buttons(values)

    def _help_of(self, field_id: str) -> str:
        if field_id in _BASIC_HELP:
            return _BASIC_HELP[field_id]
        for spec in FLAGS:
            if flag_field_id(spec) == field_id:
                return spec.help
        return ""

    def _refresh_preview(self, values: FormValues) -> None:
        preview = self.query_one("#preview", Static)
        profile = preview_profile(values, self._form_context)
        if profile is None:
            preview.update("Not shown while a field has an error.")
            return
        args = require_context(self).services.profiles.preview(profile)
        preview.update("llama-server " + format_arg_line(args))

    # --- suggestion -------------------------------------------------------------------------

    def _start_suggestion(self) -> None:
        alias = self.values().get(MODEL, "")
        if alias == self._suggest_alias:
            return
        self._suggest_alias = alias
        head = self.query_one("#suggest-head", Static)
        entry = next((item for item in self._choices.models if item.model.alias == alias), None)
        self._suggestion = None
        if entry is None:
            head.update("Choose a model to get a suggestion.")
            self.query_one("#suggest-ctx", Static).update("")
            self.query_one("#suggest-gpu", Static).update("")
            self._refresh_suggestion_buttons(self.values())
            return
        head.update(f"Looking at '{alias}' and at the free VRAM.")
        self.query_one("#suggest-ctx", Static).update("")
        self.query_one("#suggest-gpu", Static).update("")
        profiles = require_context(self).services.profiles
        model = entry.model

        def work() -> tuple[int | None, Suggestion]:
            free = profiles.free_vram_bytes()
            return free, profiles.suggest(model, free)

        def done(result: tuple[int | None, Suggestion]) -> None:
            if self.values().get(MODEL, "") != alias:
                return
            free, suggestion = result
            self._suggestion = (alias, suggestion)
            vram = "no GPU found" if free is None else f"{_gib(free)} VRAM free"
            head.update(f"For '{alias}', with {vram}. Nothing is applied until you press Apply.")
            self._show_suggestion(suggestion)

        def failed(error: YyamaError) -> None:
            if self.values().get(MODEL, "") == alias:
                head.update(f"No suggestion: {error.message}")

        # A newer suggestion replaces an older one; `done` also drops an answer for a model
        # that is no longer in the field.
        run_blocking(self, work, done, on_error=failed, group="suggest")

    def _show_suggestion(self, suggestion: Suggestion) -> None:
        ctx = "no suggestion" if suggestion.ctx_size is None else str(suggestion.ctx_size)
        gpu = "no suggestion" if suggestion.gpu_layers is None else str(suggestion.gpu_layers)
        self.query_one("#suggest-ctx", Static).update(
            f"Context size: {ctx}. {suggestion.ctx_reason}"
        )
        self.query_one("#suggest-gpu", Static).update(f"GPU layers: {gpu}. {suggestion.gpu_reason}")
        self._refresh_suggestion_buttons(self.values())

    def _refresh_suggestion_buttons(self, values: FormValues) -> None:
        suggestion = None if self._suggestion is None else self._suggestion[1]
        for key, field_id, wanted in (
            ("ctx", CTX_SIZE, None if suggestion is None else suggestion.ctx_size),
            ("gpu", GPU_LAYERS, None if suggestion is None else suggestion.gpu_layers),
        ):
            button = self.query_one(f"#apply-{key}", Button)
            if wanted is None:
                button.disabled = True
                button.label = "Apply"
            elif values.get(field_id, "").strip() == str(wanted):
                button.disabled = True
                button.label = "Applied"
            else:
                button.disabled = False
                button.label = "Apply"

    @on(Button.Pressed, "#apply-ctx")
    def _apply_context(self) -> None:
        if self._suggestion is not None and self._suggestion[1].ctx_size is not None:
            self.set_value(CTX_SIZE, str(self._suggestion[1].ctx_size))
            self._refresh_suggestion_buttons(self.values())

    @on(Button.Pressed, "#apply-gpu")
    def _apply_gpu_layers(self) -> None:
        if self._suggestion is not None and self._suggestion[1].gpu_layers is not None:
            self.set_value(GPU_LAYERS, str(self._suggestion[1].gpu_layers))
            self._refresh_suggestion_buttons(self.values())

    # --- save and cancel --------------------------------------------------------------------

    def _set_form_error(self, text: str | None) -> None:
        box = self.query_one("#form-error", Static)
        box.update(text or "")
        box.set_class(text is not None, "-shown")

    async def _focus_field(self, field_id: str) -> None:
        spec = next((item for item in FLAGS if flag_field_id(item) == field_id), None)
        if spec is not None:
            group = self.query_one(f"#group-{spec.group}", Collapsible)
            await self._ensure_group(spec.group)
            group.collapsed = False
        control = self._controls[field_id]
        # After a refresh: a field of a group that was collapsed is not laid out until then.
        self.call_after_refresh(self._focus_now, control)

    def _focus_now(self, control: Widget) -> None:
        control.focus()
        control.scroll_visible(top=True)

    async def action_save(self) -> None:
        """Check the form, then create the profile or save the changes."""
        if self._saving:
            return
        self._submitted = True
        values = self.values()
        errors = field_errors(values, self._form_context)
        self._refresh_all()
        if errors:
            first = next(iter(errors))
            count = len(errors)
            plural = "s have" if count != 1 else " has"
            glyph = glyphs_for(self).problem
            self._set_form_error(f"{glyph} Not saved: {count} field{plural} a problem.")
            await self._focus_field(first)
            return
        self._set_form_error(None)
        profile = profile_from(values)
        profiles = require_context(self).services.profiles
        current = self._current
        if current is None:
            self._saving = True
            run_blocking(
                self,
                lambda: profiles.create(profile),
                self._saved,
                on_error=self._save_failed,
                group="save",
            )
            return
        changes = changes_between(current, profile)
        if not changes.changed_fields():
            show_info(self, f"Nothing changed in '{current.name}'.")
            self.dismiss(None)
            return
        self._saving = True
        run_blocking(
            self,
            lambda: profiles.edit(current.name, changes),
            self._saved,
            on_error=self._save_failed,
            group="save",
        )

    def _saved(self, profile: Profile) -> None:
        self._saving = False
        self.dismiss(profile.name)

    def _save_failed(self, error: YyamaError) -> None:
        self._saving = False
        # The form stays open with what the user typed; the message says what to change.
        glyph = glyphs_for(self).problem
        self._set_form_error(f"{glyph} Not saved: {error_text(error)}")

    def action_cancel(self) -> None:
        """Close the form; ask first when a field changed."""
        if not self.is_dirty():
            self.dismiss(None)
            return

        def answered(discard: bool | None) -> None:
            if discard:
                self.dismiss(None)

        app_of(self).push_screen(
            ConfirmDialog(
                "Discard your changes?", detail="The profile is not saved.", yes_label="Discard"
            ),
            answered,
        )

    @on(Button.Pressed, "#save")
    async def _save_pressed(self) -> None:
        await self.action_save()

    @on(Button.Pressed, "#cancel")
    def _cancel_pressed(self) -> None:
        self.action_cancel()

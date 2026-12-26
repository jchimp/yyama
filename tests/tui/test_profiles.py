"""Tests of the Profiles tab: list, details, form, suggestions and the actions."""

from datetime import UTC, datetime
from pathlib import Path

import pytest
from textual.pilot import Pilot
from textual.widgets import Button, Collapsible, DataTable, Input, Select, Static

from tests.tui.conftest import RunTui, wait_until
from tests.tui.fakes import FakeServices
from yyama.core.errors import YyamaError
from yyama.core.schemas import FileKind, Install, ModelFile, Profile
from yyama.profiles.rules import KEEP, BrokenProfile
from yyama.tui.screens.base import WIDE
from yyama.tui.screens.dashboard import DashboardScreen, StartProfileTask
from yyama.tui.screens.profiles import NewProfileTask, ProfilesScreen
from yyama.tui.screens.profiles_form import ProfileFormScreen
from yyama.tui.screens.profiles_model import (
    CTX_SIZE,
    EXTRA_ARGS,
    GPU_LAYERS,
    HOST,
    MMPROJ,
    MODEL,
    NAME,
    PORT,
)
from yyama.tui.widgets.action_bar import KeyButton
from yyama.tui.widgets.dialogs import ConfirmDialog, TextInputDialog

GIB = 1024**3


def make_model(
    alias: str,
    *,
    size_gib: float = 2,
    kind: FileKind = "model",
    context_length: int | None = 8192,
    block_count: int | None = 24,
    mmproj: str | None = None,
) -> ModelFile:
    return ModelFile(
        alias=alias,
        file=f"{alias}.gguf",
        size_bytes=int(size_gib * GIB),
        added_at=datetime(2026, 1, 1, tzinfo=UTC),
        kind=kind,
        mmproj=mmproj,
        context_length=context_length,
        block_count=block_count,
        quantization="Q4_K_M",
    )


def seed(fakes: FakeServices) -> None:
    """Two profiles, a broken file, three local files and one install."""
    profiles = fakes.profiles
    profiles.models = [
        make_model("smol", mmproj="smol-vision"),
        make_model("big", size_gib=30, context_length=131072, block_count=60),
        make_model("smol-vision", kind="mmproj", context_length=None, block_count=None),
    ]
    profiles.installs = [
        Install(
            id="b1-cuda",
            tag="b1",
            backend="cuda",
            server_path="llama-server.exe",
            installed_at=datetime(2026, 1, 1, tzinfo=UTC),
        )
    ]
    profiles.default_install = "b1-cuda"
    profiles.free_vram = 20 * GIB
    profiles.profiles = [
        Profile(name="fast", model="smol", port=8081, ctx_size=4096, gpu_layers="all"),
        Profile(
            name="main",
            model="big",
            flags={"temp": 0.7, "flash-attn": "on"},
            extra_args=["--alias", "my model"],
        ),
    ]
    profiles.default_profile = "main"
    profiles.broken = [BrokenProfile("junk", Path("junk.toml"), "junk.toml is not valid TOML.")]


@pytest.fixture
def seeded(fakes: FakeServices) -> FakeServices:
    seed(fakes)
    return fakes


async def open_tab(pilot: Pilot[None]) -> ProfilesScreen:
    await pilot.press("4")
    screen = pilot.app.screen
    assert isinstance(screen, ProfilesScreen)
    # The key changes the screen at once, but the screen composes its widgets in a later
    # step. On a machine under load the table is not there yet.
    await wait_until(pilot, lambda: bool(screen.query(DataTable)))
    table = screen.query_one(DataTable)
    await wait_until(pilot, lambda: table.row_count > 0)
    return screen


def table_text(screen: ProfilesScreen) -> str:
    table = screen.query_one(DataTable)
    lines = [
        " | ".join(str(cell) for cell in table.get_row_at(index))
        for index in range(table.row_count)
    ]
    return "\n".join(lines)


def static_text(screen: object, selector: str) -> str:
    assert isinstance(screen, ProfilesScreen | ProfileFormScreen)
    return str(screen.query_one(selector, Static).render())


async def open_form(pilot: Pilot[None], key: str) -> ProfileFormScreen:
    await pilot.press(key)
    await wait_until(pilot, lambda: isinstance(pilot.app.screen, ProfileFormScreen))
    form = pilot.app.screen
    assert isinstance(form, ProfileFormScreen)
    await pilot.pause()
    return form


async def wait_for_suggestion(pilot: Pilot[None], form: ProfileFormScreen) -> None:
    await wait_until(pilot, lambda: "Context size" in static_text(form, "#suggest-ctx"))


# --- list and details ----------------------------------------------------------------------


async def test_the_list_shows_status_default_and_the_broken_file(
    run_tui: RunTui, seeded: FakeServices
) -> None:
    seeded.profiles.running = {"fast"}
    async with run_tui(size=(120, 40)) as (_app, pilot):
        screen = await open_tab(pilot)
        assert screen.has_class(WIDE)
        text = table_text(screen)
        # Words as well as symbols: the state is never only a color or a mark.
        assert "running" in text.splitlines()[0]
        assert "fast" in text.splitlines()[0]
        assert "8081" in text
        assert "main (default)" in text
        assert "stopped" in text
        broken = next(line for line in text.splitlines() if "junk" in line)
        assert "unreadable" in broken
        assert "junk.toml is not valid TOML." in broken


async def test_the_details_panel_shows_the_selected_profile_and_its_arguments(
    run_tui: RunTui, seeded: FakeServices
) -> None:
    async with run_tui(size=(120, 40)) as (_app, pilot):
        screen = await open_tab(pilot)
        details = static_text(screen, "#details")
        assert "fast" in details
        assert "Listens on   127.0.0.1:8081" in details
        assert "llama-server -m <model-path> --host 127.0.0.1 --port 8081 -c 4096" in details
        await pilot.press("down", "down")
        details = static_text(screen, "#details")
        assert "--temp 0.7" in details
        assert "--alias 'my model'" in details
        assert "(default)" in details
        # The broken file shows its error in the panel, and only Delete is allowed.
        await pilot.press("up")
        assert "junk.toml is not valid TOML." in static_text(screen, "#details")
        enabled = {button.binding.action: not button.disabled for button in screen.query(KeyButton)}
        assert enabled["delete"]
        assert not enabled["edit"]
        assert not enabled["start"]
        assert not enabled["rename"]
        assert not enabled["default"]


async def test_an_empty_list_says_how_to_make_a_profile_and_where_to_get_a_model(
    run_tui: RunTui,
) -> None:
    async with run_tui() as (app, pilot):
        await pilot.press("4")
        screen = app.screen
        assert isinstance(screen, ProfilesScreen)
        await wait_until(pilot, lambda: "No profiles yet" in static_text(screen, "#empty"))
        text = static_text(screen, "#empty")
        assert "Press n" in text
        assert "Hugging Face" in text
        assert not screen.query_one(DataTable).display
        # With no model file, n does not open a form.
        await pilot.press("n")
        await pilot.pause()
        assert app.screen is screen


async def test_the_empty_text_does_not_send_the_user_away_when_a_model_exists(
    run_tui: RunTui, fakes: FakeServices
) -> None:
    fakes.profiles.models = [make_model("smol")]
    async with run_tui() as (app, pilot):
        await pilot.press("4")
        screen = app.screen
        assert isinstance(screen, ProfilesScreen)
        await wait_until(pilot, lambda: "No profiles yet" in static_text(screen, "#empty"))
        assert "Hugging Face" not in static_text(screen, "#empty")


@pytest.mark.parametrize("size", [(80, 24), (120, 40)])
async def test_the_details_are_below_the_list_at_every_width(
    run_tui: RunTui, seeded: FakeServices, size: tuple[int, int]
) -> None:
    async with run_tui(size=size) as (_app, pilot):
        screen = await open_tab(pilot)
        await wait_until(pilot, lambda: "127.0.0.1:8081" in static_text(screen, "#details"))
        await wait_until(pilot, lambda: screen.query_one("#details-panel").region.height > 0)
        listing = screen.query_one("#list-panel").region
        details = screen.query_one("#details-panel").region
        assert details.y >= listing.bottom
        assert details.width == listing.width
        # The action bar fits: every button is on screen.
        width = screen.size.width
        for button in screen.query(KeyButton):
            assert button.region.right <= width
        await pilot.press("down")
        assert "junk.toml is not valid TOML." in static_text(screen, "#details")


async def test_a_failed_read_is_shown_not_swallowed(run_tui: RunTui, fakes: FakeServices) -> None:
    fakes.profiles.error = YyamaError("config.toml is not valid.")
    async with run_tui() as (app, pilot):
        await pilot.press("4")
        await pilot.pause(0.2)
        assert any("config.toml is not valid." in n.message for n in app._notifications)


# --- the form: new -------------------------------------------------------------------------


async def test_a_new_profile_is_saved_with_common_flags_and_extra_args(
    run_tui: RunTui, seeded: FakeServices
) -> None:
    async with run_tui(size=(120, 40)) as (app, pilot):
        await open_tab(pilot)
        form = await open_form(pilot, "n")
        form.set_value(NAME, "chat")
        form.set_value(MODEL, "big")
        form.set_value("install", "b1-cuda")
        form.set_value(HOST, "0.0.0.0")
        form.set_value(PORT, "9000")
        form.set_value(CTX_SIZE, "16384")
        form.set_value(GPU_LAYERS, "all")
        form.set_value("threads", "8")
        form.set_value("flag-temp", "0.6")
        form.set_value("flag-top-k", "20")
        form.set_value("flag-reasoning", "off")
        form.set_value("flag-jinja", "on")
        form.set_value("flag-cache-type-k", "q8_0")
        form.set_value(EXTRA_ARGS, "--alias 'my model' --verbose")
        await pilot.pause()
        # The preview follows the fields.
        preview = static_text(form, "#preview")
        assert "--port 9000" in preview
        assert "--temp 0.6" in preview
        assert "--jinja" in preview
        assert "--alias 'my model' --verbose" in preview
        await pilot.pause()
        await pilot.press("ctrl+s")
        await wait_until(pilot, lambda: isinstance(app.screen, ProfilesScreen))
        created = [arg for name, arg in seeded.profiles.calls if name == "create"]
        assert created == [
            Profile(
                name="chat",
                model="big",
                install="b1-cuda",
                host="0.0.0.0",
                port=9000,
                ctx_size=16384,
                gpu_layers="all",
                threads=8,
                flags={
                    "temp": 0.6,
                    "top-k": 20,
                    "reasoning": "off",
                    "jinja": "on",
                    "cache-type-k": "q8_0",
                },
                extra_args=["--alias", "my model", "--verbose"],
            )
        ]
        screen = app.screen
        assert isinstance(screen, ProfilesScreen)
        await wait_until(pilot, lambda: "chat" in table_text(screen))


async def test_an_empty_field_is_not_passed(run_tui: RunTui, seeded: FakeServices) -> None:
    async with run_tui() as (app, pilot):
        await open_tab(pilot)
        form = await open_form(pilot, "n")
        form.set_value(NAME, "plain")
        await pilot.pause()
        await pilot.press("ctrl+s")
        await wait_until(pilot, lambda: isinstance(app.screen, ProfilesScreen))
        created = [arg for name, arg in seeded.profiles.calls if name == "create"]
        # The first local model, with the projector that was pulled with it; the rest is empty.
        assert created == [Profile(name="plain", model="smol", mmproj="smol-vision")]


async def test_the_form_is_made_from_the_catalog(run_tui: RunTui, seeded: FakeServices) -> None:
    from yyama.core.flags import FLAG_GROUPS, FLAGS

    async with run_tui() as (_app, pilot):
        await open_tab(pilot)
        form = await open_form(pilot, "n")
        # The fields of a group are made when it opens.
        for group in FLAG_GROUPS:
            form.query_one(f"#group-{group}", Collapsible).collapsed = False
        # Other widgets have the class `field` too, so a count of them proves nothing.
        await wait_until(pilot, lambda: all(form.query(f"#flag-{spec.name}") for spec in FLAGS))
        for spec in FLAGS:
            control = form.query_one(f"#flag-{spec.name}")
            assert isinstance(control, Input | Select)
            note = static_text(form, f"#note-flag-{spec.name}")
            assert note == spec.help
        for group in FLAG_GROUPS:
            assert form.query_one(f"#group-{group}")
        port = form.query_one("#port", Input)
        assert port.placeholder == "(auto)"
        assert form.query_one("#flag-top-k", Input).placeholder == "(default)"


async def test_the_model_can_be_preselected_by_a_task(
    run_tui: RunTui, seeded: FakeServices
) -> None:
    async with run_tui() as (app, pilot):
        app.navigation.go("profiles", NewProfileTask(model="big"))
        await wait_until(pilot, lambda: isinstance(app.screen, ProfileFormScreen))
        await pilot.pause()
        form = app.screen
        assert isinstance(form, ProfileFormScreen)
        values = form.values()
        assert values[MODEL] == "big"
        # A free name is made from the model.
        assert values[NAME] == "big"
        assert form.query_one("#model", Select).value == "big"


async def test_a_task_name_that_is_taken_gets_a_number_and_the_projector_follows(
    run_tui: RunTui, seeded: FakeServices
) -> None:
    seeded.profiles.profiles.append(Profile(name="smol", model="smol"))
    async with run_tui() as (app, pilot):
        app.navigation.go("profiles", NewProfileTask(model="smol"))
        await wait_until(pilot, lambda: isinstance(app.screen, ProfileFormScreen))
        await pilot.pause()
        form = app.screen
        assert isinstance(form, ProfileFormScreen)
        assert form.values()[NAME] == "smol-2"
        # The projector that was pulled with the model is the projector of the new profile.
        assert form.values()[MMPROJ] == "smol-vision"


async def test_a_name_that_is_taken_is_refused(run_tui: RunTui, seeded: FakeServices) -> None:
    async with run_tui() as (_app, pilot):
        await open_tab(pilot)
        form = await open_form(pilot, "n")
        form.set_value(NAME, "FAST")
        # The note follows an `Input.Changed` message: wait for it, a single pause can be short.
        await wait_until(
            pilot,
            lambda: "A profile named 'fast' exists already." in static_text(form, "#note-name"),
        )
        form.set_value(NAME, "junk")
        await wait_until(pilot, lambda: "'junk' exists already" in static_text(form, "#note-name"))


# --- validation ----------------------------------------------------------------------------


async def test_a_field_with_an_error_blocks_the_save_and_gets_the_focus(
    run_tui: RunTui, seeded: FakeServices
) -> None:
    async with run_tui() as (app, pilot):
        await open_tab(pilot)
        form = await open_form(pilot, "n")
        form.query_one("#group-Sampling", Collapsible).collapsed = False
        await pilot.pause(0.2)
        form.set_value(NAME, "x")
        form.set_value(PORT, "99999")
        form.set_value("flag-top-p", "2")
        await pilot.pause()
        await pilot.press("ctrl+s")
        await pilot.pause(0.2)
        assert isinstance(app.screen, ProfileFormScreen)
        assert not any(name == "create" for name, _ in seeded.profiles.calls)
        assert app.focused is form.query_one("#port")
        assert "The port must be a whole number from 1 to 65535." in static_text(form, "#note-port")
        # The message of the catalog; the group with the problem opens and says so.
        assert "The value of --top-p must be a number from 0 to 1." in static_text(
            form, "#note-flag-top-p"
        )
        assert "error" in form.query_one("#group-Sampling", Collapsible).title
        assert "Not saved: 2 fields have a problem." in static_text(form, "#form-error")
        # The preview is not drawn from a form that is not valid.
        assert "Not shown" in static_text(form, "#preview")


async def test_the_error_of_a_collapsed_group_opens_it(
    run_tui: RunTui, seeded: FakeServices
) -> None:
    async with run_tui() as (app, pilot):
        await open_tab(pilot)
        form = await open_form(pilot, "n")
        form.set_value(NAME, "x")
        form.set_value("flag-batch-size", "0")
        group = form.query_one("#group-Performance")
        assert group.collapsed  # type: ignore[attr-defined]
        await pilot.pause()
        await pilot.press("ctrl+s")
        await pilot.pause(0.3)
        assert not group.collapsed  # type: ignore[attr-defined]
        assert app.focused is form.query_one("#flag-batch-size")


async def test_the_error_of_the_feature_is_shown_in_the_form(
    run_tui: RunTui, seeded: FakeServices
) -> None:
    async with run_tui() as (app, pilot):
        await open_tab(pilot)
        form = await open_form(pilot, "n")
        form.set_value(NAME, "chat")
        seeded.profiles.error = YyamaError(
            "No local projector has the alias 'x'.", "There is no local projector."
        )
        await pilot.pause()
        await pilot.press("ctrl+s")
        await wait_until(pilot, lambda: "No local projector" in static_text(form, "#form-error"))
        assert "There is no local projector." in static_text(form, "#form-error")
        # The form stays open with what the user typed.
        assert app.screen is form
        assert form.values()[NAME] == "chat"


async def test_extra_arguments_are_split_with_quotes_and_shown(
    run_tui: RunTui, seeded: FakeServices
) -> None:
    async with run_tui() as (_app, pilot):
        await open_tab(pilot)
        form = await open_form(pilot, "n")
        form.set_value(EXTRA_ARGS, '--alias "my model" --path C:\\models\\a.gguf')
        await pilot.pause()
        assert static_text(form, "#parsed") == (
            "4 arguments: [--alias] [my model] [--path] [C:\\models\\a.gguf]"
        )
        form.set_value(EXTRA_ARGS, "--alias 'my")
        await pilot.pause()
        assert "A quote (') is opened and not closed." in static_text(form, "#note-extra_args")


# --- the form: edit ------------------------------------------------------------------------


async def test_edit_loads_the_values_and_saves_only_the_changes(
    run_tui: RunTui, seeded: FakeServices
) -> None:
    async with run_tui() as (app, pilot):
        await open_tab(pilot)
        await pilot.press("down", "down")  # fast, junk, main
        form = await open_form(pilot, "e")
        values = form.values()
        assert values[NAME] == "main"
        assert values[MODEL] == "big"
        assert values["flag-temp"] == "0.7"
        assert values["flag-flash-attn"] == "on"
        assert values[EXTRA_ARGS] == "--alias 'my model'"
        # The groups with a value are open and say how many are set; the others are closed.
        assert not form.query_one("#group-Sampling", Collapsible).collapsed
        assert form.query_one("#group-Draft", Collapsible).collapsed
        assert "1 set" in form.query_one("#group-Sampling", Collapsible).title
        # The name cannot change here.
        assert not form.query("#name")
        form.set_value("flag-temp", "0.2")
        form.set_value("flag-flash-attn", "")
        form.set_value(PORT, "9100")
        await pilot.pause()
        await pilot.press("ctrl+s")
        await wait_until(pilot, lambda: isinstance(app.screen, ProfilesScreen))
        edits = [arg for name, arg in seeded.profiles.calls if name == "edit"]
        assert len(edits) == 1
        name, changes = edits[0]  # type: ignore[misc]
        assert name == "main"
        assert changes.port == 9100
        assert changes.set_flags == {"temp": 0.2}
        assert changes.unset_flags == ("flash-attn",)
        # Everything else stays as it is.
        assert changes.model is KEEP
        assert changes.extra_args is KEEP
        assert changes.host is KEEP
        assert changes.changed_fields() == ["port", "flags"]
        saved = next(item for item in seeded.profiles.profiles if item.name == "main")
        assert saved.flags == {"temp": 0.2}
        assert saved.port == 9100


async def test_a_save_with_no_change_calls_nothing(run_tui: RunTui, seeded: FakeServices) -> None:
    async with run_tui() as (app, pilot):
        await open_tab(pilot)
        form = await open_form(pilot, "e")
        await pilot.pause()
        await pilot.press("ctrl+s")
        await wait_until(pilot, lambda: isinstance(app.screen, ProfilesScreen))
        assert not any(name == "edit" for name, _ in seeded.profiles.calls)
        assert any("Nothing changed in 'fast'" in n.message for n in app._notifications)
        assert form.is_attached is False


async def test_a_model_that_is_not_local_any_more_stays_a_choice(
    run_tui: RunTui, seeded: FakeServices
) -> None:
    seeded.profiles.profiles.append(Profile(name="old", model="gone"))
    async with run_tui() as (app, pilot):
        await open_tab(pilot)
        await pilot.press("down", "down", "down")  # fast, junk, main, old
        form = await open_form(pilot, "e")
        assert form.values()[MODEL] == "gone"
        select = form.query_one("#model", Select)
        assert select.value == "gone"
        assert "gone (not a local model)" in str(select.query_one("#label", Static).render())
        # Saving the port does not change the model, and is not refused for it.
        form.set_value(PORT, "9200")
        await pilot.pause()
        await pilot.press("ctrl+s")
        await wait_until(pilot, lambda: isinstance(app.screen, ProfilesScreen))
        edits = [arg for name, arg in seeded.profiles.calls if name == "edit"]
        assert edits[0][1].model is KEEP  # type: ignore[index]


async def test_escape_asks_only_when_something_changed(
    run_tui: RunTui, seeded: FakeServices
) -> None:
    async with run_tui() as (app, pilot):
        await open_tab(pilot)
        form = await open_form(pilot, "e")
        await pilot.press("escape")
        await wait_until(pilot, lambda: isinstance(app.screen, ProfilesScreen))
        form = await open_form(pilot, "e")
        form.set_value(PORT, "9300")
        await pilot.press("escape")
        await pilot.pause()
        assert isinstance(app.screen, ConfirmDialog)
        # The focus is on the safe answer.
        await pilot.press("n")
        await pilot.pause()
        assert app.screen is form
        await pilot.press("escape", "y")
        await wait_until(pilot, lambda: isinstance(app.screen, ProfilesScreen))
        assert not any(name == "edit" for name, _ in seeded.profiles.calls)


async def test_tab_moves_through_the_fields_then_save_and_cancel(
    run_tui: RunTui, seeded: FakeServices
) -> None:
    async with run_tui() as (app, pilot):
        await open_tab(pilot)
        form = await open_form(pilot, "n")
        assert app.focused is form.query_one("#name")
        await pilot.press("tab")
        assert app.focused is form.query_one("#model")
        await pilot.press("shift+tab", "shift+tab")
        # Shift+Tab from the first field goes round to the last control.
        assert app.focused is form.query_one("#cancel")
        await pilot.press("shift+tab")
        assert app.focused is form.query_one("#save")


async def test_q_and_the_tab_keys_do_nothing_in_the_form(
    run_tui: RunTui, seeded: FakeServices
) -> None:
    async with run_tui() as (app, pilot):
        await open_tab(pilot)
        form = await open_form(pilot, "n")
        await pilot.press("tab", "q", "3", "question_mark")
        assert app.is_running
        assert app.screen is form
        assert app.current_mode == "profiles"


# --- suggestions ---------------------------------------------------------------------------


async def test_the_suggestion_is_shown_and_applied_only_by_the_button(
    run_tui: RunTui, seeded: FakeServices
) -> None:
    seeded.profiles.free_vram = 20 * GIB
    async with run_tui(size=(120, 40)) as (_app, pilot):
        await open_tab(pilot)
        form = await open_form(pilot, "n")
        await wait_for_suggestion(pilot, form)
        # `smol` is 2 GiB and fits in 20 GiB: all layers; the context is its trained 8192.
        assert "Context size: 8192." in static_text(form, "#suggest-ctx")
        assert "GPU layers: all." in static_text(form, "#suggest-gpu")
        assert "20.0 GiB VRAM free" in static_text(form, "#suggest-head")
        # Shown, never applied.
        assert form.values()[CTX_SIZE] == ""
        assert form.values()[GPU_LAYERS] == ""
        assert ("suggest", ("smol", 20 * GIB)) in seeded.profiles.calls
        apply_ctx = form.query_one("#apply-ctx", Button)
        assert not apply_ctx.disabled
        apply_ctx.press()
        # A wait for the value, not one pause: the Pressed message reaches the form after some
        # hops, and on a busy machine one pause can end before it arrives.
        await wait_until(pilot, lambda: form.values()[CTX_SIZE] != "")
        assert form.values()[CTX_SIZE] == "8192"
        assert form.values()[GPU_LAYERS] == ""
        assert form.query_one("#apply-ctx", Button).disabled
        assert str(form.query_one("#apply-ctx", Button).label) == "Applied"
        form.query_one("#apply-gpu", Button).press()
        await wait_until(pilot, lambda: form.values()[GPU_LAYERS] != "")
        assert form.values()[GPU_LAYERS] == "all"


async def test_a_value_that_the_user_typed_is_not_overwritten_by_a_suggestion(
    run_tui: RunTui, seeded: FakeServices
) -> None:
    async with run_tui() as (_app, pilot):
        await open_tab(pilot)
        form = await open_form(pilot, "n")
        form.set_value(CTX_SIZE, "1000")
        await wait_for_suggestion(pilot, form)
        assert form.values()[CTX_SIZE] == "1000"
        # Choosing another model gets another suggestion, and still does not touch the field.
        form.set_value(MODEL, "big")
        await wait_until(pilot, lambda: "'big'" in static_text(form, "#suggest-head"))
        await wait_until(pilot, lambda: "Capped at 8192" in static_text(form, "#suggest-ctx"))
        assert form.values()[CTX_SIZE] == "1000"
        assert not form.query_one("#apply-ctx", Button).disabled


async def test_the_suggestion_with_no_gpu_says_so(run_tui: RunTui, seeded: FakeServices) -> None:
    seeded.profiles.free_vram = None
    async with run_tui() as (_app, pilot):
        await open_tab(pilot)
        form = await open_form(pilot, "n")
        await wait_for_suggestion(pilot, form)
        assert "no GPU found" in static_text(form, "#suggest-head")
        assert "GPU layers: 0." in static_text(form, "#suggest-gpu")


# --- rename, delete, default, start --------------------------------------------------------


async def test_rename_asks_for_a_name_and_keeps_the_profile_selected(
    run_tui: RunTui, seeded: FakeServices
) -> None:
    async with run_tui() as (app, pilot):
        screen = await open_tab(pilot)
        await pilot.press("down", "down", "r")
        dialog = app.screen
        assert isinstance(dialog, TextInputDialog)
        field = dialog.query_one(Input)
        assert field.value == "main"
        field.value = "fast"
        await pilot.press("enter")
        await pilot.pause()
        # The dialog stays open and says why.
        assert "A profile named 'fast' exists already." in str(
            dialog.query_one(".dialog--error", Static).render()
        )
        field.value = "primary"
        await pilot.press("enter")
        await wait_until(pilot, lambda: "primary (default)" in table_text(screen))
        assert ("rename", ("main", "primary")) in seeded.profiles.calls
        assert screen.query_one(DataTable).cursor_row == 2
        assert "primary" in static_text(screen, "#details")


async def test_rename_is_refused_while_the_server_runs(
    run_tui: RunTui, seeded: FakeServices
) -> None:
    seeded.profiles.running = {"fast"}
    async with run_tui() as (app, pilot):
        screen = await open_tab(pilot)
        await pilot.press("r")
        await pilot.pause(0.2)
        assert app.screen is screen
        assert not any(name == "rename" for name, _ in seeded.profiles.calls)
        assert any("Cannot rename the profile 'fast'" in n.message for n in app._notifications)


async def test_delete_is_confirmed(run_tui: RunTui, seeded: FakeServices) -> None:
    async with run_tui() as (app, pilot):
        screen = await open_tab(pilot)
        await pilot.press("down", "down", "d")
        await wait_until(pilot, lambda: isinstance(app.screen, ConfirmDialog))
        dialog = app.screen
        texts = " ".join(str(item.render()) for item in dialog.query(Static))
        assert "Delete the profile 'main'?" in texts
        assert "main.toml" in texts
        assert "is the default profile" in texts
        # The focus is on No, so Enter does not delete.
        assert dialog.focused is dialog.query_one("#no")
        await pilot.press("y")
        await wait_until(pilot, lambda: "main" not in table_text(screen))
        assert ("delete", None) not in seeded.profiles.calls
        assert seeded.profiles.default_profile == "main"  # the fake does not clear it
        assert [p.name for p in seeded.profiles.profiles] == ["fast"]


async def test_delete_does_nothing_when_cancelled(run_tui: RunTui, seeded: FakeServices) -> None:
    async with run_tui() as (app, pilot):
        screen = await open_tab(pilot)
        await pilot.press("d")
        await wait_until(pilot, lambda: isinstance(app.screen, ConfirmDialog))
        await pilot.press("escape")
        await pilot.pause(0.2)
        assert app.screen is screen
        assert [p.name for p in seeded.profiles.profiles] == ["fast", "main"]
        assert not any(name == "delete" for name, _ in seeded.profiles.calls)


async def test_delete_is_refused_while_the_server_runs(
    run_tui: RunTui, seeded: FakeServices
) -> None:
    seeded.profiles.running = {"fast"}
    async with run_tui() as (app, pilot):
        screen = await open_tab(pilot)
        await pilot.press("d")
        await pilot.pause(0.3)
        # No question is asked: the refusal comes first.
        assert app.screen is screen
        assert any("Cannot delete the profile 'fast'" in n.message for n in app._notifications)
        assert [p.name for p in seeded.profiles.profiles] == ["fast", "main"]


async def test_a_default_is_set_with_f(run_tui: RunTui, seeded: FakeServices) -> None:
    async with run_tui() as (_app, pilot):
        screen = await open_tab(pilot)
        await pilot.press("f")
        await wait_until(pilot, lambda: "fast (default)" in table_text(screen))
        assert seeded.profiles.default_profile == "fast"
        assert "main (default)" not in table_text(screen)


async def test_start_sends_the_dashboard_a_task(
    run_tui: RunTui, seeded: FakeServices, monkeypatch: pytest.MonkeyPatch
) -> None:
    received: list[object] = []
    monkeypatch.setattr(DashboardScreen, "on_task", lambda self, task: received.append(task))
    async with run_tui() as (app, pilot):
        await open_tab(pilot)
        await pilot.press("down", "down", "s")
        await pilot.pause()
        assert app.current_mode == "dashboard"
        assert received == [StartProfileTask("main")]


async def test_start_is_not_offered_for_a_running_profile(
    run_tui: RunTui, seeded: FakeServices
) -> None:
    seeded.profiles.running = {"fast"}
    async with run_tui() as (app, pilot):
        screen = await open_tab(pilot)
        start = next(b for b in screen.query(KeyButton) if b.binding.action == "start")
        assert start.disabled
        await pilot.press("s")
        await pilot.pause()
        assert app.current_mode == "profiles"


async def test_the_list_is_read_again_when_the_tab_opens(
    run_tui: RunTui, seeded: FakeServices
) -> None:
    async with run_tui() as (_app, pilot):
        screen = await open_tab(pilot)
        assert "stopped" in table_text(screen).splitlines()[0]
        await pilot.press("1")
        seeded.profiles.running = {"fast"}
        await pilot.press("4")
        await wait_until(pilot, lambda: "running" in table_text(screen).splitlines()[0])


async def test_the_form_works_in_ascii_mode_at_80_by_24(
    run_tui: RunTui, seeded: FakeServices
) -> None:
    async with run_tui(size=(80, 24), ascii_mode=True) as (app, pilot):
        await open_tab(pilot)
        form = await open_form(pilot, "n")
        form.set_value(NAME, "tiny")
        await pilot.pause()
        # Everything fits the width, and the buttons and the preview are on the screen.
        for widget in (form.query_one("#save"), form.query_one("#preview")):
            assert widget.region.right <= 80
            assert widget.region.bottom <= 24
        await pilot.pause()
        await pilot.press("ctrl+s")
        await wait_until(pilot, lambda: isinstance(app.screen, ProfilesScreen))
        assert any(name == "create" for name, _ in seeded.profiles.calls)

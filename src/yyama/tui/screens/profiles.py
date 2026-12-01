"""The Profiles tab (PRD 5.1).

ROADMAP row 14 builds it: list, form with one field per common flag, suggestions, default, start.
"""

from dataclasses import dataclass

from textual.app import ComposeResult
from textual.widgets import Static

from yyama.tui.screens.base import YyamaScreen


@dataclass(frozen=True)
class NewProfileTask:
    """A task from another screen for this tab: open the form for a new profile with this model.

    Send it with `go_to("profiles", NewProfileTask(...))`. Row 14 handles it in `on_task`.
    """

    model: str
    """The alias of the model."""


class ProfilesScreen(YyamaScreen):
    """The Profiles tab. Until ROADMAP row 14, it shows its title and the row that builds it."""

    TAB_ID = "profiles"
    CSS_PATH = "profiles.tcss"
    HELP = "The profiles: create, edit, set the default, start."

    def compose_body(self) -> ComposeResult:
        """Make the title and the note of the row that builds the screen."""
        yield Static("Profiles", classes="screen-title", markup=False)
        yield Static(
            (
                "ROADMAP row 14 builds this screen: list, form with one field per common flag, "
                "suggestions, default, start."
            ),
            classes="screen-placeholder",
            markup=False,
        )

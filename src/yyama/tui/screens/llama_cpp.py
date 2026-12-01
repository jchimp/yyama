"""The llama.cpp tab (PRD 5.1).

ROADMAP row 15 builds it: install a release, set the default, remove.
"""

from textual.app import ComposeResult
from textual.widgets import Static

from yyama.tui.screens.base import YyamaScreen


class LlamaCppScreen(YyamaScreen):
    """The llama.cpp tab. Until ROADMAP row 15, it shows its title and the row that builds it."""

    TAB_ID = "llama-cpp"
    CSS_PATH = "llama_cpp.tcss"
    HELP = "The llama.cpp installs: install a release, set the default, remove."

    def compose_body(self) -> ComposeResult:
        """Make the title and the note of the row that builds the screen."""
        yield Static("llama.cpp", classes="screen-title", markup=False)
        yield Static(
            "ROADMAP row 15 builds this screen: install a release, set the default, remove.",
            classes="screen-placeholder",
            markup=False,
        )

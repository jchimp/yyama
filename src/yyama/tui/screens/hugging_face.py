"""The Hugging Face tab (PRD 5.1).

ROADMAP row 12 builds it: search, repository file list, pull with progress.
"""

from textual.app import ComposeResult
from textual.widgets import Static

from yyama.tui.screens.base import YyamaScreen


class HuggingFaceScreen(YyamaScreen):
    """The Hugging Face tab. Until ROADMAP row 12, it shows its title and the row that builds it."""

    TAB_ID = "hugging-face"
    CSS_PATH = "hugging_face.tcss"
    HELP = "Search Hugging Face for GGUF models, see the files of a repository, and pull a model."

    def compose_body(self) -> ComposeResult:
        """Make the title and the note of the row that builds the screen."""
        yield Static("Hugging Face", classes="screen-title", markup=False)
        yield Static(
            "ROADMAP row 12 builds this screen: search, repository file list, pull with progress.",
            classes="screen-placeholder",
            markup=False,
        )

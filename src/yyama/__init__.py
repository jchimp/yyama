"""yyama: manage llama.cpp from a CLI and a TUI."""

from importlib.metadata import version

# One source for the version: `pyproject.toml`. The package is always installed (also with
# `uv sync`, as an editable install), so the metadata exists.
__version__ = version("yyama")

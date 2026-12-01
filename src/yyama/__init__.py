"""yyama: manage llama.cpp from a CLI and a TUI."""


def __getattr__(name: str) -> str:
    # `__version__` is read on first use, not at import: `importlib.metadata` takes about
    # 70 ms to load, and most commands do not need the version.
    if name != "__version__":
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    from importlib.metadata import version

    # One source for the version: `pyproject.toml`. The package is always installed (also
    # with `uv sync`, as an editable install), so the metadata exists.
    value = version("yyama")
    globals()["__version__"] = value
    return value

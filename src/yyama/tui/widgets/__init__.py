"""Shared widgets of the TUI. Screens use these and do not copy them (see `docs/TUI.md`).

Import from the modules (`yyama.tui.widgets.dialogs`); this package does not re-export, because
`transfers.py` imports `notice.py` and a re-export here would make an import cycle.
"""

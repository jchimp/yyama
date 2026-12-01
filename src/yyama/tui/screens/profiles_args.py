r"""The extra arguments of a profile as one line of text, and back.

A profile stores them as a list, one entry per argument, and `llama-server` gets the list with
no shell between. The form has one text line, so the line is divided here with the rules that a
shell user expects (the same as the reference application):

- Spaces divide arguments.
- `'...'` keeps everything between the quotes as it is.
- `"..."` keeps spaces; inside it, `\\"` is a quote and `\\` is a backslash.
- A backslash is a normal character everywhere else, so a Windows path (`C:\models\a.gguf`)
  needs no escape.
- `""` or `''` is an argument with no characters.
"""

import re
from dataclasses import dataclass

_NEEDS_QUOTES = re.compile(r"[\s\"']")


@dataclass(frozen=True)
class ArgLine:
    """The result of `parse_arg_line`.

    Attributes:
        args: The arguments, or an empty list when `error` is set.
        error: Why the line cannot be divided, or None.
    """

    args: list[str]
    error: str | None = None


def parse_arg_line(line: str) -> ArgLine:
    """Divide a line of text into arguments.

    Args:
        line: The text of the field.

    Returns:
        The arguments, or an error when a quote is opened and not closed.
    """
    args: list[str] = []
    current: list[str] = []
    # True from the first character or quote of an argument, so `""` gives an argument.
    started = False
    quote: str | None = None
    index = 0
    while index < len(line):
        char = line[index]
        if quote is None:
            if char in "\"'":
                quote = char
                started = True
            elif char.isspace():
                if started:
                    args.append("".join(current))
                    current = []
                    started = False
            else:
                current.append(char)
                started = True
        elif char == quote:
            quote = None
        elif quote == '"' and char == "\\" and line[index + 1 : index + 2] in ('"', "\\"):
            current.append(line[index + 1])
            index += 1
        else:
            current.append(char)
        index += 1
    if quote is not None:
        return ArgLine([], f"A quote ({quote}) is opened and not closed.")
    if started:
        args.append("".join(current))
    return ArgLine(args)


def format_arg_line(args: list[str]) -> str:
    """Write arguments as one line that `parse_arg_line` reads back to the same list.

    An argument gets quotes only when it needs them.

    Args:
        args: The arguments.
    """
    parts: list[str] = []
    for arg in args:
        if arg and not _NEEDS_QUOTES.search(arg):
            parts.append(arg)
        elif "'" not in arg:
            # Single quotes need no escape, so a path with spaces stays readable.
            parts.append(f"'{arg}'")
        else:
            escaped = arg.replace("\\", "\\\\").replace('"', '\\"')
            parts.append(f'"{escaped}"')
    return " ".join(parts)

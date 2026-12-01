"""The error type for problems that the user can act on."""


class YyamaError(Exception):
    """An error with a message for the user.

    `cli.py` prints the message (and the hint, when there is one) to stderr and exits with a
    code that is not zero. Raise it for every problem that the user can fix; let a programming
    error propagate as its own exception type, so that its traceback is not hidden.

    Attributes:
        message: What went wrong, in one or two sentences.
        hint: The next step for the user, for example "Use `yyama pull` first.".
    """

    def __init__(self, message: str, hint: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.hint = hint

    def __str__(self) -> str:
        return self.message if self.hint is None else f"{self.message} {self.hint}"

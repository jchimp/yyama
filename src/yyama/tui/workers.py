"""Run a blocking service call off the interface thread, and get the result back on it."""

import asyncio
from collections.abc import Callable

from textual.dom import DOMNode
from textual.worker import Worker

from yyama.core.errors import YyamaError
from yyama.tui.widgets.notice import show_error


def run_blocking[R](
    node: DOMNode,
    work: Callable[[], R],
    on_done: Callable[[R], object],
    *,
    on_error: Callable[[YyamaError], object] | None = None,
    group: str = "default",
    exclusive: bool = True,
    description: str = "",
) -> Worker[None]:
    """Run `work` in a thread; call `on_done` with its result on the interface thread.

    Why not a thread worker with `call_from_thread`: that call blocks the thread until the
    interface runs it, and it never returns when the app quits at the same moment. Here an
    async worker awaits the thread, so the callbacks run on the interface thread with no
    hand-off, and a quit only cancels the wait.

    A `YyamaError` goes to `on_error`, or to `show_error` when there is none. Any other
    exception is a bug: it is not caught, so Textual shows its traceback.

    Args:
        node: The screen or widget that owns the worker. Its workers end when it is removed.
        work: The blocking call, for example `lambda: services.files.list()`.
        on_done: Gets the result.
        on_error: Gets a `YyamaError`. None shows it as an error notification.
        group: The worker group. With `exclusive`, a new call cancels the one before in it.
        exclusive: Cancel the earlier worker of the same group (only the newest result counts).
        description: Shown in the Textual devtools.

    Returns:
        The worker.
    """

    async def runner() -> None:
        try:
            result = await asyncio.to_thread(work)
        except YyamaError as error:
            if on_error is None:
                show_error(node, error)
            else:
                on_error(error)
            return
        on_done(result)

    return node.run_worker(
        runner(), group=group, exclusive=exclusive, description=description or repr(work)
    )

"""Running long jobs without freezing the window.

Plan section 1 pairs ``asyncio`` with the Gio main loop. The approach here is the
conservative one: each long job gets a worker thread running its own event loop, and
every callback is marshalled back onto the GTK main thread with ``GLib.idle_add``.

That matters because **GTK is not thread-safe**. Touching a widget from the worker
thread appears to work and then corrupts the display or crashes minutes later, so no
callback given to this module is ever invoked off the main thread.
"""

from __future__ import annotations

import asyncio
import threading
from collections.abc import Callable, Coroutine
from typing import Any

import gi

gi.require_version("Gtk", "4.0")

from gi.repository import GLib  # noqa: E402

from flashgames.core.log import get_logger  # noqa: E402

__all__ = ["Job", "on_main_thread", "run_async"]

log = get_logger(__name__)


def on_main_thread(callback: Callable[..., Any], *args: Any) -> None:
    """Schedule ``callback(*args)`` on the GTK main loop."""

    def invoke() -> bool:
        try:
            callback(*args)
        except Exception:
            log.exception("UI callback failed")
        return GLib.SOURCE_REMOVE

    GLib.idle_add(invoke)


class Job:
    """A running background job, with a cancel flag the UI can set."""

    def __init__(self) -> None:
        self._cancelled = threading.Event()
        self.thread: threading.Thread | None = None

    @property
    def cancelled(self) -> bool:
        return self._cancelled.is_set()

    def cancel(self) -> None:
        self._cancelled.set()

    @property
    def running(self) -> bool:
        return self.thread is not None and self.thread.is_alive()


def run_async(
    factory: Callable[[], Coroutine[Any, Any, Any]],
    *,
    on_done: Callable[[Any], None] | None = None,
    on_error: Callable[[Exception], None] | None = None,
) -> Job:
    """Run a coroutine on a worker thread; deliver the result on the main thread.

    ``factory`` is a callable returning the coroutine rather than the coroutine
    itself, so the coroutine is created inside the worker's event loop — creating it
    on the main thread and awaiting it on another is a subtle way to bind it to the
    wrong loop.
    """
    job = Job()

    def worker() -> None:
        try:
            result = asyncio.run(factory())
        except Exception as exc:  # never let a worker thread kill the app
            log.exception("background job failed")
            if on_error is not None:
                on_main_thread(on_error, exc)
            return
        if on_done is not None and not job.cancelled:
            on_main_thread(on_done, result)

    thread = threading.Thread(target=worker, daemon=True, name="flashgames-job")
    job.thread = thread
    thread.start()
    return job


def progress_bridge(
    callback: Callable[[int, str], None],
) -> Callable[[int, str], None]:
    """Wrap a progress callback so it is always delivered on the main thread."""

    def bridged(pct: int, message: str) -> None:
        on_main_thread(callback, pct, message)

    return bridged

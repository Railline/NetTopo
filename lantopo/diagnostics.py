from __future__ import annotations

from datetime import datetime
import sys
import threading
import traceback
from pathlib import Path
from types import TracebackType

from lantopo.branding import USER_DATA_DIR


LOG_PATH = USER_DATA_DIR / "nettopo.log"
_MAX_LOG_BYTES = 2 * 1024 * 1024


def log_exception(
    context: str,
    exception: BaseException,
    traceback_object: TracebackType | None = None,
) -> Path:
    try:
        LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        if LOG_PATH.exists() and LOG_PATH.stat().st_size > _MAX_LOG_BYTES:
            LOG_PATH.write_text("", encoding="utf-8")
        details = "".join(
            traceback.format_exception(
                type(exception),
                exception,
                traceback_object if traceback_object is not None else exception.__traceback__,
            )
        )
        with LOG_PATH.open("a", encoding="utf-8") as handle:
            handle.write(f"[{datetime.now().isoformat(timespec='seconds')}] {context}\n")
            handle.write(details)
            handle.write("\n")
    except OSError:
        pass
    return LOG_PATH


def install_exception_logging() -> None:
    previous_hook = sys.excepthook

    def handle_exception(
        exception_type: type[BaseException],
        exception: BaseException,
        traceback_object: TracebackType | None,
    ) -> None:
        log_exception("Unhandled UI exception", exception, traceback_object)
        if sys.stderr is not None:
            previous_hook(exception_type, exception, traceback_object)

    previous_thread_hook = threading.excepthook

    def handle_thread_exception(arguments: threading.ExceptHookArgs) -> None:
        log_exception(
            f"Unhandled thread exception ({arguments.thread.name if arguments.thread else 'unknown'})",
            arguments.exc_value,
            arguments.exc_traceback,
        )
        if sys.stderr is not None:
            previous_thread_hook(arguments)

    sys.excepthook = handle_exception
    threading.excepthook = handle_thread_exception

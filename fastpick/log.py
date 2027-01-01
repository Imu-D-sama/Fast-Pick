"""Logging to %APPDATA%/FastPick/logs, and to the Log page through a listener."""
import collections
import logging
import logging.handlers
import platform
import re
import sys
import threading

from .paths import FROZEN, LOG_FILE

log = logging.getLogger(__name__)

_JWT = re.compile(r"eyJ[\w-]+\.[\w-]+\.[\w-]*")
_UUID = re.compile(r"\b([0-9a-f]{4})[0-9a-f]{4}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\b", re.I)


class SafeFormatter(logging.Formatter):
    """People post their logs in issues, so login tokens and full player ids never get in."""

    def format(self, record):
        return _UUID.sub(r"\1…", _JWT.sub("[token]", super().format(record)))


class MemoryHandler(logging.Handler):
    """Keeps recent lines for the Log page and passes new ones to a listener."""

    def __init__(self, size=2000):
        super().__init__()
        self.lines = collections.deque(maxlen=size)
        self.listener = None

    def emit(self, record):
        line = self.format(record)
        self.lines.append(line)
        if self.listener:
            try:
                self.listener(line)
            except Exception:  # the window is already gone. Logging must never stop the app
                self.listener = None


memory = MemoryHandler()


def setup(version, debug=False):
    root = logging.getLogger()
    root.setLevel(logging.DEBUG if debug else logging.INFO)
    formatter = SafeFormatter("%(asctime)s %(levelname)-7s %(threadName)s %(name)s: %(message)s")
    handlers = [memory]
    try:
        handlers.append(logging.handlers.RotatingFileHandler(
            LOG_FILE, maxBytes=1_000_000, backupCount=3, encoding="utf-8"))
    except OSError as e:
        print(f"Can't write the log file: {e}", file=sys.stderr or sys.stdout)
    if sys.stderr:  # None in the windowed exe
        handlers.append(logging.StreamHandler())
    for handler in handlers:
        handler.setFormatter(formatter)
        root.addHandler(handler)
    logging.getLogger("urllib3").setLevel(logging.WARNING)

    sys.excepthook = lambda *exc: log.critical("Unhandled error", exc_info=exc)
    threading.excepthook = lambda a: log.critical(
        "Unhandled error in %s", a.thread.name if a.thread else "a thread",
        exc_info=(a.exc_type, a.exc_value, a.exc_traceback))
    log.info("Fast Pick %s starting (%s, Python %s, %s)", version,
             "exe" if FROZEN else "source", platform.python_version(), platform.platform())


def set_debug(enabled):
    logging.getLogger().setLevel(logging.DEBUG if enabled else logging.INFO)
    log.info("Detailed logging %s", "on" if enabled else "off")

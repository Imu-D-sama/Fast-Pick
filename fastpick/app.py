import ctypes
import logging
import os
import sys
import time

from . import log as logs
from . import paths, updater
from .config import Config

log = logging.getLogger(__name__)
TITLE = "Fast Pick"


def _only_copy(wait):
    """False when Fast Pick is already open, after bringing it to the front.

    Right after an update the old version may still be closing, so that case waits for it.
    """
    if sys.platform != "win32":
        return True
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateMutexW.restype = ctypes.c_void_p
    deadline = time.monotonic() + (20 if wait else 0)
    while True:
        handle = kernel32.CreateMutexW(None, False, "FastPickMainProcess")
        if ctypes.get_last_error() != 183:  # ERROR_ALREADY_EXISTS
            return True                      # the handle stays open until the app closes
        kernel32.CloseHandle(ctypes.c_void_p(handle))
        if time.monotonic() >= deadline:
            break
        time.sleep(0.2)
    user32 = ctypes.WinDLL("user32")
    user32.FindWindowW.restype = ctypes.c_void_p
    window = ctypes.c_void_p(user32.FindWindowW(None, TITLE))
    if window:
        user32.ShowWindow(window, 9)  # SW_RESTORE
        user32.SetForegroundWindow(window)
    return False


def main(version):
    args = sys.argv[1:]
    paths.make_dirs()
    if not _only_copy(wait=updater.UPDATED_FLAG in args):
        return 0
    logs.setup(version, debug="--debug" in args or "-d" in args)
    if paths.FROZEN:
        updater.clean_up(sys.executable)
    elif sys.platform == "win32":
        # Otherwise the taskbar shows the window as Python, with Python's icon
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("ImuDsama.FastPick")
    config = Config()

    code = 1
    try:
        from .ui.window import run
        code = run(version, config)
        log.info("Closed")
    except Exception as e:
        log.critical("Fast Pick crashed", exc_info=True)
        if paths.FROZEN:
            ctypes.windll.user32.MessageBoxW(None, f"{e}\n\nDetails are in {paths.LOG_FILE}", f"{TITLE} crashed", 0x10)
    finally:
        logging.shutdown()
        # Requests still waiting for an answer would otherwise keep the process open
        os._exit(code)

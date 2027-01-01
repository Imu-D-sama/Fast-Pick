"""Starts dist/Fast-Pick.exe and checks that its main window opens, stays open and closes."""
import subprocess
import sys
import time

import win32con
import win32gui

TIMEOUT = 60  # seconds to wait for the main window
STABLE = 5    # seconds it then has to stay open without a crash dialog


def visible_windows():
    windows = []

    def add(hwnd, _):
        if win32gui.IsWindowVisible(hwnd):
            windows.append((win32gui.GetClassName(hwnd), win32gui.GetWindowText(hwnd)))

    win32gui.EnumWindows(add, None)
    return windows


def check():
    deadline = time.monotonic() + TIMEOUT
    opened_at = None
    while True:
        windows = visible_windows()
        now = time.monotonic()
        if any("Unhandled exception" in title for _, title in windows):
            return "the app crashed while starting"
        # Other windows can flash up first, so only the main window counts
        if any(kind.startswith("Qt") and title == "Fast Pick" for kind, title in windows):
            opened_at = opened_at or now
            if now - opened_at >= STABLE:
                return None
        else:
            opened_at = None
        if now > deadline:
            return f"the main window did not open. Visible windows: {windows}"
        time.sleep(0.25)


def check_close(process):
    window = win32gui.FindWindow(None, "Fast Pick")
    win32gui.PostMessage(window, win32con.WM_CLOSE, 0, 0)
    try:
        code = process.wait(15)
    except subprocess.TimeoutExpired:
        return "the process kept running after its window was closed"
    return f"it closed with code {code}" if code else None


process = subprocess.Popen(["dist/Fast-Pick.exe"])
try:
    error = check() or check_close(process)
finally:
    subprocess.run(["taskkill", "/F", "/T", "/IM", "Fast-Pick.exe"], capture_output=True)
if error:
    sys.exit(f"::error::Fast-Pick.exe: {error}")
print("The main window opened, stayed open and closed cleanly")

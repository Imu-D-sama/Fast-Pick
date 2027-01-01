"""Finds, downloads and installs new releases from GitHub.

Windows lets a running exe be renamed but not deleted. So the new exe is downloaded next to
the old one and checked, then the two are swapped by renaming. Until the swap succeeds the old
exe is untouched, and the new version deletes the old one when it starts.
"""
import hashlib
import logging
import os
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path

import requests

from . import net
from .paths import FROZEN

log = logging.getLogger(__name__)

API = "https://api.github.com/repos/imu-D-sama/Fast-Pick/releases/latest"
PAGE = "https://github.com/imu-D-sama/Fast-Pick/releases/latest"
ASSET = "Fast-Pick.exe"
UPDATED_FLAG = "--updated"


class UpdateError(Exception):
    """The message can be shown to the user."""


@dataclass(frozen=True)
class Release:
    version: str
    url: str
    size: int
    sha256: str


def parse_version(version):
    """Turns "3.10" into (3, 10) so that 3.10 counts as newer than 3.9."""
    parts = [int(part) for part in version.strip().lstrip("vV").split(".")]
    while len(parts) > 1 and parts[-1] == 0:
        parts.pop()
    return tuple(parts)


def check(current):
    """The newer Release, or None when up to date."""
    try:
        r = net.shared.get(API, timeout=(5, 10), headers={"Accept": "application/vnd.github+json"})
        r.raise_for_status()
        release = r.json()
        newer = parse_version(release["tag_name"]) > parse_version(current)
    except (requests.RequestException, ValueError, KeyError) as e:
        raise UpdateError("Couldn't check for updates") from e
    if not newer:
        log.info("Up to date (%s)", current)
        return None
    asset = next((a for a in release.get("assets") or [] if a["name"] == ASSET), None)
    if not asset:
        log.warning("Release %s has no %s", release["tag_name"], ASSET)
        return None
    algorithm, _, digest = (asset.get("digest") or "").partition(":")
    log.info("Update found: %s > %s", current, release["tag_name"])
    return Release(release["tag_name"], asset["browser_download_url"], asset["size"],
                   digest if algorithm == "sha256" else "")


def can_install():
    return FROZEN and sys.platform == "win32"


def download(release, exe, progress=lambda percent: None):
    """Downloads next to the exe and checks every byte. Returns the new file."""
    new = Path(f"{exe}.new")
    digest, received = hashlib.sha256(), 0
    try:
        with net.shared.get(release.url, stream=True, timeout=(5, 30)) as r, open(new, "wb") as f:
            r.raise_for_status()
            for chunk in r.iter_content(256 * 1024):
                f.write(chunk)
                digest.update(chunk)
                received += len(chunk)
                progress(min(received * 100 // max(release.size, 1), 100))
        if received != release.size or (release.sha256 and digest.hexdigest() != release.sha256):
            log.error("Bad download: %d of %d bytes", received, release.size)
            raise UpdateError("The download was damaged, try again")
    except (requests.RequestException, OSError) as e:
        new.unlink(missing_ok=True)
        log.error("Update download failed: %s", e)
        if isinstance(e, PermissionError):
            raise UpdateError("Can't write to the app's folder. Move Fast-Pick.exe somewhere else or update manually") from e
        raise UpdateError("The download failed, try again") from e
    except UpdateError:
        new.unlink(missing_ok=True)
        raise
    log.info("Downloaded %s", release.version)
    return new


def install(new, exe):
    """Swaps the exes and starts the new one. The app has to close right after."""
    exe = Path(exe)
    old = Path(f"{exe}.old")
    try:
        old.unlink(missing_ok=True)
        os.replace(exe, old)
    except OSError as e:
        log.error("Could not move the old exe: %s", e)
        raise UpdateError("Couldn't replace the app, please update manually") from e
    try:
        os.replace(new, exe)
        # Without the variable the new exe looks for the old exe's temp folder and fails to start
        subprocess.Popen([str(exe), UPDATED_FLAG], cwd=exe.parent, close_fds=True,
                         env=dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT="1"))
    except OSError as e:
        log.error("Could not start the new exe, going back: %s", e)
        os.replace(old, exe)
        raise UpdateError("Couldn't start the new version, please update manually") from e
    log.info("New version started")


def clean_up(exe):
    """Deletes what an update left behind. The old exe can stay in use for a few seconds."""
    leftovers = [p for p in (Path(f"{exe}.old"), Path(f"{exe}.new")) if p.exists()]

    def work():
        for path in leftovers:
            for _ in range(60):
                try:
                    path.unlink(missing_ok=True)
                    log.info("Removed %s", path.name)
                    break
                except OSError:
                    time.sleep(0.5)

    if leftovers:
        threading.Thread(target=work, name="cleanup", daemon=True).start()

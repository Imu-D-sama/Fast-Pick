import os
import sys
import tempfile
import traceback
from pathlib import Path

import pytest

# Before anything imports fastpick, so tests never touch the real settings
os.environ["APPDATA"] = tempfile.mkdtemp()
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastpick import paths  # noqa: E402

paths.make_dirs()

errors = []
sys.excepthook = lambda *exc: errors.append(exc)


@pytest.fixture(autouse=True)
def no_hidden_errors():
    """Errors inside Qt callbacks don't reach the test on their own."""
    errors.clear()
    yield
    assert not errors, "".join(traceback.format_exception(*errors[0]))

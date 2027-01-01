"""Opens the real window against the fake game and uses every page."""
import time

import pytest
from PyQt6.QtWidgets import QApplication, QLabel

from fastpick.config import Config
from fastpick.riot import INGAME, MENUS, PREGAME
from fastpick.ui import theme, window

from fakes import FakeClient, game_data, puuid


@pytest.fixture(scope="module")
def app():
    app = QApplication.instance() or QApplication([])
    app.setStyle("Fusion")
    return app


@pytest.fixture
def win(app, tmp_path, monkeypatch):
    client = FakeClient()
    data = game_data(tmp_path)
    monkeypatch.setattr(window, "RiotClient", lambda region: client)
    monkeypatch.setattr(window, "GameData", lambda: data)
    monkeypatch.setattr(data, "update", lambda version="": False)
    monkeypatch.setattr("fastpick.engine.IDLE", 0.05)
    monkeypatch.setattr("fastpick.engine.ACTIVE", 0.05)
    config = Config(tmp_path / "config.json")
    config["CheckForUpdates"] = False
    config["delay"] = 0.0
    theme.apply("Dark")
    w = window.Window("3.4", config)
    w.show()
    yield w
    w.close()


def until(condition, seconds=5):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        QApplication.processEvents()
        if condition():
            return
        time.sleep(0.01)
    raise AssertionError("timed out")


def test_instalock_from_the_window(win):
    client, page = win.ctx.client, win.instalock
    until(lambda: "In the lobby" in win._game.text())
    assert not page.dodge_button.isEnabled()
    page.picker.list.setCurrentRow(next(i for i in range(page.picker.list.count()) if page.picker.list.item(i).text() == "Sova"))
    assert win.ctx.config["agent"] == "Sova"
    page.toggle()
    client.loop = PREGAME
    until(lambda: page.status.text() == "Locked Sova")
    until(lambda: "Defender" in win._game.text() and page.dodge_button.isEnabled())
    page.dodge_button.click()
    until(lambda: client.loop == MENUS)
    until(lambda: not page.dodge_button.isEnabled())


def test_changing_modes_keeps_each_choice(win):
    page, config = win.instalock, win.ctx.config
    page.picker._on_current(page.picker.list.item(3))
    agent = config["agent"]
    page._set_mode("Map")
    assert set(config["mapAgentSelect"].values()) == {"None"}, "showing a map must not assign an agent"
    page.maps.setCurrentRow(2)
    page.picker.list.setCurrentRow(5)
    assert [v for v in config["mapAgentSelect"].values() if v != "None"] == [page.picker.list.item(5).text()]
    page._set_mode("Random")
    page._set_mode("Normal")
    assert config["agent"] == agent and page.picker.list.currentItem().text() == agent


def test_players_and_loadouts(win):
    client = win.ctx.client
    client.loop = INGAME
    until(lambda: win.players.button.isEnabled() and win.loadouts.button.isEnabled())
    win.players.button.click()
    table = win.players.table
    until(lambda: table.rowCount() == 10 and all(table.item(i, 7).text() == "30%" for i in range(10)))
    until(win.players.button.isEnabled)
    table.selectRow(3)
    win.players.copy_name()
    assert QApplication.clipboard().text() == "Player 3#EUW"
    win.loadouts.button.click()
    until(lambda: win.loadouts.players.count() == 9 and win.loadouts.guns.count() == 20)
    assert win.loadouts.status.text() == "9 players"


def test_weapon_order(win):
    page, config = win.settings, win.ctx.config
    from PyQt6.QtCore import Qt
    page.weapons.item(0).setCheckState(Qt.CheckState.Unchecked)
    assert config["skinsOrder"][0] == "Phantom" and "Vandal" not in config["skinsOrder"]
    page._reset_weapons()
    assert config["skinsOrder"][0] == "Vandal"


def test_themes_and_pages(win):
    for choice in ("Light", "Dark", "System"):
        win.settings._set_theme(choice)
        for i in range(len(win.pages)):
            win.open_page(i)
            QApplication.processEvents()


def test_pictures_are_downloaded_once(app, tmp_path, monkeypatch):
    from PyQt6.QtCore import QBuffer
    from PyQt6.QtGui import QImage

    from fastpick.ui.images import Images
    picture, buffer, downloads = QImage(200, 100, QImage.Format.Format_ARGB32), QBuffer(), []
    picture.fill(0xFFFF0000)
    buffer.open(QBuffer.OpenModeFlag.WriteOnly)
    picture.save(buffer, "PNG")
    answer = type("R", (), {"content": bytes(buffer.data()), "raise_for_status": lambda s: None})()

    def start(ratio):
        images, got = Images(tmp_path), {}
        monkeypatch.setattr(images._session, "get", lambda url, **_: downloads.append(url) or answer)
        images.get("u", 50, 50, lambda p: got.__setitem__("fit", p))
        images.get("u", 50, 50, lambda p: got.__setitem__("fill", p), fill=True)
        assert not got
        images.resume(ratio)
        until(lambda: len(got) == 2)
        images.close()
        return got

    got = start(1.0)
    assert (got["fit"].width(), got["fit"].height()) == (50, 25) and got["fill"].height() == 50
    got = start(2.0)
    assert got["fit"].width() == 100 and got["fit"].deviceIndependentSize().width() == 50
    assert downloads == ["u"]


def test_closing_right_away(win):
    win.close()
    QApplication.processEvents()


@pytest.mark.parametrize("crash, code, logged", [(False, 0, "Closed"), (True, 1, "Fast Pick crashed")])
def test_the_process_always_ends(tmp_path, crash, code, logged):
    import os
    import subprocess
    import sys
    from pathlib import Path
    script = f"""
import sys; sys.argv = ["main.py"]
from PyQt6.QtCore import QTimer
from fastpick.ui import window
show = window.Window.showEvent
def closing(self, event):
    show(self, event); QTimer.singleShot(300, self.close)
window.Window.showEvent = closing
if {crash}: window.Window.__init__ = lambda *a: 1 / 0
from fastpick.app import main
main("3.4")
"""
    env = dict(os.environ, APPDATA=str(tmp_path), LOCALAPPDATA=str(tmp_path))
    process = subprocess.run([sys.executable, "-c", script], env=env, cwd=Path(__file__).parent.parent, timeout=30,
                             capture_output=True, text=True)
    text = (tmp_path / "FastPick" / "logs" / "fast-pick.log").read_text(encoding="utf-8")
    assert process.returncode == code, process.stderr
    assert logged in text and ("Unhandled" not in text)


def test_deathmatch_with_14_players(win):
    client, table = win.ctx.client, win.players.table
    client.deathmatch, client.hidden = 14, {puuid(5)}
    client.loop = INGAME
    until(win.players.button.isEnabled)
    win.players.button.click()
    until(lambda: table.rowCount() == 14 and all(table.item(i, 7).text() == "30%" for i in range(14)))
    until(win.players.button.isEnabled)
    names = [table.item(i, 0).text() for i in range(14)]
    assert names[0] == "Player 0#EUW (you)" and len(set(names)) == 14 and "Hidden name" in names
    assert "Attacker" not in win._game.text() and "Defender" not in win._game.text()
    assert all(table.item(i, 0).toolTip() == "" for i in range(14)), "nobody has a side"
    win.loadouts.button.click()
    until(lambda: win.loadouts.players.count() == 13 and win.loadouts.guns.count() == 20)
    assert sum("Hidden name" in win.loadouts.players.item(i).text() for i in range(13)) == 1


def test_decoding_pictures_does_not_block_the_window():
    import random
    import threading

    from PyQt6.QtCore import QBuffer
    from PyQt6.QtGui import QImage

    from fastpick.ui.images import _decode
    picture, buffer = QImage(4000, 2000, QImage.Format.Format_ARGB32), QBuffer()
    bits = picture.bits()
    bits.setsize(picture.sizeInBytes())
    bits[:] = random.randbytes(16000) * 2000
    buffer.open(QBuffer.OpenModeFlag.WriteOnly)
    picture.save(buffer, "PNG")
    took = []

    def decode():
        started = time.perf_counter()
        assert _decode(bytes(buffer.data()), 180, 80, False).width() == 160
        took.append(time.perf_counter() - started)
    thread = threading.Thread(target=decode)
    last, longest = time.perf_counter(), 0
    thread.start()
    while thread.is_alive():
        time.sleep(0.001)
        now = time.perf_counter()
        last, longest = now, max(longest, now - last)
    assert took and longest < took[0] / 2


def test_logo_is_sharp(win):
    """It was blurry when the smallest picture of the icon file was stretched."""
    from PyQt6.QtGui import QIcon

    from fastpick.paths import resource
    icon = QIcon(resource("Fast-Pick.ico"))
    sizes = {s.width() for s in icon.availableSizes()}
    assert {16, 24, 32, 48, 64, 256} <= sizes
    logo = next(w.pixmap() for w in win.findChildren(QLabel) if not w.pixmap().isNull())
    assert logo.toImage() == icon.pixmap(32, 32).toImage()

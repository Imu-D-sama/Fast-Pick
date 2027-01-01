"""Opens the real window against the fake game and uses every page."""
import time

import pytest
from PyQt6.QtWidgets import QApplication

from fastpick.config import Config
from fastpick.riot import INGAME, MENUS, PREGAME
from fastpick.ui import theme, window

from fakes import FakeClient, game_data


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

import time

import pytest
from PyQt6.QtCore import Qt

from fastpick.config import Config
from fastpick.engine import LOCK_ATTEMPTS, Engine
from fastpick.riot import INGAME, MENUS, PREGAME, NotRunning, RiotClient, RiotError

from fakes import FakeClient, game_data


@pytest.fixture
def game(tmp_path):
    client, config, data = FakeClient(), Config(tmp_path / "config.json"), game_data(tmp_path)
    config["delay"] = 0.0
    config["agent"] = "Jett"
    engine = Engine(client, config, data)
    engine.messages = []
    # Direct, because no event loop runs here to deliver messages from the engine's thread
    engine.status.connect(lambda text, level: engine.messages.append((text, level)), Qt.ConnectionType.DirectConnection)
    yield engine, client, config, data
    engine.stop()
    if engine._thread.is_alive():
        engine._thread.join(5)
        assert not engine._thread.is_alive()


def step(engine):
    """One round of the engine's own loop, without the pause."""
    engine._wake.clear()
    return engine._tick()


def enter(engine, client, ticks=3):
    client.loop = PREGAME
    for _ in range(ticks):
        step(engine)


def test_locks_the_agent(game):
    engine, client, _, data = game
    engine.arm(True)
    step(engine)
    enter(engine, client)
    assert client.team[0]["CharacterID"] == data.agent_named("Jett")["id"]
    assert client.team[0]["CharacterSelectionState"] == "locked"
    assert engine.messages[-1] == ("Locked Jett", "good")
    assert client.count("/lock/") == 1


def test_only_selects_in_hover_mode(game):
    engine, client, config, _ = game
    config["instalockMode"] = "Hover"
    engine.arm(True)
    enter(engine, client)
    assert client.count("/select/") == 1 and client.count("/lock/") == 0
    assert engine.messages[-1] == ("Selected Jett", "good")


def test_does_nothing_when_off(game):
    engine, client, _, _ = game
    enter(engine, client)
    assert client.count("/select/") == 0


def test_waits_for_the_delay(game):
    engine, client, config, _ = game
    config["delay"] = 4.0
    engine.arm(True)
    enter(engine, client)
    assert client.count("/select/") == 0
    engine._seen_at -= 4
    step(engine)
    assert client.count("/lock/") == 1


def run_for_real(engine, client, config, delay):
    """Starts the real thread and returns when agent select opened and what was sent when."""
    config["delay"] = delay
    sent, request = [], client.request

    def slow(method, server, path, body=None):
        sent.append((time.monotonic(), path))
        time.sleep(0.1)     # what Riot's servers need
        return request(method, server, path, body)

    client.request = slow
    engine.arm(True)
    engine.start()
    time.sleep(0.3)
    client.loop = PREGAME
    return time.monotonic(), sent


def when(sent, text):
    return next(t for t, path in sent if text in path)


@pytest.mark.parametrize("delay, latest", [(0.0, 0.7), (1.5, 1.9)])
def test_locks_on_time(game, delay, latest):
    engine, client, config, _ = game
    opened, sent = run_for_real(engine, client, config, delay)
    time.sleep(delay + 1.2)
    engine.stop()
    assert delay <= when(sent, "/select/") - opened <= latest
    assert client.team[0]["CharacterSelectionState"] == "locked" and client.count("/lock/") == 1
    assert engine.messages[-1] == ("Locked Jett", "good")


def test_changes_right_before_the_lock(game):
    engine, client, config, data = game
    opened, sent = run_for_real(engine, client, config, 1.5)
    time.sleep(1.3)
    config["agent"] = "Sage"
    engine.retry()
    time.sleep(1.2)
    engine.stop()
    assert client.team[0]["CharacterID"] == data.agent_named("Sage")["id"]
    assert when(sent, "/select/") - opened >= 1.5


def test_stopping_right_before_the_lock(game):
    engine, client, config, _ = game
    _, sent = run_for_real(engine, client, config, 1.5)
    time.sleep(1.3)
    engine.arm(False)
    time.sleep(1)
    engine.stop()
    assert client.count("/select/") == 0


def test_keeps_going_in_the_next_match(game):
    engine, client, _, _ = game
    engine.arm(True)
    enter(engine, client)
    client.loop = MENUS
    step(engine)
    client.match_number = 2
    client.team[0].update(CharacterID="", CharacterSelectionState="")
    enter(engine, client)
    assert client.count("/lock/") == 2


def test_map_mode(game):
    engine, client, config, data = game
    config["mapMode"] = "Map"
    engine.arm(True)
    enter(engine, client)
    assert engine.messages[-1] == ("No agent set for Ascent", "bad")
    config.set_map_agent("Ascent", "Sova")
    engine.retry()  # picking an agent during agent select still works
    step(engine)
    assert client.team[0]["CharacterID"] == data.agent_named("Sova")["id"]


def test_taken_agent(game):
    engine, client, _, data = game
    client.team[1].update(CharacterID=data.agent_named("Jett")["id"].upper(), CharacterSelectionState="locked")
    engine.arm(True)
    enter(engine, client)
    assert client.count("/select/") == 0 and engine.messages[-1] == ("Jett was already taken", "bad")


def test_random_only_picks_owned_and_free(game):
    engine, client, config, data = game
    config["mapMode"] = "Random"
    client.owned = {data.agent_named("Omen")["id"]}
    client.team[1].update(CharacterID=data.agent_named("Jett")["id"], CharacterSelectionState="locked")
    names = {engine._choose(client.pregame_match() if client.loop == PREGAME else {}, {data.agent_named("Jett")["id"]})[0]["name"]
             for _ in range(200)}
    assert names == {"Omen", "Sova", "Sage"}


def test_retries_then_gives_up(game):
    engine, client, _, _ = game
    client.refuse_locks = 1
    engine.arm(True)
    enter(engine, client)
    assert engine.messages[-1] == ("Locked Jett", "good")
    client.team[0].update(CharacterSelectionState="")
    client.refuse_locks = 99
    engine.retry()
    client.calls.clear()
    enter(engine, client, ticks=10)
    assert client.count("/lock/") == LOCK_ATTEMPTS and engine.messages[-1][1] == "bad"


def test_recovers_when_the_game_closes(game):
    engine, client, _, _ = game
    problems = []
    engine.connection.connect(problems.append)
    step(engine)
    engine._set_offline("Start VALORANT first")
    client.loop = INGAME
    step(engine)
    assert problems == ["", "Start VALORANT first", ""]
    with pytest.raises(NotRunning):
        from fastpick.riot import RiotClient
        RiotClient().connect()


def test_select_already_over(game, monkeypatch):
    """Riot's real answer once everyone has locked."""
    engine, client, _, _ = game
    answer = type("R", (), {"ok": False, "status_code": 409, "json": lambda s: {"errorCode": "PREGAME_NOT_IN_CHARACTER_SELECT"}})()
    monkeypatch.setattr(client._remote, "request", lambda *a, **k: answer)
    monkeypatch.setattr(client, "_url", lambda server, path: path)
    fake = client.request
    client.request = lambda method, server, path, body=None: (
        RiotClient.request(client, method, server, path, body) if method == "POST" else fake(method, server, path, body))
    engine.arm(True)
    enter(engine, client)
    assert engine.messages[-1] == ("Too late, agent select was already over", "bad")
    with pytest.raises(RiotError, match="already over"):
        client.dodge()
    client.loop = MENUS
    with pytest.raises(RiotError, match="not in agent select"):
        client.dodge()

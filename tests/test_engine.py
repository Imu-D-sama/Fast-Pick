import pytest

from fastpick.config import Config
from fastpick.engine import LOCK_ATTEMPTS, Engine
from fastpick.riot import INGAME, MENUS, PREGAME, NotRunning

from fakes import FakeClient, game_data


@pytest.fixture
def game(tmp_path):
    client, config, data = FakeClient(), Config(tmp_path / "config.json"), game_data(tmp_path)
    config["delay"] = 0.0
    config["agent"] = "Jett"
    engine = Engine(client, config, data)
    engine.messages = []
    engine.status.connect(lambda text, level: engine.messages.append((text, level)))
    return engine, client, config, data


def enter(engine, client, ticks=3):
    client.loop = PREGAME
    for _ in range(ticks):
        engine._tick()


def test_locks_the_agent(game):
    engine, client, _, data = game
    engine.arm(True)
    engine._tick()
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
    engine._tick()
    assert client.count("/lock/") == 1


def test_keeps_going_in_the_next_match(game):
    engine, client, _, _ = game
    engine.arm(True)
    enter(engine, client)
    client.loop = MENUS
    engine._tick()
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
    engine._tick()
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
    engine._tick()
    engine._set_offline("Start VALORANT first")
    client.loop = INGAME
    engine._tick()
    assert problems == ["", "Start VALORANT first", ""]
    with pytest.raises(NotRunning):
        from fastpick.riot import RiotClient
        RiotClient().connect()

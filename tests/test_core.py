import hashlib
import json
import logging
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from fastpick import gamedata, log, updater
from fastpick.config import Config
from fastpick.gamedata import GameData
from fastpick.players import StatsLoader, current_players, match_loadouts
from fastpick.riot import INGAME, PREGAME, NotInPhase

from fakes import FakeClient, game_data, puuid


# ---- config

def test_old_config_is_kept_and_completed(tmp_path):
    file = tmp_path / "config.json"
    file.write_text(json.dumps({"agent": "Jett", "region": "na", "ran": True, "mapAgentSelect": {"Ascent": "Sova"}}))
    config = Config(file)
    assert config["agent"] == "Jett" and config["region"] == "na"
    assert config["mapAgentSelect"]["Ascent"] == "Sova" and config["mapAgentSelect"]["Bind"] == "None"
    assert config["delay"] == 4.0
    assert json.loads(file.read_text())["delay"] == 4.0, "what was missing is saved too"


@pytest.mark.parametrize("text", ["{ half", "[]", ""])
def test_broken_config_is_backed_up(tmp_path, text):
    file = tmp_path / "config.json"
    file.write_text(text)
    assert Config(file)["agent"] == "None"
    assert (tmp_path / "config.broken.json").read_text() == text


def test_wrong_types_fall_back(tmp_path):
    file = tmp_path / "config.json"
    file.write_text(json.dumps({"delay": "fast", "skinsOrder": None, "CheckForUpdates": 1}))
    config = Config(file)
    assert config["delay"] == 4.0 and "Vandal" in config["skinsOrder"] and config["CheckForUpdates"] is True


def test_new_weapon_is_added_but_removed_one_stays_out(tmp_path):
    config = Config(tmp_path / "config.json")
    config["skinsOrder"] = ["Phantom"]
    for _ in range(2):
        config.add_game_data({"Newbie": "id"}, ["New map"], ["Vandal", "Phantom", "Railgun"])
    assert config["skinsOrder"] == ["Phantom", "Railgun"]
    config["skinsOrder"] = ["Phantom"]
    config.add_game_data({}, [], ["Vandal", "Phantom", "Railgun"])
    assert config["skinsOrder"] == ["Phantom"]
    assert config["agents"]["Newbie"] == "id" and config["mapAgentSelect"]["New map"] == "None"


# ---- log

def test_log_hides_tokens_and_ids():
    record = logging.makeLogRecord({"msg": "GET /mmr/v1/players/12345678-aaaa-bbbb-cccc-1234567890ab eyJhbGci.eyJzdWIi.abc-_1"})
    text = log.SafeFormatter("%(message)s").format(record)
    assert text == "GET /mmr/v1/players/1234… [token]"


# ---- stats

def load(loader, client, loop=INGAME):
    match_id, players = current_players(client, loop)
    seen = {}
    loader.load(match_id, players, lambda p, s: seen.__setitem__(p, s))
    return players, seen


def test_stats():
    client = FakeClient()
    client.loop = INGAME
    players, stats = load(StatsLoader(client), client)
    assert len(players) == 10 and players[0].is_me and players[0].side == "Defender"
    s = stats[puuid(3)]
    assert (s.rank, s.rr, s.games, s.win_rate) == (13, 42, 20, 55)
    assert s.peak == 24, "Immortal 1 from before Ascendant existed counts as today's Immortal 1"
    assert (s.kd, s.headshots, s.done) == (1.8, 30.0, True)


def test_nothing_is_requested_twice_in_one_match():
    client = FakeClient()
    client.loop = INGAME
    loader = StatsLoader(client)
    load(loader, client)
    assert client.count("name-service") == 1, "all names in one request"
    assert client.count("match-details") == 5, "friends share their last match"
    client.calls.clear()
    load(loader, client)
    assert [path for _, path in client.calls] == [f"/core-game/v1/players/{client.puuid}"], "only asks which match it is"


def test_hidden_names_stay_hidden():
    client = FakeClient()
    client.loop = INGAME
    client.hidden = {puuid(7)}
    players, _ = load(StatsLoader(client), client)
    assert {p.puuid: p.name for p in players}[puuid(7)] == ""


def test_player_without_ranked_games(monkeypatch):
    client = FakeClient()
    client.loop = PREGAME
    monkeypatch.setattr(client, "mmr", lambda p: {"QueueSkills": {"competitive": {"SeasonalInfoBySeasonID": None}},
                                                  "LatestCompetitiveUpdate": {"MatchID": ""}})
    players, stats = load(StatsLoader(client), client, PREGAME)
    s = stats[puuid(1)]
    assert len(players) == 5 and (s.rank, s.win_rate, s.kd, s.done) == (0, None, None, True)


def test_loadouts(tmp_path):
    client = FakeClient()
    client.loop = INGAME
    result = match_loadouts(client, game_data(tmp_path), ["Vandal", "Nonsense", "Melee"])
    assert len(result) == 9 and not any(p.is_me for p, _ in result)
    assert result[0][1] == [(w, {"name": "Prime Vandal (Blue)", "icon": ""}) for w in ("Vandal", "Melee")]


# ---- game data

class FakeApi:
    version = "release-1"
    requests = []

    def get(self, url, **_):
        path = url.removeprefix(gamedata.API).split("?")[0]
        self.requests.append(path)
        chroma = {"uuid": "C1", "displayName": "Prime Vandal\nLevel 4\n(Variant 1 Blue)", "fullRender": "pic"}
        data = {
            "/version": {"riotClientVersion": self.version},
            "/agents": [{"uuid": "A1", "displayName": "Jett", "role": {"displayName": "Duelist"}, "isBaseContent": True}],
            "/maps": [{"mapUrl": "/Game/A", "displayName": "Ascent", "tacticalDescription": "A/B", "listViewIcon": "i"},
                      {"mapUrl": "/Game/R", "displayName": "The Range", "tacticalDescription": None}],
            "/competitivetiers": [{"tiers": []}, {"tiers": [{"tier": 3, "tierName": "IRON 1", "smallIcon": None}]}],
            "/weapons": [{"uuid": "W1", "displayName": "Vandal", "skins": [{"displayName": "Prime Vandal", "chromas": [chroma]}]}],
        }[path]
        return type("R", (), {"raise_for_status": lambda s: None, "json": lambda s: {"data": data}})()


def test_game_data_is_downloaded_once_per_game_version(tmp_path, monkeypatch):
    api = FakeApi()
    monkeypatch.setattr(gamedata.net, "shared", api)
    file = tmp_path / "gamedata.json"
    assert GameData(file).update("release-1")
    api.requests.clear()

    data = GameData(file)  # the next start
    assert not data.update("release-1") and not data.update() and api.requests == []
    assert data.map_name("/game/a") == "Ascent" and data.rank(3)["name"] == "Iron 1"
    assert data.skin("c1") == {"name": "Prime Vandal (Blue)", "icon": "pic"} and len(data.maps) == 1

    assert not data.update("release-2") and api.requests == ["/version"], "the site isn't updated yet"
    api.version = "release-2"
    assert data.update("release-2") and data.version == "release-2"


# ---- network

def test_certificates_are_loaded_once_and_still_checked(tmp_path, monkeypatch):
    import ssl
    import subprocess

    import requests

    from fastpick import net
    key, cert = tmp_path / "k.pem", tmp_path / "c.pem"
    try:
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", key, "-out", cert, "-days", "1",
                        "-subj", "/CN=localhost", "-addext", "subjectAltName=DNS:localhost"], check=True, capture_output=True)
    except (OSError, subprocess.CalledProcessError):
        pytest.skip("needs openssl")
    http = HTTPServer(("127.0.0.1", 0), BaseHTTPRequestHandler)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(cert, key)
    http.socket = context.wrap_socket(http.socket, server_side=True)
    threading.Thread(target=http.serve_forever, daemon=True).start()
    url = f"https://localhost:{http.server_port}"
    monkeypatch.setenv("NO_PROXY", "*")
    with pytest.raises(requests.exceptions.SSLError):
        net.session().get(url, timeout=5)

    monkeypatch.setenv("REQUESTS_CA_BUNDLE", str(cert))
    net._load_context.cache_clear()
    loads = []
    create = ssl.create_default_context
    monkeypatch.setattr(ssl, "create_default_context", lambda **k: loads.append(1) or create(**k))
    for _ in range(3):
        assert net.session().get(url, timeout=5).status_code == 501
    with pytest.raises(requests.exceptions.SSLError):
        net.session().get(url.replace("localhost", "127.0.0.1"), timeout=5)
    net._load_context.cache_clear()
    http.shutdown()
    assert len(loads) == 1


# ---- updater

def test_versions():
    p = updater.parse_version
    assert p("3.10") > p("3.9") and p("4.0") > p("3.10") and p("3.5.1") > p("3.5") and p("v3.4") == p("3.4.0")


@pytest.fixture
def server():
    class Handler(BaseHTTPRequestHandler):
        body = b"new version" * 50_000

        def do_GET(self):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(self.body)

        def log_message(self, *_):
            pass
    http = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=http.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{http.server_port}/x", Handler.body
    http.shutdown()


def test_download(server, tmp_path):
    url, body = server
    seen = []
    release = updater.Release("9.0", url, len(body), hashlib.sha256(body).hexdigest())
    new = updater.download(release, tmp_path / "Fast-Pick.exe", seen.append)
    assert new.read_bytes() == body and seen[-1] == 100


@pytest.mark.parametrize("size, digest", [(1, ""), (0, "0" * 64)])
def test_damaged_download_is_thrown_away(server, tmp_path, size, digest):
    url, body = server
    with pytest.raises(updater.UpdateError):
        updater.download(updater.Release("9.0", url, len(body) + size, digest), tmp_path / "Fast-Pick.exe")
    assert list(tmp_path.iterdir()) == []


def test_install_swaps_the_files(tmp_path, monkeypatch):
    started = []
    monkeypatch.setattr(updater.subprocess, "Popen", lambda args, **k: started.append((args, k["env"])))
    exe, new = tmp_path / "Fast-Pick.exe", tmp_path / "Fast-Pick.exe.new"
    exe.write_text("old")
    new.write_text("new")
    updater.install(new, exe)
    assert exe.read_text() == "new" and (tmp_path / "Fast-Pick.exe.old").read_text() == "old"
    assert started[0][0] == [str(exe), "--updated"] and started[0][1]["PYINSTALLER_RESET_ENVIRONMENT"] == "1"


def test_failed_install_puts_the_old_version_back(tmp_path, monkeypatch):
    def fail(*_, **__):
        raise OSError("blocked")
    monkeypatch.setattr(updater.subprocess, "Popen", fail)
    exe, new = tmp_path / "Fast-Pick.exe", tmp_path / "Fast-Pick.exe.new"
    exe.write_text("old")
    new.write_text("new")
    with pytest.raises(updater.UpdateError):
        updater.install(new, exe)
    assert exe.read_text() == "old"




def test_deathmatch_player_list_is_refreshed(monkeypatch):
    client = FakeClient()
    client.loop, client.deathmatch = INGAME, 12
    loader = StatsLoader(client)
    assert len(load(loader, client)[0]) == 12
    client.deathmatch = 14
    client.calls.clear()
    assert len(load(loader, client)[0]) == 12 and client.count("/mmr/") == 0, "pressing twice doesn't ask again"
    monkeypatch.setattr("fastpick.riot.NO_TEAMS_MAX_AGE", -1)
    assert len(load(loader, client)[0]) == 14
    assert client.count("/mmr/") == 2, "only the new players"


def test_who_has_teams():
    from fastpick.riot import without_teams

    def match(red, blue, other=0):
        return [{"TeamID": "Red"}] * red + [{"TeamID": "Blue"}] * blue + [{"TeamID": "x"}] * other
    assert without_teams(match(0, 12)) and without_teams(match(0, 0, 12))
    assert not any(without_teams(m) for m in (match(5, 5), match(1, 1), match(0, 1), match(0, 5), match(3, 0, 2)))


def test_deleted_last_match_is_not_requested_again(monkeypatch):
    client = FakeClient()
    client.loop = INGAME
    asked = []

    def gone(match_id):
        asked.append(match_id)
        raise NotInPhase("Not found")
    monkeypatch.setattr(client, "match_details", gone)
    loader = StatsLoader(client)
    _, stats = load(loader, client)
    assert all(s.done and s.rank and s.kd is None for s in stats.values())
    asked.clear()
    load(loader, client)
    assert not asked

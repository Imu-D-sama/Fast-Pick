"""A stand-in for VALORANT and Riot's servers, with the answers they gave in a real check."""
import threading

from fastpick.defaults import DEFAULT_CONFIG
from fastpick.gamedata import GameData
from fastpick.riot import INGAME, MENUS, PREGAME, GameState, NotInPhase, RiotClient, RiotError

ME = "00000000-0000-0000-0000-000000000000"
ACT = "act-now"
OLD_ACT = "act-before-ascendant"


def puuid(i):
    return f"{i:08d}-0000-0000-0000-000000000000"


class FakeClient(RiotClient):
    def __init__(self):
        super().__init__("eu")
        self.puuid = ME
        self.connected = True
        self.loop = MENUS
        self.calls = []
        self.hidden = set()
        self.owned = set()
        self.refuse_locks = 0
        self.match_number = 1
        self.deathmatch = 0     # number of players when everyone is on their own
        self.team = [{"Subject": puuid(i), "CharacterID": "", "CharacterSelectionState": "", "PlayerIdentity": {}}
                     for i in range(5)]
        self._guard = threading.Lock()

    def connect(self):
        self.connected = True

    def game_state(self):
        return GameState(self.loop, "/Game/Maps/Ascent/Ascent", "competitive")

    def request(self, method, server, path, body=None):
        with self._guard:
            self.calls.append((method, path))
        parts = path.split("?")[0].strip("/").split("/")
        match_id = f"match-{self.match_number}"
        if parts[0] == "pregame":
            if self.loop != PREGAME:
                raise NotInPhase("no")
            if parts[2] == "players":
                return {"MatchID": match_id}
            me = self.team[0]
            if parts[-2] == "select":
                me.update(CharacterID=parts[-1], CharacterSelectionState="selected")
            elif parts[-2] == "lock":
                if self.refuse_locks:
                    self.refuse_locks -= 1
                    raise RiotError("no")
                me.update(CharacterID=parts[-1], CharacterSelectionState="locked")
            elif parts[-1] == "quit":
                self.loop = MENUS
            return {"ID": match_id, "MapID": "/Game/Maps/Ascent/Ascent", "AllyTeam": {"TeamID": "Blue", "Players": self.team}}
        if parts[0] == "core-game":
            if self.loop != INGAME:
                raise NotInPhase("no")
            if parts[2] == "players":
                return {"MatchID": match_id}
            agents = [v for k, v in DEFAULT_CONFIG["agents"].items() if k != "None"]
            if parts[-1] == "loadouts":
                return {"Loadouts": [{"Loadout": {"Subject": puuid(i), "Items": {
                    w["id"].upper(): {"Sockets": {"3ad1b2b2-acdb-4524-852f-954a76ddae0a": {"Item": {"ID": "CHROMA"}}}}
                    for w in DATA["weapons"]}}} for i in range(self.deathmatch or 10)]}
            if self.deathmatch:     # Riot really puts everyone on one team. You aren't first in the list
                return {"MatchID": match_id, "Players": [
                    {"Subject": puuid(i), "CharacterID": agents[i].upper(), "TeamID": "Blue"}
                    for i in reversed(range(self.deathmatch))]}
            return {"MatchID": match_id, "Players": [
                {"Subject": puuid(i), "CharacterID": agents[i].upper(), "TeamID": "Blue" if i < 5 else "Red"} for i in range(10)]}
        if parts[0] == "session":
            return {"loopState": self.loop}
        if parts[0] == "name-service":
            return [{"Subject": p, "GameName": "" if p in self.hidden else f"Player {int(p[:8])}", "TagLine": "EUW"} for p in body]
        if parts[0] == "content-service":
            return {"Seasons": [{"ID": OLD_ACT, "Type": "act", "IsActive": False, "StartTime": "2021-01-12T00:00:00Z"},
                                {"ID": ACT, "Type": "act", "IsActive": True, "StartTime": "2026-10-14T00:00:00Z"}]}
        if parts[0] == "mmr":
            return mmr(int(parts[-1][:8]))
        if parts[0] == "match-details":
            return details()
        if parts[0] == "store":
            return {"Entitlements": [{"ItemID": a.upper()} for a in self.owned]}
        raise AssertionError(path)

    def count(self, text):
        return sum(text in path for _, path in self.calls)


def mmr(i):
    return {"QueueSkills": {"competitive": {"SeasonalInfoBySeasonID": {
        OLD_ACT: {"WinsByTier": {"21": 3}},
        ACT: {"WinsByTier": {str(10 + i): 5}, "CompetitiveTier": 10 + i, "RankedRating": 42,
              "NumberOfGames": 20, "NumberOfWinsWithPlacements": 11}}}},
        # Two friends who played together have the same last match
        "LatestCompetitiveUpdate": {"MatchID": f"last-{i // 2}"}}


def details():
    return {"players": [{"subject": puuid(i), "gameName": "Secret", "tagLine": "X",
                         "stats": {"kills": 15 + i, "deaths": 10, "assists": 3}} for i in range(20)],
            "roundResults": [{"playerStats": [{"subject": puuid(i), "damage": [
                {"legshots": 1, "bodyshots": 6, "headshots": 3}]} for i in range(20)]}]}


_ROLES = {"Jett": "Duelist", "Reyna": "Duelist", "Sova": "Initiator", "Omen": "Controller", "Sage": "Sentinel"}
DATA = {
    "agents": [{"id": v, "name": k, "role": _ROLES.get(k, "Duelist"), "icon": "", "free": k in ("Jett", "Sova", "Sage")}
               for k, v in DEFAULT_CONFIG["agents"].items() if k != "None"],
    "maps": [{"url": f"/Game/Maps/{n}/{n}", "name": n, "image": ""} for n in DEFAULT_CONFIG["mapAgentSelect"]],
    "ranks": {str(i): {"name": f"Rank {i}", "icon": ""} for i in range(28)},
    "weapons": [{"id": f"weapon-{n.lower()}", "name": n} for n in DEFAULT_CONFIG["skinsOrder"]],
    "skins": {"chroma": {"name": "Prime Vandal (Blue)", "icon": ""}},
}


def game_data(tmp_path):
    data = GameData(tmp_path / "gamedata.json")
    data._use(DATA)
    data.version = "release-1"
    return data

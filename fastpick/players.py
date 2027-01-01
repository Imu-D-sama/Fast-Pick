"""Stats and loadouts for the players in the current match."""
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, replace

from .riot import INGAME, PREGAME, NotInPhase, RiotError, without_teams

log = logging.getLogger(__name__)

WORKERS = 6            # parallel players, low enough not to hit Riot's rate limit
STATS_MAX_AGE = 15 * 60
_SKIN_SOCKET = "3ad1b2b2-acdb-4524-852f-954a76ddae0a"
# Ascendant was added below Immortal with Episode 5, which moved the ranks above it up by 3
_ASCENDANT_ADDED = "2022-06-22"


@dataclass(frozen=True)
class Player:
    puuid: str
    agent_id: str
    side: str           # Attacker / Defender, "" without teams
    name: str = ""      # "" when Riot hides it
    is_me: bool = False


@dataclass(frozen=True)
class Stats:
    """None means Riot has no data for it."""
    rank: int | None = None
    rr: int | None = None
    peak: int | None = None
    games: int | None = None
    win_rate: int | None = None
    kd: float | None = None
    headshots: float | None = None
    done: bool = False


def side_of(team_id):
    return {"Red": "Attacker", "Blue": "Defender"}.get(team_id, "")


def current_players(client, loop):
    """(match id, players) for agent select or a running match."""
    if loop == PREGAME:
        match = client.pregame_match()
        team = match.get("AllyTeam") or {}
        raw, team_id, match_id = team.get("Players") or [], team.get("TeamID"), match["ID"]
    elif loop == INGAME:
        match = client.core_match()
        raw, team_id, match_id = match.get("Players") or [], None, match["MatchID"]
    else:
        raise NotInPhase("Join a match first")
    raw = [p for p in raw if not p.get("IsCoach")]
    if not raw:
        raise RiotError("No players found")
    alone = loop == INGAME and without_teams(raw)
    try:
        names = client.names([p["Subject"] for p in raw])
    except RiotError as e:
        log.warning("Couldn't get names: %s", e)
        names = {}
    players = [Player(p["Subject"], (p.get("CharacterID") or "").lower(), "" if alone else side_of(team_id or p.get("TeamID")),
                      names.get(p["Subject"], ""), p["Subject"] == client.puuid) for p in raw]
    # You, then your team. In deathmatch nobody has a side
    mine = next((p.side for p in players if p.is_me), "")
    return match_id, sorted(players, key=lambda p: (not p.is_me, p.side != mine))


class StatsLoader:
    def __init__(self, client):
        self._client = client
        self._lock = threading.Lock()
        self._cache = {}         # puuid -> (time, match id, Stats)
        self._matches = {}       # match id -> {puuid: (kd, headshots)}
        self._match_locks = {}

    def load(self, match_id, players, on_stats, cancelled=lambda: False):
        """Calls on_stats(puuid, Stats) as results come in: first the rank, then K/D and headshots."""
        started = time.perf_counter()
        acts = _acts(self._client.seasons())

        def work(player):
            if cancelled():
                return
            with self._lock:
                saved = self._cache.get(player.puuid)
            # Ranks can't change during a match, so those are only looked up once
            if saved and (saved[1] == match_id or time.time() - saved[0] < STATS_MAX_AGE):
                on_stats(player.puuid, saved[2])
                return
            stats, complete = Stats(), True
            last_match = None
            try:
                mmr = self._client.mmr(player.puuid)
                stats, last_match = read_mmr(mmr, acts)
                if last_match:
                    on_stats(player.puuid, stats)
            except RiotError as e:
                complete = False
                log.warning("No rank for a player: %s", e)
            if last_match and not cancelled():
                try:
                    kd, headshots = self._last_match(last_match).get(player.puuid, (None, None))
                    stats = replace(stats, kd=kd, headshots=headshots)
                except NotInPhase:
                    log.info("A player's last match is no longer on Riot's servers")
                except RiotError as e:
                    complete = False
                    log.warning("No last match for a player: %s", e)
            stats = replace(stats, done=True)
            if complete:  # failed lookups are tried again next time
                with self._lock:
                    self._cache[player.puuid] = (time.time(), match_id, stats)
            on_stats(player.puuid, stats)

        with ThreadPoolExecutor(WORKERS, "stats") as pool:
            for future in as_completed([pool.submit(work, p) for p in players]):
                try:
                    future.result()
                except Exception:
                    log.exception("Stats for one player failed")
        log.info("Stats for %d players took %.1f s", len(players), time.perf_counter() - started)

    def _last_match(self, match_id):
        """Friends who queued together share their last match, so it's downloaded once."""
        with self._lock:
            lock = self._match_locks.setdefault(match_id, threading.Lock())
        with lock:
            if match_id not in self._matches:
                self._matches[match_id] = read_match(self._client.match_details(match_id))
            return self._matches[match_id]


def _acts(seasons):
    """(active act id, ids of acts from before Ascendant existed)"""
    active = next((s["ID"] for s in seasons if s.get("Type") == "act" and s.get("IsActive")), None)
    before = {s["ID"] for s in seasons if s.get("StartTime") and s["StartTime"][:10] < _ASCENDANT_ADDED}
    return active, before


def read_mmr(mmr, acts):
    """(Stats, id of the last competitive match)"""
    active, before_ascendant = acts
    seasons = ((mmr.get("QueueSkills") or {}).get("competitive") or {}).get("SeasonalInfoBySeasonID") or {}
    peak = 0
    for season_id, season in seasons.items():
        for tier in season.get("WinsByTier") or {}:
            tier = int(tier)
            if season_id in before_ascendant and tier > 20:
                tier += 3
            peak = max(peak, tier)
    now = seasons.get(active) or {}
    games = now.get("NumberOfGames") or 0
    wins = now.get("NumberOfWinsWithPlacements") or 0
    rank = now.get("CompetitiveTier") or 0
    last = (mmr.get("LatestCompetitiveUpdate") or {}).get("MatchID") or None
    return Stats(rank=rank, rr=now.get("RankedRating") or 0, peak=max(peak, rank), games=games,
                 win_rate=round(wins / games * 100) if games else None), last


def read_match(details):
    """{puuid: (K/D, headshot %)}. The names in here are left alone, as some of them are hidden."""
    hits, heads = {}, {}
    for game_round in details.get("roundResults") or []:
        for p in game_round.get("playerStats") or []:
            for d in p.get("damage") or []:
                hits[p["subject"]] = hits.get(p["subject"], 0) + d["legshots"] + d["bodyshots"] + d["headshots"]
                heads[p["subject"]] = heads.get(p["subject"], 0) + d["headshots"]
    result = {}
    for p in details.get("players") or []:
        stats, who = p.get("stats"), p["subject"]
        if stats:
            kd = round(stats["kills"] / max(stats["deaths"], 1), 2)
            result[who] = (kd, round(heads[who] / hits[who] * 100, 1) if hits.get(who) else None)
    return result


def match_loadouts(client, data, weapon_order):
    """[(Player, [(weapon name, skin)])] for everyone but you."""
    match_id, players = current_players(client, INGAME)
    items = {}
    for entry in client.core_loadouts(match_id).get("Loadouts") or []:
        loadout = entry.get("Loadout") or entry
        items[loadout.get("Subject")] = {k.lower(): v for k, v in (loadout.get("Items") or {}).items()}
    weapons = {w["name"]: w["id"] for w in data.weapons}
    result = []
    for player in players:
        if player.is_me or player.puuid not in items:
            continue
        guns = []
        for name in weapon_order:
            gun = items[player.puuid].get(weapons.get(name))
            if gun:
                chroma = ((gun.get("Sockets") or {}).get(_SKIN_SOCKET) or {}).get("Item") or {}
                guns.append((name, data.skin(chroma.get("ID"))))
        result.append((player, guns))
    if not result:
        raise RiotError("No other players found")
    return result

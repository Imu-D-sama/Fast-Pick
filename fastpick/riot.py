"""Talks to the running VALORANT client and Riot's servers with the login it already has."""
import base64
import json
import logging
import os
import re
import threading
import time
import warnings
from dataclasses import dataclass
from pathlib import Path

import requests
import urllib3

from . import net

log = logging.getLogger(__name__)

MENUS, PREGAME, INGAME = "MENUS", "PREGAME", "INGAME"

_LOCAL = os.getenv("LOCALAPPDATA") or ""
LOCKFILE = Path(_LOCAL, "Riot Games", "Riot Client", "Config", "lockfile")
GAME_LOG = Path(_LOCAL, "VALORANT", "Saved", "Logs", "ShooterGame.log")
_VERSION = re.compile(r"release-[\d.]+-shipping-\d+-\d+")
_AGENT_ITEMS = "01bb38e1-da47-4e6a-9b3d-945fe4655707"
_PLATFORM = base64.b64encode(json.dumps({
    "platformType": "PC", "platformOS": "Windows",
    "platformOSVersion": "10.0.19042.1.256.64bit", "platformChipset": "Unknown",
}).encode()).decode()
# Regions that live on another region's servers
_SHARDS = {"latam": "na", "br": "na"}
NO_TEAMS_MAX_AGE = 20    # seconds. In deathmatch players may come and go, so its player list isn't kept as long
TIMEOUT = (4, 12)
# Only for the local client, which signs its own certificate
warnings.filterwarnings("ignore", message=".*'127.0.0.1'.*", category=urllib3.exceptions.InsecureRequestWarning)


class RiotError(Exception):
    """A request failed. The message can be shown to the user."""


class NotRunning(RiotError):
    """VALORANT (or the Riot Client) isn't ready."""


class SelectOver(RiotError):
    """Everyone has locked. Riot no longer accepts a pick or a dodge, though the game still shows agent select."""


class NotInPhase(RiotError):
    """The player isn't in agent select / in a match."""


@dataclass(frozen=True)
class GameState:
    loop: str = ""      # MENUS, PREGAME, INGAME
    map_url: str = ""
    queue: str = ""


class RiotClient:
    def __init__(self, fallback_region="eu"):
        self.fallback_region = fallback_region
        self.connected = False
        self.puuid = ""
        self.version = ""
        self.region = ""
        self.region_detected = False
        self._shard = ""
        self._port = ""
        self._headers = {}
        self._token_age = 0          # goes up on each login, so threads refresh only once
        self._login_lock = threading.Lock()
        self._owned = None
        self._season = None
        self._match_id = None
        self._match = {}             # path -> (time, answer), for answers that stay the same for a whole match
        self._no_teams = False
        self._names = {}

        self._local = requests.Session()
        self._local.verify = False   # the client uses its own certificate on 127.0.0.1
        self._local.trust_env = False  # never send local calls through a system proxy
        self._remote = net.session(16)

    # ---- login ----------------------------------------------------------------

    def connect(self):
        """Raises NotRunning until VALORANT is open and logged in."""
        self.connected = False
        try:
            _, _, self._port, password, _ = LOCKFILE.read_text().split(":")
        except (OSError, ValueError):
            raise NotRunning("Start VALORANT first") from None
        token = base64.b64encode(f"riot:{password}".encode()).decode()
        self._local.headers["Authorization"] = f"Basic {token}"

        launch_args = self._launch_args()
        if launch_args is None:
            raise NotRunning("Riot Client is open. Start VALORANT")
        self._find_region(launch_args)
        self.version = ""  # the game may have been updated since
        self._login()
        self._owned = self._season = None
        self.connected = True
        log.info("Connected to VALORANT (region %s, %s)", self.region,
                 "detected" if self.region_detected else "from settings")

    def warm_up(self):
        """Opens the connections early, so the first lock or stats click doesn't wait for them."""
        for call in (lambda: self.request("GET", "glz", f"/session/v1/sessions/{self.puuid}"), self.seasons, self.owned_agents):
            try:
                call()
            except RiotError as e:
                log.debug("Warm-up: %s", e)

    def _launch_args(self):
        sessions = self.local("/product-session/v1/external-sessions")
        for session in sessions.values():
            if session.get("productId") == "valorant":
                return (session.get("launchConfiguration") or {}).get("arguments") or []
        return None

    def _find_region(self, launch_args):
        text = " ".join(launch_args)
        region = re.search(r"-ares-deployment=([a-z]+)", text)
        shard = re.search(r"https://shared\.([a-z]+)\.a\.pvp\.net", text)
        self.region_detected = bool(region)
        self.region = region.group(1) if region else self.fallback_region
        self._shard = shard.group(1) if shard else _SHARDS.get(self.region, self.region)
        if self.region == "pbe":
            self.region = "na"

    def _login(self):
        tokens = self.local("/entitlements/v1/token")
        try:
            self.puuid = tokens["subject"]
            self.version = self.version or self._client_version()
            headers = {
                "Authorization": f"Bearer {tokens['accessToken']}",
                "X-Riot-Entitlements-JWT": tokens["token"],
                "X-Riot-ClientPlatform": _PLATFORM,
                "X-Riot-ClientVersion": self.version,
            }
        except KeyError:
            raise NotRunning("Waiting for VALORANT to log in") from None
        self._headers = headers
        self._token_age += 1

    def _client_version(self):
        """Read from the PC where possible. valorant-api.com is the slow last resort."""
        presence = self._presence() or {}
        version = (presence.get("partyPresenceData") or {}).get("partyClientVersion") or presence.get("partyClientVersion")
        if version and _VERSION.fullmatch(version):
            return version
        try:
            with open(GAME_LOG, encoding="utf-8", errors="ignore") as f:
                found = _VERSION.search(f.read(400_000))
            if found:
                return found.group()
        except OSError:
            pass
        try:
            log.info("Asking valorant-api.com for the game version")
            return net.shared.get("https://valorant-api.com/v1/version", timeout=TIMEOUT).json()["data"]["riotClientVersion"]
        except (requests.RequestException, ValueError, KeyError, TypeError) as e:
            raise RiotError("Couldn't find the game version") from e

    # ---- requests -------------------------------------------------------------

    def local(self, path):
        try:
            r = self._local.get(f"https://127.0.0.1:{self._port}{path}", timeout=(2, 5))
            data = r.json()
        except (requests.RequestException, ValueError) as e:
            self.connected = False
            log.debug("Local %s failed: %s", path, type(e).__name__)
            raise NotRunning("Start VALORANT first") from None
        if not r.ok:
            log.debug("Local %s answered %s", path, r.status_code)
            raise NotRunning("Waiting for VALORANT to log in")
        return data

    def _url(self, server, path):
        if server == "glz":
            return f"https://glz-{self.region}-1.{self._shard}.a.pvp.net{path}"
        return f"https://{server}.{self._shard}.a.pvp.net{path}"

    def request(self, method, server, path, body=None):
        refreshed = False
        for attempt in range(4):
            age = self._token_age
            started = time.perf_counter()
            try:
                r = self._remote.request(method, self._url(server, path), headers=self._headers, json=body, timeout=TIMEOUT)
            except requests.RequestException as e:
                log.warning("%s %s failed: %s", method, path, type(e).__name__)
                # A repeated GET is harmless. A lock or dodge may have gone through
                if method == "GET" and attempt < 2:
                    time.sleep(0.4 * (attempt + 1))
                    continue
                raise RiotError("No answer from Riot's servers") from e
            log.debug("%s %s %s %.0f ms", method, path, r.status_code, (time.perf_counter() - started) * 1000)
            if r.ok:
                try:
                    return r.json()
                except ValueError:
                    return {}
            try:
                code = r.json().get("errorCode", "")
            except (ValueError, AttributeError):
                code = ""
            if (r.status_code == 401 or code == "BAD_CLAIMS") and not refreshed:
                refreshed = True
                with self._login_lock:
                    if age == self._token_age:
                        log.info("Login expired, refreshing it")
                        self._login()
                continue
            if r.status_code == 429 and attempt < 3:
                wait = _retry_after(r)
                log.warning("Riot asked to slow down, waiting %.0f s", wait)
                time.sleep(wait)
                continue
            if r.status_code >= 500 and method == "GET" and attempt < 2:
                time.sleep(0.4 * (attempt + 1))
                continue
            if r.status_code == 404:
                raise NotInPhase("Not found")
            log.warning("%s %s answered %s %s", method, path, r.status_code, code)
            if code == "PREGAME_NOT_IN_CHARACTER_SELECT":
                raise SelectOver("Agent select is already over")
            raise RiotError(f"Riot answered with error {r.status_code}")
        raise RiotError("Riot is limiting requests, try again in a minute")

    # ---- game state -----------------------------------------------------------

    def _presence(self):
        for p in self.local("/chat/v4/presences").get("presences") or []:
            if p.get("puuid") == self.puuid and p.get("product") == "valorant":
                try:
                    return json.loads(base64.b64decode(p["private"]))
                except (ValueError, KeyError, TypeError):
                    return None
        return None

    def game_state(self):
        presence = self._presence()
        if presence:
            match = presence.get("matchPresenceData") or presence  # older layout kept it at the top
            if match.get("sessionLoopState"):
                return GameState(match["sessionLoopState"], match.get("matchMap") or "", match.get("queueId") or "")
        # The chat service can be down while the game runs fine
        if self._launch_args() is None:
            self.connected = False
            raise NotRunning("Riot Client is open. Start VALORANT")
        try:
            session = self.request("GET", "glz", f"/session/v1/sessions/{self.puuid}")
        except NotInPhase:
            raise NotRunning("Waiting for VALORANT to load") from None
        return GameState(session.get("loopState") or "")

    # ---- agent select ---------------------------------------------------------

    def pregame_match(self):
        player = self.request("GET", "glz", f"/pregame/v1/players/{self.puuid}")
        return self.request("GET", "glz", f"/pregame/v1/matches/{player['MatchID']}")

    def select_agent(self, match_id, agent_id):
        return self.request("POST", "glz", f"/pregame/v1/matches/{match_id}/select/{agent_id}")

    def lock_agent(self, match_id, agent_id):
        return self.request("POST", "glz", f"/pregame/v1/matches/{match_id}/lock/{agent_id}")

    def dodge(self):
        try:
            player = self.request("GET", "glz", f"/pregame/v1/players/{self.puuid}")
            self.request("POST", "glz", f"/pregame/v1/matches/{player['MatchID']}/quit")
        except NotInPhase:
            raise SelectOver("You're not in agent select") from None

    def owned_agents(self):
        """Ids of the agents this account unlocked. Free starter agents aren't listed."""
        if self._owned is None:
            data = self.request("GET", "pd", f"/store/v1/entitlements/{self.puuid}/{_AGENT_ITEMS}")
            self._owned = {item["ItemID"].lower() for item in data.get("Entitlements") or []}
        return self._owned

    # ---- match ----------------------------------------------------------------

    def _core_match_id(self):
        return self.request("GET", "glz", f"/core-game/v1/players/{self.puuid}")["MatchID"]

    def _once_per_match(self, match_id, path):
        if match_id != self._match_id:
            self._match_id, self._match, self._no_teams = match_id, {}, False
        saved = self._match.get(path)
        if not saved or (self._no_teams and time.monotonic() - saved[0] > NO_TEAMS_MAX_AGE):
            saved = self._match[path] = (time.monotonic(), self.request("GET", "glz", path))
        return saved[1]

    def core_match(self):
        match_id = self._core_match_id()
        match = self._once_per_match(match_id, f"/core-game/v1/matches/{match_id}")
        self._no_teams = without_teams(match.get("Players") or [])
        return match

    def core_loadouts(self, match_id):
        return self._once_per_match(match_id, f"/core-game/v1/matches/{match_id}/loadouts")

    # ---- players --------------------------------------------------------------

    def names(self, puuids):
        """{puuid: "Name#TAG"}, with "" for names Riot hides."""
        unknown = [p for p in puuids if p not in self._names]
        if unknown:
            for p in self.request("PUT", "pd", "/name-service/v2/players", unknown):
                if p.get("GameName"):
                    self._names[p["Subject"]] = f"{p['GameName']}#{p.get('TagLine', '')}"
        return {p: self._names.get(p, "") for p in puuids}

    def mmr(self, puuid):
        return self.request("GET", "pd", f"/mmr/v1/players/{puuid}")

    def match_details(self, match_id):
        return self.request("GET", "pd", f"/match-details/v1/matches/{match_id}")

    def seasons(self):
        if self._season is None:
            self._season = self.request("GET", "shared", "/content-service/v3/content").get("Seasons") or []
        return self._season


def without_teams(players):
    """In deathmatch Riot puts everyone on the blue team, which is more than a real team can have."""
    teams = {p.get("TeamID") for p in players} & {"Red", "Blue"}
    return not teams or (len(teams) == 1 and len(players) > 5)


def _retry_after(response):
    try:
        return min(max(float(response.headers.get("Retry-After", 2)), 1), 15)
    except ValueError:
        return 2

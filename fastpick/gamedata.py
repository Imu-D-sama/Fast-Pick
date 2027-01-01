"""Agents, maps, ranks and skins from valorant-api.com.

Everything is read from disk first and only downloaded again after VALORANT itself was updated.
"""
import json
import logging
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import requests

from .defaults import DEFAULT_CONFIG
from .paths import CACHE_DIR, write_atomic

log = logging.getLogger(__name__)

API = "https://valorant-api.com/v1"
CACHE_FILE = CACHE_DIR / "gamedata.json"
FORMAT = 1                 # raise when the layout below changes


class GameData:
    def __init__(self, cache_file=CACHE_FILE):
        self._file = cache_file
        self._lock = threading.Lock()
        self.version = ""          # game version the data belongs to
        self._use({
            "agents": [{"id": uuid, "name": name, "role": "", "icon": "", "free": False}
                       for name, uuid in DEFAULT_CONFIG["agents"].items() if name != "None"],
            "maps": [{"url": "", "name": name, "image": ""} for name in DEFAULT_CONFIG["mapAgentSelect"]],
            "ranks": {}, "weapons": [], "skins": {},
        })
        try:
            cached = json.loads(self._file.read_text(encoding="utf-8"))
            if cached["format"] == FORMAT:
                self._use(cached["data"])
                self.version = cached["version"]
        except FileNotFoundError:
            pass
        except (OSError, ValueError, KeyError, TypeError) as e:
            log.warning("Ignoring the saved game data: %s", e)

    def _use(self, data):
        self.agents = sorted(data["agents"], key=lambda a: a["name"])
        self.maps = sorted(data["maps"], key=lambda m: m["name"])
        self.weapons = data["weapons"]
        self._skins = data["skins"]
        self._ranks = data["ranks"]
        self._agent_by_id = {a["id"]: a for a in self.agents}
        self._map_by_url = {m["url"].lower(): m["name"] for m in self.maps if m["url"]}

    @property
    def complete(self):
        return bool(self.weapons and self._ranks)

    def update(self, game_version=""):
        """Makes sure the data fits the game. True when something was downloaded.

        Raises requests errors, and keeps the old data then.
        """
        with self._lock:
            if self.complete and game_version in ("", self.version):
                return False
            r = requests.get(API + "/version", timeout=(5, 15))
            r.raise_for_status()
            available = r.json()["data"]["riotClientVersion"]
            if self.complete and available == self.version:
                # The site needs a while after a patch. The next start looks again
                log.info("No new game data for %s yet", game_version)
                return False
            started = time.perf_counter()
            with requests.Session() as session, ThreadPoolExecutor(4, "gamedata") as pool:
                def get(path):
                    r = session.get(API + path, timeout=(5, 30))
                    r.raise_for_status()
                    return r.json()["data"]
                agents, maps, tiers, weapons = pool.map(
                    get, ("/agents?isPlayableCharacter=true", "/maps", "/competitivetiers", "/weapons"))
            data = {
                "agents": [_agent(a) for a in agents],
                # Maps without sites (range, deathmatch arenas) have no agent select
                "maps": [{"url": m["mapUrl"], "name": m["displayName"], "image": m.get("listViewIcon") or ""}
                         for m in maps if m.get("tacticalDescription")],
                "ranks": {str(t["tier"]): {"name": t["tierName"].title(), "icon": t.get("smallIcon") or ""}
                          for t in tiers[-1]["tiers"]},
                "weapons": [{"id": w["uuid"].lower(), "name": w["displayName"]} for w in weapons],
                "skins": {c["uuid"].lower(): _skin(c, skin, w) for w in weapons for skin in w["skins"] for c in skin["chromas"]},
            }
            self._use(data)
            self.version = available
            log.info("Game data updated in %.1f s: %d agents, %d maps, %d skins",
                     time.perf_counter() - started, len(agents), len(data["maps"]), len(data["skins"]))
            try:
                write_atomic(self._file, json.dumps({"format": FORMAT, "version": self.version, "data": data}))
            except OSError:
                log.exception("Could not save the game data")
            return True

    def agent(self, agent_id):
        return self._agent_by_id.get((agent_id or "").lower())

    def agent_named(self, name):
        return next((a for a in self.agents if a["name"] == name), None)

    def map_name(self, map_url):
        return self._map_by_url.get((map_url or "").lower(), "")

    def rank(self, tier):
        return self._ranks.get(str(tier)) or {"name": "Unranked", "icon": ""}

    def skin(self, chroma_id):
        return self._skins.get((chroma_id or "").lower()) or {"name": "Unknown skin", "icon": ""}


def _agent(a):
    return {"id": a["uuid"].lower(), "name": a["displayName"], "role": (a.get("role") or {}).get("displayName", ""),
            "icon": a.get("displayIcon") or "", "free": bool(a.get("isBaseContent"))}


def _skin(chroma, skin, weapon):
    """"Prime Vandal\\nLevel 4\\n(Variant 1 Blue)" becomes "Prime Vandal (Blue)"."""
    name = (chroma["displayName"] or skin["displayName"]).split("\n")[0].strip()
    variant = re.search(r"\(Variant \d+ ([^)]+)\)", chroma["displayName"] or "")
    icon = chroma.get("fullRender") or chroma.get("displayIcon") or skin.get("displayIcon") or weapon.get("displayIcon")
    return {"name": f"{name} ({variant.group(1)})" if variant else name, "icon": icon or ""}

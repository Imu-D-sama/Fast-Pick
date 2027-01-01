import copy
import json
import logging
import threading

from .defaults import DEFAULT_CONFIG
from .paths import CONFIG_FILE, write_atomic

log = logging.getLogger(__name__)


class Config:
    """config.json, in the same format older versions used."""

    def __init__(self, path=CONFIG_FILE):
        self.path = path
        self._lock = threading.RLock()
        self._data = self._load()
        self.save()

    def _load(self):
        data = {}
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                raise ValueError("config.json is not an object")
        except FileNotFoundError:
            log.info("No config.json yet, starting with the defaults")
        except (OSError, ValueError) as e:
            backup = self.path.with_name("config.broken.json")
            log.error("config.json can't be read (%s). Keeping it as %s and starting fresh", e, backup.name)
            try:
                self.path.replace(backup)
            except OSError:
                log.exception("Could not keep the broken config")
            data = {}
        for key, default in DEFAULT_CONFIG.items():
            # A wrong type (hand-edited file) would otherwise crash much later
            if key not in data or not _same_kind(data[key], default):
                data[key] = copy.deepcopy(default)
            elif key in ("agents", "mapAgentSelect"):
                data[key] = {**default, **data[key]}
        return data

    def __getitem__(self, key):
        with self._lock:
            return copy.deepcopy(self._data[key])

    def __setitem__(self, key, value):
        with self._lock:
            if self._data.get(key) == value:
                return
            self._data[key] = copy.deepcopy(value)
            self.save()

    def set_map_agent(self, map_name, agent):
        with self._lock:
            self._data["mapAgentSelect"][map_name] = agent
            self.save()

    def add_game_data(self, agents, maps, weapons):
        """Adds agents, maps and weapons released after this version of the app."""
        with self._lock:
            new_agents = {name: uuid for name, uuid in agents.items() if name not in self._data["agents"]}
            new_maps = [name for name in maps if name not in self._data["mapAgentSelect"]]
            # Weapons the user took out of the order on purpose must stay out
            known = self._data.get("knownWeapons", DEFAULT_CONFIG["skinsOrder"])
            new_weapons = [w for w in weapons if w not in known and w not in self._data["skinsOrder"]]
            self._data["agents"].update(new_agents)
            self._data["mapAgentSelect"].update({name: "None" for name in new_maps})
            self._data["skinsOrder"] += new_weapons
            self._data["knownWeapons"] = known + new_weapons
            if new_agents or new_maps or new_weapons:
                log.info("New game content: agents %s, maps %s, weapons %s", list(new_agents), new_maps, new_weapons)
            self.save()

    def save(self):
        with self._lock:
            try:
                write_atomic(self.path, json.dumps(self._data, indent=4, ensure_ascii=False))
            except OSError:
                log.exception("Could not save config.json")


def _same_kind(value, default):
    if isinstance(default, bool) or isinstance(value, bool):
        return isinstance(default, bool) and isinstance(value, bool)
    if isinstance(default, (int, float)):
        return isinstance(value, (int, float))
    return isinstance(value, type(default))

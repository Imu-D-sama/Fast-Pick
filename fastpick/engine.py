"""Background thread that follows the game and locks the agent."""
import logging
import math
import random
import threading
import time

from PyQt6.QtCore import QObject, pyqtSignal

from .players import side_of
from .riot import INGAME, PREGAME, NotInPhase, NotRunning, RiotError, SelectOver

log = logging.getLogger(__name__)

IDLE, ACTIVE, OFFLINE = 1.5, 0.2, 2.0    # seconds between checks
PREPARE = 0.6                           # get everything ready this long before the lock is due
LOCK_ATTEMPTS = 4


class Engine(QObject):
    state_changed = pyqtSignal(object)        # GameState, or None while VALORANT isn't ready
    side_changed = pyqtSignal(str)            # Attacker, Defender or ""
    status = pyqtSignal(str, str)             # text, level: info / good / bad
    connection = pyqtSignal(str)              # "" when connected, else what to do

    def __init__(self, client, config, data):
        super().__init__()
        self._client, self._config, self._data = client, config, data
        self._wake = threading.Event()
        self._stop = False
        self.armed = False
        self._state = None
        self._problem = None
        self._match = None          # agent select we're in
        self._seen_at = 0.0
        self._checked_at = 0.0     # when _match was downloaded
        self._finished = None       # match id that needs nothing more
        self._attempts = 0
        self._thread = threading.Thread(target=self._run, name="engine", daemon=True)

    def start(self):
        self._thread.start()

    def stop(self):
        self._stop = True
        self._wake.set()

    def arm(self, armed):
        log.info("Instalock %s", "started" if armed else "stopped")
        self.armed = armed
        self.retry()
        self.status.emit("Waiting for a match..." if armed else "Instalock is off", "info")

    def retry(self):
        """Look at the current agent select again, for example after picking another agent."""
        self._finished, self._attempts = None, 0
        self._wake.set()

    # ---- thread ---------------------------------------------------------------

    def _run(self):
        while not self._stop:
            try:
                wait = self._tick()
            except NotRunning as e:
                self._set_offline(str(e))
                wait = OFFLINE
            except RiotError as e:
                log.warning("Engine: %s", e)
                wait = IDLE
            except Exception:
                log.exception("Engine error, carrying on")
                wait = OFFLINE
            self._wake.wait(wait)
            self._wake.clear()

    def _tick(self):
        if not self._client.connected:
            self._client.connect()
        state = self._client.game_state()
        if self._problem != "":
            self._problem = ""
            self.connection.emit("")
        if state != self._state:
            log.info("Game state: %s %s", state.loop or "loading", self._data.map_name(state.map_url))
            entered = state.loop == PREGAME and (self._state is None or self._state.loop != PREGAME)
            self._state = state
            self.state_changed.emit(state)
            if entered:
                self._seen_at = time.monotonic()
        if state.loop != PREGAME:
            if self._match:
                self._match = None
                self.side_changed.emit("")
                if self.armed:
                    self.status.emit("Waiting for a match...", "info")
            # Agent select never follows a match directly, so there is no hurry while playing
            return ACTIVE if self.armed and state.loop != INGAME else IDLE
        return self._pregame_tick()

    def _pregame_tick(self):
        if not self._match:
            try:
                self._match = self._client.pregame_match()
            except NotInPhase:
                return ACTIVE       # the presence can be a moment ahead of the server
            self._checked_at = time.monotonic()
            self._finished, self._attempts = None, 0
            self.side_changed.emit(side_of((self._match.get("AllyTeam") or {}).get("TeamID")))
        if not self.armed or self._finished == self._match["ID"]:
            return IDLE
        left = self._time_left()
        if left > PREPARE:
            self.status.emit(f"Match found, picking in {math.ceil(left)} s", "info")
            return min(left - PREPARE, ACTIVE)
        self._pick()
        return ACTIVE

    def _time_left(self):
        return self._seen_at + self._config["delay"] - time.monotonic()

    def _set_offline(self, problem):
        if problem != self._problem:
            log.info("Not connected: %s", problem)
            self._problem = problem
            self._state = self._match = None
            self.connection.emit(problem)
            self.state_changed.emit(None)
            self.side_changed.emit("")

    # ---- picking --------------------------------------------------------------

    def _finish(self, text, level):
        self._finished = self._match["ID"]
        log.info("Instalock: %s", text)
        self.status.emit(text, level)

    def _pick(self):
        match = self._match
        if time.monotonic() - self._checked_at > PREPARE:
            try:
                match = self._client.pregame_match()
            except NotInPhase:
                return
            if match["ID"] != self._match["ID"]:
                # Dodged straight into another agent select
                self._match, self._seen_at, self._attempts = match, time.monotonic(), 0
                self._checked_at = self._seen_at
                self.side_changed.emit(side_of((match.get("AllyTeam") or {}).get("TeamID")))
                return
        team = (match.get("AllyTeam") or {}).get("Players") or []
        me = next((p for p in team if p["Subject"] == self._client.puuid), {})
        if me.get("CharacterSelectionState") == "locked":
            return self._finish("You already locked an agent", "info")
        taken = {p["CharacterID"].lower() for p in team
                 if p["Subject"] != self._client.puuid and p.get("CharacterSelectionState") == "locked" and p.get("CharacterID")}
        agent, problem = self._choose(match, taken)
        if not agent:
            return self._finish(problem, "bad")
        if self._wake.wait(max(0, self._time_left())):
            return      # stopped, or another agent was chosen

        self._checked_at = 0.0      # look again if this attempt fails
        lock = self._config["instalockMode"] == "Lock"
        self._attempts += 1
        try:
            self._client.select_agent(match["ID"], agent["id"])
            if lock:
                self._client.lock_agent(match["ID"], agent["id"])
            picked = self._picked(agent["id"], lock)
        except NotInPhase:
            return
        except SelectOver:
            return self._finish("Too late, agent select was already over", "bad")
        except NotRunning:
            raise
        except RiotError as e:
            log.warning("Picking %s failed: %s", agent["name"], e)
            picked = False
        if picked:
            self._finish(f"{'Locked' if lock else 'Selected'} {agent['name']}", "good")
        elif self._attempts >= LOCK_ATTEMPTS:
            self._finish(f"Couldn't pick {agent['name']}. Do you own this agent?", "bad")

    def _picked(self, agent_id, lock):
        """Asks the server instead of trusting that the request worked."""
        match = self._client.pregame_match()
        for p in (match.get("AllyTeam") or {}).get("Players") or []:
            if p["Subject"] == self._client.puuid:
                return (p.get("CharacterID") or "").lower() == agent_id and (
                    not lock or p.get("CharacterSelectionState") == "locked")
        return False

    def _choose(self, match, taken):
        """(agent, "") or (None, reason)"""
        mode = self._config["mapMode"]
        if mode == "Random":
            try:
                owned = self._client.owned_agents()
            except (NotRunning, NotInPhase):
                raise
            except RiotError:
                owned = None
            # "free" is only known once the game data is downloaded
            known = owned is not None and any(a["free"] for a in self._data.agents)
            options = [a for a in self._data.agents
                       if a["id"] not in taken and (not known or a["free"] or a["id"] in owned)]
            return (random.choice(options), "") if options else (None, "No agent left to pick")
        if mode == "Map":
            map_name = self._data.map_name(match.get("MapID"))
            if not map_name:
                return None, "Unknown map, pick an agent yourself"
            name = self._config["mapAgentSelect"].get(map_name, "None")
            if name == "None":
                return None, f"No agent set for {map_name}"
        else:
            name = self._config["agent"]
            if name == "None":
                return None, "No agent selected"
        agent = self._data.agent_named(name)
        if not agent:
            return None, f"Unknown agent {name}"
        if agent["id"] in taken:
            return None, f"{name} was already taken"
        return agent, ""

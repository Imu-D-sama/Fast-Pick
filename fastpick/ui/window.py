import logging
import sys
from concurrent.futures import ThreadPoolExecutor

import requests
from PyQt6.QtCore import QSize, Qt, QtMsgType, QTimer, QUrl, pyqtSignal, qInstallMessageHandler
from PyQt6.QtGui import QDesktopServices, QIcon
from PyQt6.QtWidgets import (
    QApplication, QButtonGroup, QHBoxLayout, QMainWindow, QPushButton, QStackedWidget, QVBoxLayout, QWidget,
)

from .. import log as logs
from .. import updater
from ..app import TITLE
from ..engine import Engine
from ..gamedata import GameData
from ..paths import resource
from ..players import StatsLoader, current_players, match_loadouts
from ..riot import INGAME, MENUS, PREGAME, NotInPhase, RiotClient, RiotError
from . import theme
from .images import Images
from .pages import InstalockPage, LoadoutsPage, LogPage, PlayersPage, SettingsPage
from .widgets import button, label, row

log = logging.getLogger(__name__)
STATES = {MENUS: "In the lobby", PREGAME: "Agent select", INGAME: "In a match"}


class Context:
    """What the pages share."""

    def __init__(self, config):
        self.config = config
        self.data = GameData()
        self.images = Images()
        self.client = RiotClient(config["region"])


class Window(QMainWindow):
    _done = pyqtSignal(object, object)     # (callback, result), runs the callback on this thread

    def __init__(self, version, config):
        super().__init__()
        self.version = version
        self.ctx = ctx = Context(config)
        self._jobs = ThreadPoolExecutor(4, "job")
        self._done.connect(lambda callback, result: callback(result))
        self._stats = StatsLoader(ctx.client)
        self._load_number = 0
        self._problem = "Looking for VALORANT..."
        self._state, self._side = None, ""
        self._closing = False
        self._updating = False

        self.setWindowTitle(TITLE)
        self.setWindowIcon(QIcon(resource("Fast-Pick.ico")))
        self.resize(1080, 700)
        self.setMinimumSize(980, 600)

        self.instalock, self.players = InstalockPage(ctx), PlayersPage(ctx)
        self.loadouts, self.settings, self.log_page = LoadoutsPage(ctx), SettingsPage(ctx), LogPage(ctx)
        self.pages = [self.instalock, self.players, self.loadouts, self.settings, self.log_page]
        self._build()

        self.engine = Engine(ctx.client, config, ctx.data)
        self.engine.connection.connect(self._on_connection)
        self.engine.state_changed.connect(self._on_state)
        self.engine.side_changed.connect(self._on_side)
        self.engine.status.connect(self.instalock.set_status)
        self.instalock.armed.connect(self.engine.arm)
        self.instalock.selection_changed.connect(self.engine.retry)
        self.instalock.dodge.connect(self._dodge)
        self.players.load.connect(self._load_players)
        self.loadouts.load.connect(self._load_loadouts)
        self.settings.theme_changed.connect(self._apply_theme)
        self.settings.region_changed.connect(self._set_region)
        QApplication.instance().styleHints().colorSchemeChanged.connect(lambda _: self._apply_theme())
        self._show_game()

        self.engine.start()
        if not ctx.data.complete:
            self._update_game_data()
        if config["CheckForUpdates"]:
            self._check_updates()

    def _build(self):
        brand = label()
        # Through QIcon, which picks the right size from the file. QPixmap takes any of them and stretches it
        brand.setPixmap(QIcon(resource("Fast-Pick.ico")).pixmap(QSize(32, 32), self.devicePixelRatioF()))
        side = QWidget()
        side.setObjectName("sidebar")
        side.setFixedWidth(190)
        menu = QVBoxLayout(side)
        menu.setContentsMargins(12, 16, 12, 12)
        menu.setSpacing(4)
        menu.addLayout(row(brand, label(TITLE, "brand"), None))
        menu.addSpacing(14)
        self._stack = QStackedWidget()
        group = QButtonGroup(self)
        for i, page in enumerate(self.pages):
            self._stack.addWidget(page)
            b = QPushButton(page.title, objectName="nav", checkable=True)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setFocusPolicy(Qt.FocusPolicy.TabFocus)  # no focus frame after a mouse click
            b.clicked.connect(lambda _, n=i: self.open_page(n))
            group.addButton(b, i)
            menu.addWidget(b)
        self._nav = group
        menu.addStretch()
        self._update_text = label(f"Version {self.version}", "muted", wrap=True)
        self._update_button = button("Update", self._install_update, "primary")
        self._update_button.hide()
        menu.addWidget(self._update_text)
        menu.addWidget(self._update_button)

        self._title = label(name="title")
        self._game = label()
        self._game.setTextFormat(Qt.TextFormat.RichText)
        main = QWidget()
        column = QVBoxLayout(main)
        column.setContentsMargins(20, 16, 20, 16)
        column.setSpacing(14)
        column.addLayout(row(self._title, None, self._game))
        column.addWidget(self._stack, 1)

        root = QWidget()
        layout = QHBoxLayout(root)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(side)
        layout.addWidget(main, 1)
        self.setCentralWidget(root)
        self.open_page(0)
        self.instalock.picker.list.setFocus()

    def open_page(self, index):
        self._stack.setCurrentIndex(index)
        self._title.setText(self.pages[index].title)
        self._nav.button(index).setChecked(True)

    # ---- background work ------------------------------------------------------

    def _background(self, work, then, failed=None):
        """Runs work() on another thread, then then(result) or failed(message) here."""
        if self._closing:  # a last signal can arrive while the window closes
            return

        def job():
            try:
                callback, result = then, work()
            except (RiotError, updater.UpdateError) as e:
                callback, result = failed, str(e)
            except Exception:
                log.exception("Background job failed")
                callback, result = failed, "Something went wrong, see the Log page"
            if callback and not self._closing:
                self._done.emit(callback, result)
        self._jobs.submit(job)

    def _update_game_data(self, game_version=""):
        def work():
            try:
                changed = self.ctx.data.update(game_version)
            except (requests.RequestException, ValueError, KeyError, TypeError) as e:
                log.warning("Game data not updated, using what's saved: %s", e)
                return False
            if changed:
                data = self.ctx.data
                self.ctx.config.add_game_data({a["name"]: a["id"] for a in data.agents},
                                              [m["name"] for m in data.maps], [w["name"] for w in data.weapons])
            return changed

        def then(changed):
            if changed:
                self.instalock.reload()
                self.settings.fill_weapons()
                self._show_game()
        self._background(work, then)

    # ---- game -----------------------------------------------------------------

    def _on_connection(self, problem):
        self._problem = problem
        if not problem:
            self.settings.show_region(self.ctx.client)
            self._background(self.ctx.client.warm_up, None)
            self._update_game_data(self.ctx.client.version)
        self._show_game()

    def _on_state(self, state):
        self._state = state
        self.instalock.set_state(state)
        loop = state.loop if state else ""
        for page, loops in ((self.players, (PREGAME, INGAME)), (self.loadouts, (INGAME,))):
            page.button.setEnabled(loop in loops)
        self._show_game()

    def _on_side(self, side):
        self._side = side
        self._show_game()

    def _show_game(self):
        c = theme.colors
        if self._problem or not self._state:
            self._game.setText(f"<span style='color:{c['muted']}'>●&nbsp; {self._problem or 'Loading...'}</span>")
            return
        parts = [STATES.get(self._state.loop, "Loading")]
        if self._state.loop != MENUS and self.ctx.data.map_name(self._state.map_url):
            parts.append(self.ctx.data.map_name(self._state.map_url))
        if self._side:
            parts.append(f"<b style='color:{c[self._side]}'>{self._side}</b>")
        self._game.setText(f"<span style='color:{c['good']}'>●</span>&nbsp; " + " &nbsp;·&nbsp; ".join(parts))

    def _set_region(self, code):
        self.ctx.config["region"] = code
        self.ctx.client.fallback_region = code
        self.ctx.client.connected = False    # the engine logs in again
        self.engine.retry()

    def _dodge(self):
        self._background(self.ctx.client.dodge,
                         lambda _: self.instalock.set_status("Dodged the match", "good"),
                         lambda text: self.instalock.set_status(f"Couldn't dodge: {text}", "bad"))

    def _load_players(self):
        loop = self._state.loop if self._state else ""
        self._load_number += 1
        number = self._load_number
        page = self.players
        page.button.setEnabled(False)
        page.status.setText("Getting players...")

        def current():
            return number == self._load_number and not self._closing

        def finish(text):
            if current():
                page.status.setText(text)
                page.button.setEnabled(bool(self._state) and self._state.loop in (PREGAME, INGAME))

        def work():
            try:
                match_id, players = current_players(self.ctx.client, loop)
            except NotInPhase:
                raise RiotError("Join a match first") from None
            self._done.emit(lambda p: page.show_players(p), players)
            self._stats.load(match_id, players,
                             lambda puuid, stats: current() and self._done.emit(lambda s: page.show_stats(puuid, s), stats),
                             cancelled=lambda: not current())

        self._background(work, lambda _: finish("Double-click a player to copy the name"), finish)

    def _load_loadouts(self):
        page = self.loadouts
        page.button.setEnabled(False)
        page.status.setText("Getting loadouts...")

        def finish(text):
            page.status.setText(text)
            page.button.setEnabled(bool(self._state) and self._state.loop == INGAME)

        def work():
            if not self.ctx.data.complete:
                raise RiotError("Skin names are still downloading, try again in a moment")
            try:
                return match_loadouts(self.ctx.client, self.ctx.data, self.ctx.config["skinsOrder"])
            except NotInPhase:
                raise RiotError("Works once the match has started") from None

        def then(loadouts):
            page.show_loadouts(loadouts)
            finish(f"{len(loadouts)} player{'s' if len(loadouts) != 1 else ''}")
        self._background(work, then, finish)

    # ---- look -----------------------------------------------------------------

    def _apply_theme(self):
        theme.apply(self.ctx.config["Theme"])
        self.instalock._show_delay()
        self.players.recolor()
        self.loadouts.recolor()
        self._show_game()

    # ---- updates --------------------------------------------------------------

    def _check_updates(self):
        def then(release):
            if not release:
                self._update_text.setText(f"Version {self.version}, up to date")
                return
            self._release = release
            self._update_text.setText(f"Version {release.version} is available")
            self._update_button.show()
        self._background(lambda: updater.check(self.version), then,
                         lambda text: self._update_text.setText(f"Version {self.version}\n{text}"))

    def _install_update(self):
        if self._updating:
            return
        if not updater.can_install():
            QDesktopServices.openUrl(QUrl(updater.PAGE))
            return
        self._updating = True
        self._update_button.setEnabled(False)
        release, exe = self._release, sys.executable
        shown = [-1]

        def progress(percent):
            if percent != shown[0]:
                shown[0] = percent
                self._done.emit(lambda p: self._update_button.setText(f"Downloading {p}%"), percent)

        def work():
            updater.install(updater.download(release, exe, progress), exe)

        def failed(text):
            self._updating = False
            self._update_text.setText(text)
            self._update_button.setText("Try again")
            self._update_button.setEnabled(True)
        self._background(work, lambda _: self.close(), failed)

    def showEvent(self, event):
        super().showEvent(event)
        QTimer.singleShot(0, lambda: self.ctx.images.resume(self.devicePixelRatioF()))

    def closeEvent(self, event):
        self._closing = True
        logs.memory.listener = None
        self.engine.stop()
        self._jobs.shutdown(wait=False, cancel_futures=True)
        self.ctx.images.close()
        event.accept()


def _qt_message(kind, _, text):
    level = {QtMsgType.QtDebugMsg: logging.DEBUG, QtMsgType.QtInfoMsg: logging.INFO,
             QtMsgType.QtWarningMsg: logging.WARNING}.get(kind, logging.ERROR)
    logging.getLogger("qt").log(level, text)


def run(version, config):
    qInstallMessageHandler(_qt_message)
    app = QApplication(sys.argv[:1])
    app.setApplicationName(TITLE)
    app.setStyle("Fusion")
    font = app.font()
    # Player names use many alphabets. Without this, Windows searches all fonts for the first
    # Japanese name, which froze the window for seconds while the game was loading
    font.setFamilies([font.family(), "Yu Gothic UI", "Malgun Gothic", "Microsoft YaHei UI", "Segoe UI Symbol", "Segoe UI Emoji"])
    font.setPointSizeF(10)
    app.setFont(font)
    theme.apply(config["Theme"])
    # On the app object so it outlives this function. Threads may still hold on to it while closing
    app.window = Window(version, config)
    app.window.show()
    QTimer.singleShot(0, lambda: log.info("Window open"))
    return app.exec()

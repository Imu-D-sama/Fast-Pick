from PyQt6.QtCore import QSize, Qt, QTimer, QUrl, pyqtSignal
from PyQt6.QtGui import QColor, QDesktopServices, QFont, QFontDatabase, QIcon, QPainter, QPixmap
from PyQt6.QtWidgets import (
    QAbstractItemView, QApplication, QCheckBox, QComboBox, QHBoxLayout, QHeaderView, QListView, QListWidget,
    QListWidgetItem, QPlainTextEdit, QScrollArea, QSlider, QStackedWidget, QTableWidget, QTableWidgetItem,
    QVBoxLayout, QWidget,
)

from .. import log as logs
from ..defaults import DEFAULT_CONFIG
from ..paths import LOG_DIR
from ..riot import PREGAME
from . import theme
from .widgets import NAME, AgentPicker, Segmented, button, card, label, picture_icon, row

GUN = QSize(176, 66)     # size of a weapon picture


class Page(QWidget):
    title = ""

    def __init__(self, ctx):
        super().__init__()
        self.ctx = ctx
        self.setObjectName("page")
        self.box = QVBoxLayout(self)
        self.box.setContentsMargins(0, 0, 0, 0)
        self.box.setSpacing(12)


class InstalockPage(Page):
    title = "Instalock"
    armed = pyqtSignal(bool)
    dodge = pyqtSignal()
    selection_changed = pyqtSignal()

    def __init__(self, ctx):
        super().__init__(ctx)
        config = ctx.config
        self._on = False
        self._modes = Segmented({"Normal": "One agent", "Map": "Agent per map", "Random": "Random"}, config["mapMode"])
        self._modes.changed.connect(self._set_mode)
        self.summary = label(name="muted")

        self.maps = QListWidget()
        self.maps.setIconSize(QSize(72, 40))
        self.maps.setFixedWidth(230)
        self.maps.currentItemChanged.connect(lambda *_: self._show_choice())
        self.picker = AgentPicker(ctx.images)
        self.picker.picked.connect(self._picked)
        self._random = label("Locks a random agent you own that your team hasn't taken.", "muted")
        self._random.setAlignment(Qt.AlignmentFlag.AlignCenter)
        choose = QWidget()
        line = QHBoxLayout(choose)
        line.setContentsMargins(0, 0, 0, 0)
        line.setSpacing(12)
        line.addWidget(self.maps)
        line.addWidget(self.picker, 1)
        self._stack = QStackedWidget()
        self._stack.addWidget(choose)
        self._stack.addWidget(self._random)

        self._delay = QSlider(Qt.Orientation.Horizontal, minimum=0, maximum=16, pageStep=2)
        self._delay.setFixedWidth(200)
        self._delay.setAccessibleName("Delay before picking")
        self._delay.setValue(round(config["delay"] * 2))
        self._delay_text = label()
        self._delay.valueChanged.connect(self._show_delay)
        # Saves when the slider rests instead of on every step
        self._save_delay = QTimer(self, singleShot=True, interval=300)
        self._save_delay.timeout.connect(lambda: self.ctx.config.__setitem__("delay", self._delay.value() / 2))
        self._delay.valueChanged.connect(self._save_delay.start)
        self._show_delay()

        action = Segmented({"Lock": "Lock in", "Hover": "Only select"}, config["instalockMode"])
        action.changed.connect(lambda v: self._save("instalockMode", v))
        self.start = button("Start", self.toggle, "primary")
        self.start.setMinimumSize(130, 38)
        self.dodge_button = button("Dodge", self.dodge.emit)
        self.dodge_button.setMinimumHeight(38)
        self.dodge_button.setToolTip("Leaves agent select. Riot's dodge penalty applies")
        self.dodge_button.setEnabled(False)
        self.status = label("Pick an agent and press Start")

        self.box.addLayout(row(self._modes, None, self.summary))
        self.box.addWidget(self._stack, 1)
        self.box.addWidget(card(
            row(label("Delay"), self._delay, self._delay_text, None, action),
            row(self.status, None, self.dodge_button, self.start)))
        self.reload()
        self._show_mode()

    def reload(self):
        """Fills in the agents and maps, again after new game data arrived."""
        current = self.maps.currentItem().data(NAME) if self.maps.currentItem() else None
        chosen = self.ctx.config["mapAgentSelect"]
        self.maps.blockSignals(True)
        self.maps.clear()
        blank = QPixmap(72, 40)
        blank.fill(Qt.GlobalColor.transparent)
        for m in self.ctx.data.maps:
            item = QListWidgetItem(QIcon(blank), _map_text(m["name"], chosen.get(m["name"], "None")))
            item.setData(NAME, m["name"])
            self.maps.addItem(item)
            self.ctx.images.get(m["image"], 72, 40, lambda p, i=item: i.setIcon(picture_icon(p)), fill=True)
            if m["name"] == current:
                self.maps.setCurrentItem(item)
        if not self.maps.currentItem():
            self.maps.setCurrentRow(0)
        self.maps.blockSignals(False)
        self.picker.set_agents(self.ctx.data.agents, self._choice())

    def _save(self, key, value):
        self.ctx.config[key] = value
        self.selection_changed.emit()

    def _set_mode(self, mode):
        self._save("mapMode", mode)
        self._show_mode()

    def _show_mode(self):
        mode = self.ctx.config["mapMode"]
        self._stack.setCurrentIndex(1 if mode == "Random" else 0)
        self.maps.setVisible(mode == "Map")
        self._show_choice()

    def _choice(self):
        if self.ctx.config["mapMode"] == "Map" and self.maps.currentItem():
            return self.ctx.config["mapAgentSelect"].get(self.maps.currentItem().data(NAME), "None")
        return self.ctx.config["agent"]

    def _show_choice(self):
        self.picker.select(self._choice())
        mode = self.ctx.config["mapMode"]
        if mode == "Map":
            agents = self.ctx.config["mapAgentSelect"]
            names = [m["name"] for m in self.ctx.data.maps]
            self.summary.setText(f"{sum(agents.get(n, 'None') != 'None' for n in names)} of {len(names)} maps set")
        else:
            agent = self.ctx.config["agent"]
            self.summary.setText("" if mode == "Random" else "No agent selected" if agent == "None" else f"Selected: {agent}")

    def _picked(self, agent):
        if self.ctx.config["mapMode"] == "Map":
            item = self.maps.currentItem()
            if item:
                self.ctx.config.set_map_agent(item.data(NAME), agent)
                item.setText(_map_text(item.data(NAME), agent))
                self.selection_changed.emit()
        else:
            self._save("agent", agent)
        self._show_choice()

    def _show_delay(self, *_):
        seconds = self._delay.value() / 2
        safe = seconds >= 4
        self._delay_text.setText(f"{seconds:g} s after the match is found" + ("" if safe else ", risky"))
        self._delay_text.setStyleSheet("" if safe else f"color: {theme.colors['bad']}")

    def toggle(self):
        self._on = not self._on
        self.start.setText("Stop" if self._on else "Start")
        self.armed.emit(self._on)

    def set_status(self, text, level):
        self.status.setText(text)
        self.status.setStyleSheet(f"color: {theme.colors[level]}" if level in ("good", "bad") else "")

    def set_state(self, state):
        self.dodge_button.setEnabled(bool(state) and state.loop == PREGAME)


def _map_text(name, agent):
    return f"{name}\n{'Not set' if agent == 'None' else agent}"


class PlayersPage(Page):
    title = "Players"
    load = pyqtSignal()
    COLUMNS = ("Player", "Agent", "Rank", "RR", "Peak", "Win rate", "K/D", "Headshots")

    def __init__(self, ctx):
        super().__init__(ctx)
        self._players, self._stats, self._rows = [], {}, {}
        self.button = button("Get player stats", self.load.emit, "primary")
        self.button.setEnabled(False)  # until the game state is known
        self.status = label("Works in agent select and during a match", "muted")
        self.table = QTableWidget(0, len(self.COLUMNS))
        self.table.setHorizontalHeaderLabels(self.COLUMNS)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(44)
        self.table.setIconSize(QSize(32, 32))
        self.table.setShowGrid(False)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setHighlightSections(False)
        header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.table.cellDoubleClicked.connect(lambda *_: self.copy_name())
        self.table.itemSelectionChanged.connect(self._show_copy)
        self.copy = button("Copy name", self.copy_name)
        self.copy.setEnabled(False)
        self.box.addLayout(row(self.status, None, self.copy, self.button))
        self.box.addWidget(self.table, 1)
        self.box.addWidget(label("K/D and headshots are from the last competitive match.", "muted"))

    def show_players(self, players):
        self._players, self._stats = players, {}
        self._rows = {p.puuid: i for i, p in enumerate(players)}
        self.table.clearSelection()
        self.table.setRowCount(len(players))
        for i, p in enumerate(players):
            agent = self.ctx.data.agent(p.agent_id)
            name = p.name or "Hidden name"
            cells = [name + (" (you)" if p.is_me else ""), agent["name"] if agent else "Not picked"] + [""] * 6
            for column, text in enumerate(cells):
                self.table.setItem(i, column, QTableWidgetItem(text))
            self.table.item(i, 2).setText("Loading...")
            if agent:
                item = self.table.item(i, 1)
                self.ctx.images.get(agent["icon"], 32, 32, lambda pix, it=item: it.setIcon(picture_icon(pix)))
        self.recolor()

    def recolor(self):
        for i, p in enumerate(self._players):
            name = self.table.item(i, 0)
            name.setForeground(QColor(theme.colors["me" if p.is_me else "text" if p.name else "muted"]))
            self.table.item(i, 1).setForeground(QColor(theme.colors.get(p.side, theme.colors["text"])))
            name.setToolTip(p.side)

    def show_stats(self, puuid, stats):
        i = self._rows.get(puuid)
        if i is None:
            return
        rank, peak = (self.ctx.data.rank(t) if t is not None else None for t in (stats.rank, stats.peak))
        wait = "" if stats.done else "..."
        cells = {
            2: rank["name"] if rank else "No data", 3: _text(stats.rr), 4: peak["name"] if peak else "-",
            5: f"{stats.win_rate}% of {stats.games}" if stats.win_rate is not None else "-",
            6: f"{stats.kd:.2f}" if stats.kd is not None else wait or "-",
            7: f"{stats.headshots:g}%" if stats.headshots is not None else wait or "-",
        }
        for column, text in cells.items():
            self.table.item(i, column).setText(text)
        for column, tier in ((2, rank), (4, peak)):
            if tier:
                item = self.table.item(i, column)
                self.ctx.images.get(tier["icon"], 28, 28, lambda pix, it=item: it.setIcon(picture_icon(pix)))

    def _selected(self):
        rows = self.table.selectionModel().selectedRows()
        return self._players[rows[0].row()] if rows and rows[0].row() < len(self._players) else None

    def _show_copy(self):
        player = self._selected()
        self.copy.setEnabled(bool(player and player.name))

    def copy_name(self):
        player = self._selected()
        if player and player.name:
            QApplication.clipboard().setText(player.name)
            self.status.setText(f"Copied {player.name}")


def _text(value):
    return "-" if value is None else str(value)


class LoadoutsPage(Page):
    title = "Loadouts"
    load = pyqtSignal()

    def __init__(self, ctx):
        super().__init__(ctx)
        self._loadouts = []
        self.button = button("Get loadouts", self.load.emit, "primary")
        self.button.setEnabled(False)  # until the game state is known
        self.status = label("Works once the match has started", "muted")
        self.players = QListWidget()
        self.players.setFixedWidth(230)
        self.players.setIconSize(QSize(40, 40))
        self.players.currentRowChanged.connect(self._show)
        self.guns = QListWidget()
        self.guns.setObjectName("plain")
        self.guns.setViewMode(QListView.ViewMode.IconMode)
        self.guns.setMovement(QListView.Movement.Static)
        self.guns.setResizeMode(QListView.ResizeMode.Adjust)
        self.guns.setIconSize(GUN)
        self.guns.setGridSize(QSize(196, 124))
        self.guns.setWordWrap(True)
        self.guns.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        self.box.addLayout(row(self.status, None, self.button))
        line = row(self.players, self.guns, spacing=12)
        line.setStretch(1, 1)
        self.box.addLayout(line, 1)

    def show_loadouts(self, loadouts):
        self._loadouts = loadouts
        self.players.clear()
        for player, guns in loadouts:
            agent = self.ctx.data.agent(player.agent_id)
            item = QListWidgetItem(f"{agent['name'] if agent else 'Unknown'}\n{player.name or player.side or 'Hidden name'}")
            item.setToolTip(player.side)
            self.players.addItem(item)
            if agent:
                self.ctx.images.get(agent["icon"], 40, 40, lambda p, i=item: i.setIcon(picture_icon(p)))
        self.recolor()
        self.players.setCurrentRow(0)
        # The first player is queued already, so the rest loads behind it
        for _, guns in loadouts[1:]:
            for _, skin in guns:
                self.ctx.images.get(skin["icon"], GUN.width(), GUN.height(), lambda _: None)

    def recolor(self):
        for i, (player, _) in enumerate(self._loadouts):
            self.players.item(i).setForeground(QColor(theme.colors.get(player.side, theme.colors["text"])))

    def _show(self, index):
        self.guns.clear()
        if not 0 <= index < len(self._loadouts):
            return
        blank = QPixmap(GUN)
        blank.fill(Qt.GlobalColor.transparent)
        for weapon, skin in self._loadouts[index][1]:
            name = skin["name"]
            item = QListWidgetItem(QIcon(blank), name if weapon.lower() in name.lower() else f"{name}\n{weapon}")
            item.setTextAlignment(Qt.AlignmentFlag.AlignHCenter)
            self.guns.addItem(item)
            self.ctx.images.get(skin["icon"], GUN.width(), GUN.height(), lambda p, i=item: i.setIcon(picture_icon(_centered(p))))


def _centered(pixmap):
    """Guns have different heights. On a fixed canvas their names line up."""
    ratio = pixmap.devicePixelRatio()
    canvas = QPixmap(GUN * ratio)
    canvas.setDevicePixelRatio(ratio)
    canvas.fill(Qt.GlobalColor.transparent)
    size = pixmap.deviceIndependentSize()
    painter = QPainter(canvas)
    painter.drawPixmap(round((GUN.width() - size.width()) / 2), round((GUN.height() - size.height()) / 2), pixmap)
    painter.end()
    return canvas


class SettingsPage(Page):
    title = "Settings"
    theme_changed = pyqtSignal()
    region_changed = pyqtSignal(str)

    def __init__(self, ctx):
        super().__init__(ctx)
        config = ctx.config
        look = Segmented({"System": "System", "Light": "Light", "Dark": "Dark"}, config["Theme"])
        look.changed.connect(self._set_theme)
        scale = Segmented({str(s): f"{s}%" for s in (50, 75, 100, 125, 150)}, str(config["Scaling"]))
        scale.changed.connect(self._set_scale)
        self._scale_hint = label(name="muted")

        self.region = QComboBox()
        for name, code in config["regions"].items():
            self.region.addItem(name, code)
        self.region.setCurrentIndex(max(self.region.findData(config["region"]), 0))
        self.region.activated.connect(lambda _: self.region_changed.emit(self.region.currentData()))
        self.region_hint = label("Used only when it can't be read from the game", "muted")

        updates = QCheckBox("Check for updates when the app starts")
        updates.setChecked(config["CheckForUpdates"])
        updates.toggled.connect(lambda on: config.__setitem__("CheckForUpdates", on))

        self.weapons = QListWidget()
        self.weapons.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.weapons.setMinimumHeight(260)
        self.weapons.model().rowsMoved.connect(lambda *_: self._save_weapons())
        self.weapons.itemChanged.connect(lambda _: self._save_weapons())
        self.fill_weapons()

        body = QWidget()
        body.setObjectName("page")
        column = QVBoxLayout(body)
        column.setContentsMargins(0, 0, 8, 0)
        column.setSpacing(12)
        column.addWidget(card(label("Theme", "heading"), look))
        column.addWidget(card(label("Size", "heading"), row(scale, self._scale_hint, None)))
        column.addWidget(card(label("Region", "heading"), row(self.region, self.region_hint, None)))
        column.addWidget(card(label("Updates", "heading"), updates))
        column.addWidget(card(
            row(label("Weapons in Loadouts", "heading"), None, button("Reset", self._reset_weapons)),
            label("Drag to reorder. Untick a weapon to leave it out.", "muted"), self.weapons))
        column.addStretch()
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(body)
        self.box.addWidget(scroll)

    def _set_theme(self, value):
        self.ctx.config["Theme"] = value
        self.theme_changed.emit()

    def _set_scale(self, value):
        self.ctx.config["Scaling"] = int(value)
        self._scale_hint.setText("Applies the next time you open the app")

    def show_region(self, client):
        if client.region_detected:
            code = client.region
            name = next((n for n, c in self.ctx.config["regions"].items() if c == code), code.upper())
            self.region.setEnabled(False)
            self.region.setCurrentIndex(max(self.region.findData(code), 0))
            self.region_hint.setText(f"{name}, read from the game")
        else:
            self.region.setEnabled(True)
            self.region_hint.setText("Couldn't be read from the game, please choose it")

    def fill_weapons(self):
        order = self.ctx.config["skinsOrder"]
        known = [w["name"] for w in self.ctx.data.weapons] or DEFAULT_CONFIG["skinsOrder"]
        self.weapons.blockSignals(True)
        self.weapons.clear()
        for name in order + [n for n in known if n not in order]:
            item = QListWidgetItem(name)
            item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsDropEnabled | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked if name in order else Qt.CheckState.Unchecked)
            self.weapons.addItem(item)
        self.weapons.blockSignals(False)

    def _save_weapons(self):
        items = [self.weapons.item(i) for i in range(self.weapons.count())]
        self.ctx.config["skinsOrder"] = [i.text() for i in items if i.checkState() == Qt.CheckState.Checked]

    def _reset_weapons(self):
        default = DEFAULT_CONFIG["skinsOrder"]
        self.ctx.config["skinsOrder"] = default + [w["name"] for w in self.ctx.data.weapons if w["name"] not in default]
        self.fill_weapons()


class LogPage(Page):
    title = "Log"
    _line = pyqtSignal(str)

    def __init__(self, ctx):
        super().__init__(ctx)
        self.text = QPlainTextEdit(readOnly=True, maximumBlockCount=2000)
        self.text.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        font = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)
        font.setStyleHint(QFont.StyleHint.Monospace)
        self.text.setFont(font)
        self.text.setPlainText("\n".join(logs.memory.lines))
        # Log lines come from every thread, the signal brings them to this one
        self._line.connect(self.text.appendPlainText)
        logs.memory.listener = self._line.emit
        detailed = QCheckBox("Detailed")
        detailed.setToolTip("Also logs every request and how long it took")
        detailed.setChecked(logs.logging.getLogger().level == logs.logging.DEBUG)
        detailed.toggled.connect(logs.set_debug)
        self._copied = label(name="muted")
        self.box.addLayout(row(
            label("Login tokens and player ids are left out, so this is safe to share.", "muted"), self._copied, None, detailed,
            button("Copy", self._copy),
            button("Open folder", lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(LOG_DIR))))))
        self.box.addWidget(self.text, 1)

    def _copy(self):
        QApplication.clipboard().setText(self.text.toPlainText())
        self._copied.setText("Copied")
        QTimer.singleShot(2000, lambda: self._copied.setText(""))

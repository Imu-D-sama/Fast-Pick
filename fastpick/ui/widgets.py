from PyQt6.QtCore import QSize, Qt, pyqtSignal
from PyQt6.QtGui import QIcon, QPixmap
from PyQt6.QtWidgets import (
    QButtonGroup, QFrame, QHBoxLayout, QLabel, QLineEdit, QListView, QListWidget, QListWidgetItem,
    QPushButton, QSizePolicy, QVBoxLayout, QWidget,
)

NAME = Qt.ItemDataRole.UserRole
ROLES = ("All", "Duelist", "Initiator", "Controller", "Sentinel")


def label(text="", name="", wrap=False):
    w = QLabel(text)
    w.setObjectName(name)
    w.setWordWrap(wrap)
    return w


def button(text, clicked, name=""):
    w = QPushButton(text)
    w.setObjectName(name)
    w.setCursor(Qt.CursorShape.PointingHandCursor)
    w.clicked.connect(lambda: clicked())
    return w


def card(*items, vertical=True):
    frame = QFrame()
    frame.setObjectName("card")
    layout = QVBoxLayout(frame) if vertical else QHBoxLayout(frame)
    layout.setContentsMargins(16, 14, 16, 14)
    layout.setSpacing(10)
    for item in items:
        layout.addWidget(item) if isinstance(item, QWidget) else layout.addLayout(item)
    return frame


def row(*items, spacing=10):
    """Widgets in a line. None is flexible space."""
    layout = QHBoxLayout()
    layout.setSpacing(spacing)
    for item in items:
        if item is None:
            layout.addStretch()
        elif isinstance(item, QWidget):
            layout.addWidget(item)
        else:
            layout.addLayout(item)
    return layout


class Segmented(QWidget):
    """A few choices next to each other, one active."""
    changed = pyqtSignal(str)

    def __init__(self, options, current):
        """options: {value: shown text}"""
        super().__init__()
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self._group = QButtonGroup(self)
        self._buttons = {}
        for i, (value, text) in enumerate(options.items()):
            b = QPushButton(text)
            b.setObjectName("segment")
            b.setCheckable(True)
            b.setFocusPolicy(Qt.FocusPolicy.TabFocus)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setProperty("edge", "first" if i == 0 else "last" if i == len(options) - 1 else "")
            b.clicked.connect(lambda _, v=value: self.changed.emit(v))
            self._group.addButton(b)
            self._buttons[value] = b
            layout.addWidget(b)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.set(current)

    def set(self, value):
        if value in self._buttons:
            self._buttons[value].setChecked(True)


class AgentPicker(QWidget):
    """Agent portraits with a search box and a role filter."""
    picked = pyqtSignal(str)
    ICON = 60

    def __init__(self, images):
        super().__init__()
        self._images = images
        self._role = "All"
        self.search = QLineEdit(placeholderText="Search agents")
        self.search.setClearButtonEnabled(True)
        self.search.setMaximumWidth(220)
        self.search.textChanged.connect(self._filter)
        roles = Segmented({r: r for r in ROLES}, "All")
        roles.changed.connect(self._set_role)
        self.list = QListWidget()
        self.list.setViewMode(QListView.ViewMode.IconMode)
        self.list.setMovement(QListView.Movement.Static)
        self.list.setResizeMode(QListView.ResizeMode.Adjust)
        self.list.setIconSize(QSize(self.ICON, self.ICON))
        self.list.setGridSize(QSize(100, 98))
        self.list.setUniformItemSizes(True)
        self.list.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        # Picking with the keyboard works too, so this follows the selection instead of clicks
        self.list.currentItemChanged.connect(self._on_current)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        layout.addLayout(row(roles, None, self.search))
        layout.addWidget(self.list, 1)

    def set_agents(self, agents, current):
        self.list.blockSignals(True)
        self.list.clear()
        blank = QPixmap(self.ICON, self.ICON)
        blank.fill(Qt.GlobalColor.transparent)
        for agent in [{"name": "None", "role": "", "icon": ""}, *agents]:
            item = QListWidgetItem(QIcon(blank), agent["name"])
            item.setData(NAME, (agent["name"], agent["role"]))
            item.setSizeHint(QSize(94, 92))
            item.setTextAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignBottom)
            self.list.addItem(item)
            self._images.get(agent["icon"], self.ICON, self.ICON, lambda p, i=item: i.setIcon(_same_when_selected(p)))
        self.list.blockSignals(False)
        self.select(current)
        self._filter()

    def select(self, name):
        """Shows a choice without reporting it as picked."""
        self.list.blockSignals(True)
        for i in range(self.list.count()):
            if self.list.item(i).data(NAME)[0] == name:
                self.list.setCurrentRow(i)
                break
        self.list.blockSignals(False)
        self.list.viewport().update()

    def _on_current(self, item):
        if item:
            self.picked.emit(item.data(NAME)[0])

    def _set_role(self, role):
        self._role = role
        self._filter()

    def _filter(self):
        text = self.search.text().strip().lower()
        for i in range(self.list.count()):
            item = self.list.item(i)
            name, role = item.data(NAME)
            item.setHidden(text not in name.lower() or (self._role != "All" and role != self._role))


def _same_when_selected(pixmap):
    """Qt tints the icon of a selected item unless it gets its own picture for that."""
    icon = QIcon(pixmap)
    icon.addPixmap(pixmap, QIcon.Mode.Selected)
    return icon


picture_icon = _same_when_selected

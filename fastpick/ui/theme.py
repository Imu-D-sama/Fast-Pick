"""Colours for the dark and light theme."""
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor, QPalette
from PyQt6.QtWidgets import QApplication

from ..paths import resource

DARK = {
    "bg": "#14171c", "side": "#0f1115", "card": "#1c2027", "raised": "#262b34", "line": "#2e343f",
    "text": "#e9ecf1", "muted": "#949dac", "accent": "#d13438", "accent_hover": "#e04448", "on_accent": "#ffffff",
    "Attacker": "#ff7a70", "Defender": "#4fd0dd", "good": "#5fcf8d", "bad": "#ff7a70", "me": "#f0d98a",
}
LIGHT = {
    "bg": "#f3f4f6", "side": "#e8eaee", "card": "#ffffff", "raised": "#eceef2", "line": "#d5d9e0",
    "text": "#1b1f26", "muted": "#5d6675", "accent": "#c42b30", "accent_hover": "#ad2227", "on_accent": "#ffffff",
    "Attacker": "#bf3026", "Defender": "#0b7582", "good": "#1d7a45", "bad": "#bf3026", "me": "#7d5f00",
}
colors = dict(DARK)

_QSS = """
* {{ outline: none; }}
QToolTip {{ background: {raised}; color: {text}; border: 1px solid {line}; padding: 4px; }}
#sidebar {{ background: {side}; }}
#brand {{ font-size: 17px; font-weight: 700; }}
#title {{ font-size: 20px; font-weight: 600; }}
#card {{ background: {card}; border-radius: 8px; }}
#heading {{ font-weight: 600; }}
#muted, #hint {{ color: {muted}; }}
#nav {{ text-align: left; padding: 10px 14px; border: none; border-radius: 6px; background: transparent; color: {muted}; }}
#nav:hover {{ background: {card}; color: {text}; }}
#nav:checked {{ background: {raised}; color: {text}; font-weight: 600; }}
#nav:focus {{ border: 1px solid {muted}; padding: 9px 13px; }}
QPushButton {{ background: {raised}; color: {text}; border: 1px solid {line}; border-radius: 6px; padding: 7px 16px; }}
QPushButton:hover {{ border-color: {muted}; }}
QPushButton:focus {{ border-color: {text}; }}
QPushButton:disabled {{ color: {muted}; background: transparent; }}
#primary {{ background: {accent}; color: {on_accent}; border-color: {accent}; font-weight: 600; }}
#primary:hover {{ background: {accent_hover}; }}
#primary:focus {{ border-color: {text}; }}
#primary:disabled {{ background: {raised}; color: {muted}; border-color: {line}; }}
#segment {{ padding: 7px 18px; border-radius: 0; margin-left: -1px; }}
#segment[edge="first"] {{ border-top-left-radius: 6px; border-bottom-left-radius: 6px; margin-left: 0; }}
#segment[edge="last"] {{ border-top-right-radius: 6px; border-bottom-right-radius: 6px; }}
#segment:checked {{ background: {accent}; border-color: {accent}; color: {on_accent}; }}
#segment:checked:focus {{ border-color: {text}; }}
QLineEdit {{ background: {raised}; border: 1px solid {line}; border-radius: 6px; padding: 7px 10px; selection-background-color: {accent}; }}
QLineEdit:focus {{ border-color: {muted}; }}
QListWidget, QTableWidget, QPlainTextEdit {{ background: {card}; border: none; border-radius: 8px; }}
QPlainTextEdit {{ padding: 8px; selection-background-color: {accent}; }}
QListWidget::item {{ border-radius: 6px; padding: 4px; color: {text}; }}
QListWidget::item:hover {{ background: {raised}; }}
QListWidget::item:selected {{ background: {accent}; color: {on_accent}; }}
QListWidget:focus, QTableWidget:focus, QPlainTextEdit:focus {{ border: 1px solid {line}; }}
#plain::item:selected, #plain::item:hover {{ background: transparent; color: {text}; }}
QHeaderView::section {{ background: {card}; color: {muted}; border: none; border-bottom: 1px solid {line}; padding: 8px; }}
QTableWidget {{ gridline-color: transparent; }}
QTableWidget::item {{ padding: 0 8px; border-bottom: 1px solid {raised}; }}
QTableWidget::item:selected {{ background: {raised}; }}
QCheckBox {{ spacing: 8px; }}
QCheckBox::indicator, QListWidget::indicator {{ width: 14px; height: 14px; border: 1px solid {muted}; border-radius: 3px; background: {raised}; }}
QCheckBox::indicator:checked, QListWidget::indicator:checked {{ background: {accent}; border-color: {accent}; image: url("{check}"); }}
QCheckBox:focus {{ text-decoration: underline; }}
QScrollArea, #page {{ background: transparent; border: none; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {line}; border-radius: 3px; min-height: 32px; }}
QScrollBar::handle:vertical:hover {{ background: {muted}; }}
QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page {{ background: none; border: none; height: 0; }}
"""


def apply(choice):
    """choice: System, Light or Dark"""
    app = QApplication.instance()
    # Also makes Windows draw a matching title bar
    app.styleHints().setColorScheme({"Light": Qt.ColorScheme.Light, "Dark": Qt.ColorScheme.Dark}.get(
        choice, Qt.ColorScheme.Unknown))
    light = choice == "Light" or (
        choice == "System" and app.styleHints().colorScheme() == Qt.ColorScheme.Light)
    colors.clear()
    colors.update(LIGHT if light else DARK)
    c = {k: QColor(v) for k, v in colors.items()}
    role, p = QPalette.ColorRole, QPalette()
    for r, name in ((role.Window, "bg"), (role.Base, "raised"), (role.AlternateBase, "card"), (role.Button, "raised"),
                    (role.WindowText, "text"), (role.Text, "text"), (role.ButtonText, "text"), (role.Highlight, "accent"),
                    (role.HighlightedText, "on_accent"), (role.PlaceholderText, "muted"), (role.ToolTipBase, "raised"),
                    (role.ToolTipText, "text"), (role.Accent, "accent")):
        p.setColor(r, c[name])
    for r in (role.WindowText, role.Text, role.ButtonText):
        p.setColor(QPalette.ColorGroup.Disabled, r, c["muted"])
    app.setPalette(p)
    app.setStyleSheet(_QSS.format(check=resource("check.svg").replace("\\", "/"), **colors))

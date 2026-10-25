"""Shared dark bronze and crimson theme for the Clockwork PDF desktop UI."""

from __future__ import annotations

from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication


PALETTE = {
    "base": "#121110",
    "panel": "#1b1917",
    "panel_alt": "#211e1b",
    "panel_hover": "#2a2521",
    "stroke": "#39322c",
    "stroke_soft": "#2b2723",
    "text": "#eee8df",
    "muted": "#aaa095",
    "subtle": "#777066",
    "bronze": "#c3985f",
    "bronze_light": "#e1bd83",
    "crimson": "#aa3c45",
    "crimson_hover": "#c04a54",
    "success": "#8ab68d",
    "warning": "#e1b277",
    "danger": "#e28c8e",
}


STYLE_SHEET = r"""
QWidget {
    color: #eee8df;
    font-family: "Segoe UI", "Arial", sans-serif;
    font-size: 10pt;
}
QMainWindow, QWidget#workbenchRoot { background: #121110; }
QWidget#sidebar { background: #171513; border-right: 1px solid #302a25; }
QWidget#mainArea { background: #121110; }
QWidget#topBar { background: #121110; }
QFrame[panel="true"] {
    background: #1b1917;
    border: 1px solid #39322c;
    border-radius: 13px;
}
QFrame[panel="raised"] {
    background: #211e1b;
    border: 1px solid #40372f;
    border-radius: 12px;
}
QFrame#brandMark {
    background: #2d211b;
    border: 1px solid #8e6740;
    border-radius: 22px;
}
QLabel#brandRoman { color: #e1bd83; font-size: 10pt; font-weight: 700; }
QLabel#brandName { color: #f0e9df; font-size: 12pt; font-weight: 700; letter-spacing: 1px; }
QLabel#brandCaption { color: #8d8276; font-size: 8pt; }
QLabel#pageTitle { color: #f2ece3; font-size: 19pt; font-weight: 650; }
QLabel#pageSubtitle { color: #aaa095; font-size: 9pt; }
QLabel#sectionTitle { color: #e8dfd2; font-size: 11pt; font-weight: 650; }
QLabel#sectionEyebrow { color: #c3985f; font-size: 8pt; font-weight: 700; letter-spacing: 1.2px; }
QLabel#mutedText { color: #aaa095; }
QLabel#subtleText { color: #777066; font-size: 8pt; }
QLabel#statusText { color: #c5b9aa; font-size: 9pt; }
QLabel#errorText { color: #ef9a9c; background: #321d1e; border: 1px solid #6c3035; border-radius: 8px; padding: 9px; }
QLabel#successText { color: #a5c9a4; background: #20291f; border: 1px solid #3b593c; border-radius: 8px; padding: 9px; }
QLabel#sizeSummary { color: #e3d7c7; font-size: 10pt; font-weight: 650; }
QPushButton {
    background: #292521;
    color: #e8dfd2;
    border: 1px solid #463d34;
    border-radius: 8px;
    padding: 8px 12px;
    min-height: 20px;
}
QPushButton:hover { background: #342d27; border-color: #806345; }
QPushButton:pressed { background: #211e1b; }
QPushButton:disabled { color: #6e675f; background: #201e1b; border-color: #302b26; }
QPushButton#primaryButton {
    color: #17110d;
    background: #c3985f;
    border: 1px solid #d5aa70;
    border-radius: 9px;
    font-size: 10pt;
    font-weight: 750;
    padding: 11px 15px;
}
QPushButton#primaryButton:hover { background: #d4aa70; border-color: #e6c48e; }
QPushButton#primaryButton:disabled { color: #817768; background: #4b4032; border-color: #594a38; }
QPushButton#quietButton { background: transparent; border-color: transparent; color: #aaa095; }
QPushButton#quietButton:hover { background: #292521; border-color: #39322c; color: #eee8df; }
QPushButton#navButton {
    text-align: left;
    padding: 9px 10px;
    background: transparent;
    border: 1px solid transparent;
    color: #aaa095;
    border-radius: 8px;
}
QPushButton#navButton:hover { background: #25211e; color: #eee8df; }
QPushButton#navButton:checked { background: #30251e; border-color: #6e5036; color: #e6c187; }
QPushButton#navButton:checked:hover { background: #362a21; }
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QTextEdit, QPlainTextEdit {
    background: #141311;
    color: #eee8df;
    border: 1px solid #403931;
    border-radius: 7px;
    padding: 7px 9px;
    selection-background-color: #805b3b;
}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus,
QTextEdit:focus, QPlainTextEdit:focus { border-color: #b28652; }
QLineEdit:disabled, QComboBox:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled { color: #777066; }
QComboBox::drop-down { border: 0; width: 24px; }
QComboBox QAbstractItemView {
    background: #211e1b; color: #eee8df; border: 1px solid #514438;
    selection-background-color: #4d3928; outline: 0;
}
QCheckBox { spacing: 9px; color: #e8dfd2; }
QCheckBox::indicator { width: 18px; height: 18px; border: 1px solid #62584c; border-radius: 5px; background: #141311; }
QCheckBox::indicator:hover { border-color: #c3985f; }
QCheckBox::indicator:checked { background: #b18450; border-color: #d3a66d; image: none; }
QListWidget {
    background: #141311;
    border: 1px solid #39322c;
    border-radius: 8px;
    padding: 4px;
    outline: none;
}
QListWidget::item { border-radius: 6px; padding: 7px 8px; margin: 1px; color: #d9d0c4; }
QListWidget::item:selected { background: #3a2c21; color: #f1d3a0; }
QListWidget::item:hover:!selected { background: #25211e; }
QTableWidget { background: #141311; alternate-background-color: #1c1917; border: 1px solid #403931; gridline-color: #332d27; border-radius: 7px; }
QHeaderView::section { background: #292521; color: #cbbba6; border: 0; border-right: 1px solid #403931; padding: 5px; }
QProgressBar { background: #141311; border: 1px solid #3d352d; border-radius: 6px; text-align: center; color: #d6c9b8; min-height: 12px; max-height: 12px; }
QProgressBar::chunk { background: #a83d45; border-radius: 5px; }
QScrollArea { background: transparent; border: 0; }
QScrollBar:vertical { background: #171513; width: 9px; margin: 2px; }
QScrollBar::handle:vertical { background: #51463a; border-radius: 4px; min-height: 26px; }
QScrollBar::handle:vertical:hover { background: #8b6845; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar:horizontal { height: 9px; background: #171513; margin: 2px; }
QScrollBar::handle:horizontal { background: #51463a; border-radius: 4px; min-width: 26px; }
QStatusBar { color: #8b8174; background: #121110; border-top: 1px solid #2c2722; }
QToolTip { background: #292521; color: #eee8df; border: 1px solid #8a6847; padding: 4px 7px; }
QFrame#accentRule { background: #7f343a; max-height: 2px; border: 0; }
QWidget#optionRow { background: transparent; }
"""


def apply_theme(app: QApplication) -> None:
    """Apply Clockwork's desktop palette and widget styling to a QApplication."""
    app.setStyle("Fusion")
    palette = QPalette()
    palette.setColor(QPalette.ColorRole.Window, QColor(PALETTE["base"]))
    palette.setColor(QPalette.ColorRole.WindowText, QColor(PALETTE["text"]))
    palette.setColor(QPalette.ColorRole.Base, QColor(PALETTE["base"]))
    palette.setColor(QPalette.ColorRole.AlternateBase, QColor(PALETTE["panel_alt"]))
    palette.setColor(QPalette.ColorRole.ToolTipBase, QColor(PALETTE["panel_alt"]))
    palette.setColor(QPalette.ColorRole.ToolTipText, QColor(PALETTE["text"]))
    palette.setColor(QPalette.ColorRole.Text, QColor(PALETTE["text"]))
    palette.setColor(QPalette.ColorRole.Button, QColor(PALETTE["panel_alt"]))
    palette.setColor(QPalette.ColorRole.ButtonText, QColor(PALETTE["text"]))
    palette.setColor(QPalette.ColorRole.Highlight, QColor(PALETTE["bronze"]))
    palette.setColor(QPalette.ColorRole.HighlightedText, QColor(PALETTE["base"]))
    palette.setColor(QPalette.ColorRole.Link, QColor(PALETTE["bronze_light"]))
    app.setPalette(palette)
    app.setStyleSheet(STYLE_SHEET)

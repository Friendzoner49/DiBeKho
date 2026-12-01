"""Colours (light and dark theme) and the rounded look of the app."""

import tempfile
from pathlib import Path

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QPainter, QPalette, QPixmap, QPolygonF
from PySide6.QtWidgets import (
    QApplication,
)


# Row highlight colours. Light theme: pale backgrounds; dark theme (e.g. macOS Dark Mode): deep tones,
# so the white text stays readable. sync_theme_colors() updates these objects in place.
_THEMES = {
    "light": {"RED": "#fde2e1", "YELLOW": "#fff4cc", "ORANGE": "#ffd9a8", "hint": "#666666", "banner": "#eef5ff",
              "alert": "#c0392b", "warn": "#b35900", "border": "#c6c6c6", "hover": "#eef2f7", "pressed": "#dde4ec"},
    "dark": {"RED": "#6e2a2a", "YELLOW": "#5e4c14", "ORANGE": "#6e4210", "hint": "#a0a0a0", "banner": "#1f3550",
             "alert": "#ff7b72", "warn": "#ffb066", "border": "#55585c", "hover": "#363a3f", "pressed": "#2a2d31"},
}
RED = QColor(_THEMES["light"]["RED"])
YELLOW = QColor(_THEMES["light"]["YELLOW"])
ORANGE = QColor(_THEMES["light"]["ORANGE"])  # running low: order more
GREY = QColor("#888888")


def is_dark() -> bool:
    app = QApplication.instance()
    return app is not None and app.palette().color(QPalette.Window).lightness() < 128


def theme_color(name: str) -> str:
    """'hint', 'banner', 'alert' or 'warn' for the current light/dark theme."""
    return _THEMES["dark" if is_dark() else "light"][name]


def sync_theme_colors() -> None:
    colors = _THEMES["dark" if is_dark() else "light"]
    RED.setRgb(QColor(colors["RED"]).rgb())
    YELLOW.setRgb(QColor(colors["YELLOW"]).rgb())
    ORANGE.setRgb(QColor(colors["ORANGE"]).rgb())


def _arrow_urls() -> tuple[str, str]:
    """(up, down) arrow PNG paths in the current text colour, drawn once per colour into the temp folder."""
    folder = Path(tempfile.gettempdir()) / "dibekho-arrows"
    folder.mkdir(exist_ok=True)
    colour = QApplication.palette().color(QPalette.ColorRole.Text)
    out = []
    for name, tip_up in (("up", True), ("down", False)):
        path = folder / f"{name}-{colour.name()[1:]}.png"
        if not path.exists():
            pix = QPixmap(10, 6)
            pix.fill(Qt.GlobalColor.transparent)
            p = QPainter(pix)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(colour)
            p.drawPolygon(QPolygonF([QPointF(0, 6), QPointF(10, 6), QPointF(5, 0)] if tip_up
                                    else [QPointF(0, 0), QPointF(10, 0), QPointF(5, 6)]))
            p.end()
            pix.save(str(path))
        out.append(path.as_posix())
    return out[0], out[1]


def _rounded_qss() -> str:
    border, hover, pressed = theme_color("border"), theme_color("hover"), theme_color("pressed")
    up, down = _arrow_urls()
    return f"""
        /* Setting any application-wide stylesheet moves Qt to its "styled" background painting path for
        every widget, not only the ones a rule below actually targets -- without these, a plain QWidget
        stops following the live (light or dark) palette and falls back to a flat default. */
        QWidget {{ background-color: palette(window); color: palette(window-text); }}
        QAbstractItemView {{
            background-color: palette(base);
            alternate-background-color: palette(alternate-base);
            color: palette(text);
        }}
        QLineEdit, QComboBox, QDateEdit, QAbstractSpinBox {{
            background-color: palette(base);
            color: palette(text);
        }}
        QPushButton {{
            background-color: palette(button);
            color: palette(button-text);
            border: 1px solid {border};
            border-radius: 6px;
            padding: 5px 14px;
        }}
        QPushButton:hover {{ background: {hover}; }}
        QPushButton:pressed {{ background: {pressed}; }}
        QPushButton:default {{ border: 1px solid palette(highlight); }}
        QLineEdit, QComboBox, QDateEdit, QSpinBox, QDoubleSpinBox, QAbstractSpinBox {{
            border: 1px solid {border};
            border-radius: 6px;
            padding: 3px 6px;
        }}
        QComboBox::drop-down, QDateEdit::drop-down {{ border: none; width: 20px; }}
        /* A bordered QComboBox/QSpinBox no longer gets Fusion's arrows (this was a bug in every release): draw
        them from small images made at run time in the current text colour (see _arrow_urls). */
        QComboBox::down-arrow, QDateEdit::down-arrow, QAbstractSpinBox::down-arrow {{
            image: url({down}); width: 10px; height: 6px;
        }}
        QAbstractSpinBox::up-arrow {{ image: url({up}); width: 10px; height: 6px; }}
        QAbstractSpinBox::up-button, QAbstractSpinBox::down-button {{
            subcontrol-origin: border; width: 18px; border: none;
        }}
        QAbstractSpinBox::up-button {{ subcontrol-position: top right; }}
        QAbstractSpinBox::down-button {{ subcontrol-position: bottom right; }}
        QLineEdit:focus, QComboBox:focus, QDateEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus {{
            border: 1px solid palette(highlight);
        }}
        QGroupBox {{
            border: 1px solid {border};
            border-radius: 8px;
            margin-top: 12px;
            padding-top: 10px;
        }}
        QGroupBox::title {{
            subcontrol-origin: margin;
            left: 10px;
            padding: 0 4px;
        }}
        QTabWidget::pane {{
            border: 1px solid {border};
            border-radius: 8px;
        }}
        QTabBar::tab {{
            border: 1px solid {border};
            border-bottom: none;
            border-top-left-radius: 6px;
            border-top-right-radius: 6px;
            padding: 5px 14px;
            margin-right: 2px;
        }}
        QTabBar::tab:selected {{ background: {hover}; }}
        QTabBar::tab:!selected {{ margin-top: 2px; }}
        QTableView, QTreeView, QListView {{
            border: 1px solid {border};
            border-radius: 6px;
        }}
        QHeaderView::section {{
            border: none;
            border-bottom: 1px solid {border};
            padding: 4px;
        }}
    """


def apply_rounded_style(app: QApplication) -> None:
    """A softer look for buttons, inputs, tabs and panels (the user's own words: 'bo tròn... để trông nó
    mềm mại hơn'), while leaving the OS window frame itself untouched -- it already comes rounded on both
    Windows 11 and macOS, and drawing a frameless window instead would lose the native minimize/maximize/
    move behaviour. Fusion (already forced by app.setStyle) renders QSS the same way on both platforms.
    Colours come from theme_color(), so this stays readable in dark mode; re-applied whenever the OS
    palette changes, the same trigger sync_theme_colors() reacts to via fill_table()."""
    app.setStyleSheet(_rounded_qss())
    if not getattr(app, "_rounded_style_wired", False):
        app.paletteChanged.connect(lambda *_: app.setStyleSheet(_rounded_qss()))
        app._rounded_style_wired = True

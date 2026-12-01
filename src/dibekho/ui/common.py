"""Shared UI helpers: app context, tables, formatting, messages."""

import re
import sqlite3
import sys
import tempfile
import unicodedata
from datetime import date
from pathlib import Path

from PySide6.QtCore import QDate, QEvent, QObject, QPointF, Qt, QUrl, Signal
from PySide6.QtGui import QBrush, QColor, QDesktopServices, QPainter, QPalette, QPixmap, QPolygonF, QValidator
from PySide6.QtWidgets import (
    QAbstractButton,
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
    QDateEdit,
    QDialog,
    QDoubleSpinBox,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QHBoxLayout,
    QStyledItemDelegate,
    QTableView,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from dibekho import db
from dibekho import i18n
from dibekho.core import activity, deliveries, fx
from dibekho.core.text import fmt_qty, parse_number
from dibekho.core.workspace import Config, Workspace
from dibekho.i18n import t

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


class AppContext(QObject):
    """Holds the open database and notifies screens when data changes."""

    changed = Signal()

    def __init__(self, cfg: Config, ws: Workspace):
        super().__init__()
        self.cfg = cfg
        self.ws = ws
        self.conn: sqlite3.Connection = db.connect(ws.db_path)
        self.receipt_draft = None  # a new receipt closed before saving (ReceiptInput), offered again next time
        self.web_inbox = []  # requests staff sent from the web, waiting for the owner's approval (Cần xử lý)
        self.staff_pushes = []  # changes of machines signed in with a staff account, waiting (ui/staff_pushes.py)
        self.ask_rate = None  # set by the window: fetch the exchange rate in the background (ui/currency_switch)
        self.cost_rate_wanted = False  # the import prices on screen are converted: keep the rate fresh
        self.rate_asked_at = float("-inf")

    def notify(self) -> None:
        self.changed.emit()

    def log_action(self, action: str) -> None:
        """Call just before an action that writes data: one line in the activity log (data/app.log)."""
        activity.log("action", action)

    def close(self) -> None:
        self.conn.close()
        self.conn = None

    def reopen(self) -> None:
        if self.conn is not None:
            self.conn.close()
        self.conn = db.connect(self.ws.db_path)
        # The file was replaced (restore, package, reset): its last_change_at and cloud_last_push_at both
        # come from the older copy, so without this the cloud would never be told and the web would keep
        # showing the old data.
        with db.transaction(self.conn):
            db.touch(self.conn)
        self.notify()


class NoWheelCombo(QComboBox):
    """A drop-down that ignores the mouse wheel: scrolling a long table must never change a choice on the way
    (a customer's '管根套 90-110' ended up as a PPE membrane, 9 wheel notches further down the list)."""

    def wheelEvent(self, event):
        event.ignore()  # the table under it scrolls instead


def location_name(location_id) -> str:
    """Kho tổng / Văn phòng in the interface language."""
    from dibekho.core.stock import LOCATION_CODES, MAIN

    return t(f"loc.{LOCATION_CODES.get(location_id, LOCATION_CODES[MAIN])}")


def location_combo(selected=None) -> "NoWheelCombo":
    from dibekho.core.stock import LOCATIONS, MAIN

    combo = NoWheelCombo()
    for loc in LOCATIONS:
        combo.addItem(location_name(loc), loc)
    combo.setCurrentIndex(max(combo.findData(selected or MAIN), 0))
    return combo


class NoWheelSpin(QDoubleSpinBox):
    """A quantity box that ignores the mouse wheel, for the same reason as NoWheelCombo.
    Shows 20, not 20,00. '.' and ',' are both the decimal point and there is no thousands separator:
    with the Vietnamese locale Qt read '1.5' as 15."""

    def wheelEvent(self, event):
        event.ignore()

    def textFromValue(self, value):
        text = f"{value:.{self.decimals()}f}"
        if "." in text:
            text = text.rstrip("0").rstrip(".")
        return text.replace(".", self.locale().decimalPoint())

    def valueFromText(self, text):
        try:
            return parse_number(text or "0")
        except ValueError:
            return 0.0

    def validate(self, text, pos):
        s = unicodedata.normalize("NFKC", text).strip().replace("。", ".")
        if re.fullmatch(rf"\d*([.,]\d{{0,{self.decimals()}}})?", s) is None:
            return QValidator.Invalid, text, pos
        if s in ("", ".", ","):
            return QValidator.Intermediate, text, pos
        return (QValidator.Acceptable if parse_number(s) <= self.maximum() else QValidator.Invalid), text, pos

    def fixup(self, text):
        return text


class NoWheelDate(QDateEdit):
    def wheelEvent(self, event):
        event.ignore()


class ActivityFilter(QObject):
    """Installed on the QApplication: writes each button click, menu choice and window opened to the activity
    log (core.activity). Typed text is never logged. Every event passes through here, so it returns at once
    for the other event types and never stops an event."""

    def eventFilter(self, obj, event):
        kind = event.type()
        if kind not in (QEvent.MouseButtonRelease, QEvent.Show):
            return False
        try:
            if kind == QEvent.Show:
                if isinstance(obj, QDialog) and not isinstance(obj, QMessageBox):
                    activity.log("window", obj.windowTitle())
            elif event.button() == Qt.LeftButton:
                if isinstance(obj, QMenu):
                    action = obj.activeAction()
                    if action is not None and action.text():
                        activity.log("menu", action.text().replace("&", ""))
                elif isinstance(obj, QAbstractButton) and obj.isEnabled() and obj.rect().contains(event.position().toPoint()):
                    label = obj.text().replace("&", "") or obj.toolTip()
                    if obj.isCheckable():
                        label += " ☑" if not obj.isChecked() else " ☐"  # the state after this click
                    window = obj.window().windowTitle() if obj.window() else ""
                    activity.log("click", f"{label} · {window}" if window else label)
        except Exception:
            pass
        return False


# ---- formatting ------------------------------------------------------------

def fmt_date(value) -> str:
    if not value:
        return ""
    if isinstance(value, str):
        value = date.fromisoformat(value[:10])
    return value.strftime("%d/%m/%Y")


def to_qdate(d: date) -> QDate:
    return QDate(d.year, d.month, d.day)


def from_qdate(q: QDate) -> date:
    return date(q.year(), q.month(), q.day())


def date_edit(day: date, kind: type[QDateEdit] = QDateEdit) -> QDateEdit:
    """A date box with its calendar, written the Vietnamese way. kind=NoWheelDate inside a form."""
    box = kind()
    box.setCalendarPopup(True)
    box.setDisplayFormat("dd/MM/yyyy")
    box.setDate(to_qdate(day))
    return box


def show_picked(button: QPushButton, text: str) -> None:
    """The product chosen on a row of a form, on the button that opens the picker; grey while none is chosen."""
    button.setText(text or t("receipt_form.pick"))
    button.setToolTip(text)
    button.setStyleSheet("text-align: left; padding-left: 6px;" +
                         (f"color: {theme_color('hint')};" if not text else ""))


def status_text(status: str) -> str:
    return t(f"status.{status}")


def kind_text(kind: str) -> str:
    return t(f"kind.{kind}")


# ---- tables ----------------------------------------------------------------

class SortItem(QTableWidgetItem):
    """Item that sorts by a hidden key (numbers, ISO dates) but shows formatted text."""

    def __init__(self, text: str, key):
        super().__init__(text)
        self.key = key

    def __lt__(self, other):
        if isinstance(other, SortItem):
            a, b = self.key, other.key
            if a is None:
                return b is not None
            if b is None:
                return False
            return a < b
        return super().__lt__(other)


def right_item(text: str, key) -> SortItem:
    """A number: on the right of its cell, sorted by `key`."""
    item = SortItem(text, key)
    item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
    return item


def num_item(value) -> SortItem:
    return right_item(fmt_qty(value) if value is not None else "", value)


def show_money(value, currency: str = "", rate=None, approx: bool = True) -> str:
    """An amount as the screens show it: dong, or yuan when the ₫ / ¥ switch says so (core/fx.Display). An amount of
    a note priced in yuan (currency 'CNY') shows its yuan, with 'about … dong' in brackets (core/fx.native_text)."""
    return fx.native_text(value, currency or "", rate, i18n.language(), approx)


def money_item(value, currency: str = "", rate=None, approx: bool = True) -> SortItem:
    """An amount (₫ or ¥ as the switch says); an unknown price shows '—' and sorts first (by its VND value)."""
    key = fx.sort_value(None, value, (value or 0) * (rate or 0)) if currency == "CNY" and value is not None else value
    return right_item(show_money(value, currency, rate, approx), key)


def show_both(vnd, cny, approx=None, brackets: bool = True) -> str:
    """A sum over notes in dong and notes in yuan: the two are shown side by side, never added (core/fx.both_text)."""
    return fx.both_text(vnd, cny, approx, i18n.language(), brackets)


def both_item(vnd, cny, approx=None) -> SortItem:
    return right_item(show_both(vnd, cny, approx), fx.sort_value(vnd, cny, approx))


def money_text(m) -> str:
    """'Doanh thu 12.000.000 = tiền hàng … + phí khác …' for a stats.Money (fees unknown when products are
    filtered: fees belong to no product)."""
    total = show_both(m.total, m.total_cny, m.approx)
    if m.fees is None:
        text = t("stats.money_goods", goods=total, orders=m.orders)
    else:
        text = t("stats.money", total=total, goods=show_both(m.goods, m.goods_cny, brackets=False),
                 fees=show_both(m.fees, m.fees_cny, brackets=False), orders=m.orders)
    if m.returned or m.returned_cny:
        text += t("money.returned", returned=show_both(m.returned, m.returned_cny, brackets=False))
    if m.unpriced:
        text += " · " + t("stats.unpriced", count=m.unpriced)
    return text


def date_item(iso: str | None) -> SortItem:
    return SortItem(fmt_date(iso), iso or "")


def text_item(value) -> QTableWidgetItem:
    return QTableWidgetItem("" if value is None else str(value))


MAX_COLUMN_WIDTH = 520  # long product names: wider columns; the user can still drag any column wider


def fit_window(widget: QWidget, width: int, height: int) -> None:
    """resize() that never makes a window larger than the screen (the UI may be scaled up, e.g. 120%)."""
    screen = widget.screen() or QApplication.primaryScreen()
    if screen is not None:
        avail = screen.availableGeometry()
        width, height = min(width, int(avail.width() * 0.96)), min(height, int(avail.height() * 0.92))
    widget.resize(width, height)


class PageWindow(QDialog):
    """A screen shown in its own (non-modal) window instead of the navigation list."""

    def __init__(self, page, parent):
        super().__init__(parent)
        self.page = page
        self.setWindowTitle(page.title_text)
        self.setWindowFlag(Qt.WindowMaximizeButtonHint, True)
        fit_window(self, 1200, 760)
        QVBoxLayout(self).addWidget(page)


class _NumericCellDelegate(QStyledItemDelegate):
    """A cell editor restricted to digits/decimals, with the system input method switched off.

    On macOS a Vietnamese or Chinese input source can still treat a typed digit as composing text that
    is only resolved when Enter commits the cell, landing the same keystroke twice in a plain QLineEdit
    editor. There is no `active`/digits-only input method hint applied to a default item-view editor, so
    the OS has no reason to skip composition for it -- this delegate gives it one."""

    def createEditor(self, parent, option, index):
        editor = super().createEditor(parent, option, index)
        if isinstance(editor, QLineEdit):
            editor.setAttribute(Qt.WA_InputMethodEnabled, False)
            editor.setInputMethodHints(Qt.ImhFormattedNumbersOnly)
        return editor


def numeric_cell_delegate(table: QAbstractItemView, column: int) -> None:
    """Make one column's cell editor digits/decimal-only on `table` (a QTableWidget or a FrozenColumns
    pinned overlay -- apply to every view that can open its own editor for that column, they don't share
    delegates even when they share a model).

    Also marks the column so the view's own currentChanged() override (Table/FrozenColumns below) keeps
    WA_InputMethodEnabled off at the VIEW level whenever this column is the current cell -- not just on
    the cell editor. Qt turns the view's input-method attribute back on by itself whenever an editable
    cell becomes current, before any editor exists, so the first keystroke that both selects a numeric
    cell and types into it (the normal one-click-then-type flow, via the AnyKeyPressed edit trigger)
    still reaches a view with IME on and gets composed/doubled by macOS Telex -- the editor-level fix
    alone (createEditor() in _NumericCellDelegate) only protects keystrokes typed AFTER that first one."""
    table.setItemDelegateForColumn(column, _NumericCellDelegate(table))
    table.numeric_cols.add(column)


class Table(QTableWidget):
    """Every column can be dragged wider (or double-click its border to fit its contents).
    The 'stretch' column also takes the spare width when the window is wider than the columns."""

    def __init__(self, rows: int, columns: int, stretch: int | None):
        super().__init__(rows, columns)
        self.stretch = stretch
        self.natural = 0  # width of the stretch column before it took the spare width
        self._frozen: list["FrozenColumns"] = []  # populated by freeze_columns()
        self.numeric_cols: set[int] = set()  # populated by numeric_cell_delegate()

    def currentChanged(self, current, previous):
        super().currentChanged(current, previous)
        self.setAttribute(Qt.WA_InputMethodEnabled, current.column() not in self.numeric_cols)

    def scrollTo(self, index, hint=QAbstractItemView.EnsureVisible):
        """A cell of a column shown on a pinned pane is already in view: Qt would scroll sideways back to the real
        column as soon as its pinned name is clicked."""
        bar = self.horizontalScrollBar()
        at = bar.value()
        pinned = any(p.isVisible() and index.column() in p.columns for p in self._frozen)
        super().scrollTo(index, hint)
        if pinned:
            bar.setValue(at)

    def fill_spare(self) -> None:
        if self.stretch is None or self.stretch >= self.columnCount():
            return
        others = sum(self.columnWidth(c) for c in range(self.columnCount()) if c != self.stretch)
        self.natural = self.natural or self.columnWidth(self.stretch)
        self.setColumnWidth(self.stretch, max(self.natural, self.viewport().width() - others))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fill_spare()
        for frozen in self._frozen:
            frozen.place()


class FrozenColumns(QTableView):
    """Pins `columns` of `table` to its left or right edge, so they stay in view while the rest of `table`
    scrolls sideways. Hidden automatically whenever `table` is wide enough that nothing needs to scroll.

    This view shares `table`'s own model and selection model -- it shows the very same QTableWidgetItems,
    it never copies them -- so anything already wired to `table` (itemChanged, doubleClicked, fill_table,
    only_editable, row_id, sorting...) keeps working unchanged on both the pinned and the scrolling columns.

    `table`'s edit triggers must already exclude CurrentChanged (make_table()'s default does) before this
    is created: with it included, a click on a shared cell would open an editor on each view at once.

    `sticky=True` is for a pinned column that does NOT touch the table's own edge (e.g. a single column
    in the middle, like Tồn kho's Tồn): drawing it flush against the edge the whole time, as the plain
    (non-sticky) mode does, would permanently cover the real columns in front of it. Sticky mode instead
    behaves like a "position: sticky" table column -- invisible (the real cell shows through normally)
    until scrolling would carry it past the edge, then it snaps to the edge and stays there.
    Several sticky left columns line up side by side: `offset` gives the width of those pinned before this one.
    `active` False switches a pin off (the columns the user may pin or not on Tồn kho)."""

    MIN_SCROLLABLE = 120  # below this much leftover width, not even one narrow scrolling column (Kho tổng,
    # Văn phòng: ~70-80px each on real data) would be readable

    def __init__(self, table: Table, columns: list[int], side: str = "left", editable: bool = False,
                 sticky: bool = False):
        super().__init__(table)
        self.host, self.columns, self.side, self.sticky = table, columns, side, sticky
        self.active = True
        self.offset = lambda: 0  # sticky left only: width taken by the columns pinned before this one
        self._guard = False
        self.numeric_cols: set[int] = set()  # populated by numeric_cell_delegate()
        self.setModel(table.model())
        self.setSelectionModel(table.selectionModel())
        self.setSelectionBehavior(table.selectionBehavior())
        self.setSelectionMode(table.selectionMode())
        self.setAlternatingRowColors(table.alternatingRowColors())
        self.setWordWrap(table.wordWrap())
        # a pane of read-only columns never opens an editor: with Kiểm kê's AllEditTriggers each pane would open its
        # own on the shared current cell
        self.setEditTriggers(table.editTriggers() if editable else QAbstractItemView.NoEditTriggers)
        self.setFocusPolicy(Qt.StrongFocus if editable else Qt.NoFocus)
        self.verticalHeader().hide()
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setStyleSheet("QTableView { border: none; }")
        for c in range(table.columnCount()):
            self.setColumnHidden(c, c not in columns)
        self.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
        self.horizontalHeader().setSectionsClickable(True)
        self.horizontalHeader().setHighlightSections(False)
        table.verticalScrollBar().valueChanged.connect(self.verticalScrollBar().setValue)
        self.verticalScrollBar().valueChanged.connect(table.verticalScrollBar().setValue)
        table.horizontalHeader().sectionResized.connect(self._host_resized)
        self.horizontalHeader().sectionResized.connect(self._own_resized)
        self.horizontalHeader().sortIndicatorChanged.connect(self._sort_from_here)
        table.horizontalHeader().sortIndicatorChanged.connect(self._sort_from_host)
        table.horizontalScrollBar().rangeChanged.connect(lambda *_: self.place())
        if sticky:  # visibility depends on the current scroll position, not just whether scrolling is possible
            table.horizontalScrollBar().valueChanged.connect(lambda *_: self.place())
        self.doubleClicked.connect(table.doubleClicked)
        if editable:  # arrowing onto a pinned cell from the host must not leave its (hidden) editor open there
            self.selectionModel().currentChanged.connect(self._follow_focus)
        self.raise_()  # above the table's cells (viewport.stackUnder(self) would lift them over the panes made before)
        self.place()

    def _host_resized(self, col, _old, new) -> None:
        if col in self.columns and self.columnWidth(col) != new:
            self.setColumnWidth(col, new)
        self.place()

    def _own_resized(self, col, _old, new) -> None:
        if self.host.columnWidth(col) != new:
            self.host.setColumnWidth(col, new)  # _host_resized sees the same value already set: no loop
        self.place()

    def _sort_from_here(self, col, order) -> None:
        if self._guard or not self.host.isSortingEnabled():
            return
        self._guard = True
        try:
            self.host.sortByColumn(col, order)
        finally:
            self._guard = False

    def _sort_from_host(self, col, order) -> None:
        if self._guard:
            return
        self._guard = True
        try:
            self.horizontalHeader().setSortIndicator(col, order)
        finally:
            self._guard = False

    def _follow_focus(self, current, _previous) -> None:
        if self.isVisible() and current.column() in self.columns:
            self.setFocus(Qt.OtherFocusReason)

    def currentChanged(self, current, previous):
        super().currentChanged(current, previous)
        self.setAttribute(Qt.WA_InputMethodEnabled, current.column() not in self.numeric_cols)

    def keyPressEvent(self, event):
        """29/10/2026 (mục 9.13): the real bug behind the "digit doubles" report, found with a key/IME
        logger in the real packaged app, not with any Qt-level probe. On an AnyKeyPressed-triggered edit,
        QAbstractItemView.keyPressEvent() opens an editor, forwards the key into it, and then calls
        event.ignore() -- so Qt propagates that same key event to the parent widget. This view's parent IS
        the host `table` (see __init__, super().__init__(table)), which shares the same current index and
        edit triggers, so the host opens a SECOND, independent editor and processes the identical keystroke
        again -- landing "1" in each, which then merge into "11" once the first one commits. Accepting the
        event once an editor is open here stops it from reaching the host table at all."""
        super().keyPressEvent(event)
        if self.state() == QAbstractItemView.State.EditingState:
            event.accept()

    def place(self) -> None:
        """Hidden unless `table` actually needs to scroll sideways, or the pinned columns alone would leave
        less than MIN_SCROLLABLE for the rest of the table (long real names on a very narrow window: at that
        point even one scrolling column could no longer be seen, so plain scrolling serves better). In sticky
        mode, also hidden until the real column has actually scrolled past the edge it sticks to -- otherwise
        visible and positioned over its pinned columns, using the viewport's own geometry (not `table`'s
        outer size, which ignores its frame and scrollbars)."""
        vp = self.host.viewport()
        width = sum(self.host.columnWidth(c) for c in self.columns)
        before = self.offset() if self.side == "left" else 0
        if self.sticky:
            if self.side == "left":
                past_edge = self.host.columnViewportPosition(min(self.columns)) < before
            else:
                last = max(self.columns)
                past_edge = self.host.columnViewportPosition(last) + self.host.columnWidth(last) > vp.width()
            visible = past_edge and vp.width() - before - width >= self.MIN_SCROLLABLE
        else:
            visible = self.host.horizontalScrollBar().maximum() > 0 and vp.width() - width >= self.MIN_SCROLLABLE
        if not (visible and self.active):
            self.setVisible(False)
            return
        self.setVisible(True)
        height = vp.height() + self.host.horizontalHeader().height()
        x = vp.x() + before if self.side == "left" else vp.x() + vp.width() - width
        self.setGeometry(x, 0, width, height)
        # a pane that was hidden while the table scrolled down must show the same rows
        self.updateGeometries()
        self.verticalScrollBar().setValue(self.host.verticalScrollBar().value())


def freeze_columns(table: Table, columns: list[int], side: str = "left", editable: bool = False,
                    sticky: bool = False) -> FrozenColumns:
    """Pin `columns` of `table` (built by make_table()) to its left or right edge. Call once, right after
    the table is built and its edit triggers set. Visibility is left to place() (called in __init__ and on
    every resize/scroll-range change) -- never force .show() here, or a table too narrow to pin anything
    would have its overlay forced visible again, covering the columns it was supposed to leave scrollable.
    `sticky`: see FrozenColumns -- use it when `columns` does not include the table's own edge column."""
    # per-column scrolling (the default on Windows) would only ever line a column's left edge up at x=0,
    # under the overlay -- which column ends up inside the scrollable strip next to it would be down to
    # luck. Per-pixel scrolling lets any column be brought fully into view.
    table.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
    frozen = FrozenColumns(table, columns, side, editable, sticky)
    table._frozen.append(frozen)
    return frozen


class PinBar(QWidget):
    """'Ghim cột:' tick boxes of a table (Tồn kho, Kiểm kê; customer, 30/11/2026): the ticked columns stay on the left
    while the table is scrolled sideways, side by side in the table's order.

    columns: (key kept in config.json, column, label of the tick box, widest it may stay when pinned or None).
    always: columns that stick without a box (Tồn kho: Tồn). field: the Config attribute that remembers the ticks."""

    def __init__(self, ctx, table: Table, field: str, columns: list[tuple], always: tuple = ()):
        super().__init__()
        self.ctx, self.table, self.field, self.columns = ctx, table, field, columns
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        label = QLabel(t("stock.pin"))
        label.setToolTip(t("stock.pin_tip"))
        row.addWidget(label)
        chosen = getattr(ctx.cfg, field).split(",")
        self.boxes: dict[str, QCheckBox] = {}
        for key, _col, text, _cap in columns:
            box = self.boxes[key] = QCheckBox(t(text))
            box.setToolTip(t("stock.pin_tip"))
            box.setChecked(key in chosen)
            box.toggled.connect(self._changed)
            row.addWidget(box)
        row.addStretch()
        cols = sorted([c for _k, c, _t, _cap in columns] + list(always))
        self.panes = {col: freeze_columns(table, [col], side="left", sticky=True) for col in cols}
        for col, pane in self.panes.items():
            pane.offset = lambda col=col: sum(table.columnWidth(c) for c, p in self.panes.items()
                                              if c < col and p.active)
        self.apply()

    def apply(self) -> None:
        """Call again after the table is filled: the widths of the pinned columns follow the contents."""
        capped = False
        for key, col, _text, cap in self.columns:
            self.panes[col].active = self.boxes[key].isChecked()
            # a very long name pinned would leave no room for the numbers beside it
            if cap and self.panes[col].active and self.table.columnWidth(col) > cap:
                self.table.setColumnWidth(col, cap)
                capped = capped or col == self.table.stretch
        if capped:
            self.table.natural = 0  # the width to keep when the window is wide is now the capped one
        for pane in self.panes.values():
            pane.place()

    def _changed(self) -> None:
        setattr(self.ctx.cfg, self.field, ",".join(key for key, box in self.boxes.items() if box.isChecked()))
        try:
            self.ctx.cfg.save()
        except OSError:
            pass  # only a preference
        self.apply()


def make_table(headers: list[str], stretch: int | None = 1) -> QTableWidget:
    table = Table(0, len(headers), stretch)
    table.setHorizontalHeaderLabels(headers)
    table.setEditTriggers(QAbstractItemView.NoEditTriggers)
    table.setSelectionBehavior(QAbstractItemView.SelectRows)
    table.setSelectionMode(QAbstractItemView.SingleSelection)
    table.setAlternatingRowColors(True)
    table.verticalHeader().setVisible(False)
    table.setWordWrap(False)
    header = table.horizontalHeader()
    header.setSectionResizeMode(QHeaderView.Interactive)
    header.setHighlightSections(False)
    # Keep the order the query returns until the user clicks a column header.
    header.setSortIndicator(-1, Qt.AscendingOrder)
    return table


def enter_moves_down(dialog: QDialog, table: QTableWidget, event) -> bool:
    """For a dialog where many quantities are typed into a table: Enter goes to the next visible row (same
    column) and never presses the save button, which Qt would otherwise do (tester log 07/11/2026: Enter after a
    quantity opened "save?", and Enter again saved a half-typed form). Call from keyPressEvent; True = handled.
    Also make the dialog's buttons non-default (no_default_buttons)."""
    if event.key() not in (Qt.Key_Return, Qt.Key_Enter):
        return False
    r, c = table.currentRow(), table.currentColumn()
    for nxt in range(r + 1, table.rowCount()):
        if not table.isRowHidden(nxt):
            table.setCurrentCell(nxt, c)
            break
    event.accept()
    return True


def no_default_buttons(dialog: QDialog) -> None:
    for b in dialog.findChildren(QPushButton):
        b.setAutoDefault(False)
        b.setDefault(False)


def fill_table(table: QTableWidget, rows: list[list], ids: list | None = None, colors: list | None = None) -> None:
    """rows: list of cell lists; a cell is a QTableWidgetItem or a plain value."""
    sync_theme_colors()  # the user may switch light/dark while the app runs
    table.setSortingEnabled(False)
    table.setRowCount(len(rows))
    for r, row in enumerate(rows):
        for c, value in enumerate(row):
            item = value if isinstance(value, QTableWidgetItem) else text_item(value)
            if ids is not None and c == 0:
                item.setData(Qt.UserRole, ids[r])
            if colors and colors[r] is not None:
                item.setBackground(QBrush(colors[r]))
            if len(item.text()) > 20 and not item.toolTip():
                item.setToolTip(item.text())  # hover shows the whole name even in a narrow column
            table.setItem(r, c, item)
    table.setSortingEnabled(True)
    table.resizeColumnsToContents()
    for c in range(table.columnCount()):
        if table.columnWidth(c) > MAX_COLUMN_WIDTH:
            table.setColumnWidth(c, MAX_COLUMN_WIDTH)
    if isinstance(table, Table):
        table.natural = 0  # the width that fits the new contents
        table.fill_spare()


def only_editable(table: QTableWidget, columns) -> None:
    """After fill_table: cells of these columns can be typed into (double-click, or start typing), the
    others stay read-only."""
    table.setEditTriggers(QAbstractItemView.DoubleClicked | QAbstractItemView.EditKeyPressed
                          | QAbstractItemView.AnyKeyPressed)
    tip = t("note.edit_tip")
    read_only = {}  # flags -> the same without 'editable': combining Qt flags is slow, and nearly every cell has the same
    for r in range(table.rowCount()):
        for c in range(table.columnCount()):
            item = table.item(r, c)
            if item is None:
                continue
            flags = item.flags()
            if c in columns:
                item.setFlags(flags | Qt.ItemIsEditable)
                item.setToolTip(tip + ("\n" + item.text() if item.text() else ""))
            else:
                if flags not in read_only:
                    read_only[flags] = flags & ~Qt.ItemIsEditable
                item.setFlags(read_only[flags])


def save_stock_note(ctx: "AppContext", product_id: int, text: str, notify=True) -> bool:
    """The note kept with a product's stock (damaged, misprinted, expired boxes...). Shared by the Tồn kho and
    Kiểm kê pages; it is in the database, so it goes with the data package. Returns True when it changed."""
    from dibekho.core import catalog
    from dibekho.core.text import clean

    text = clean(text)
    row = ctx.conn.execute("SELECT code, stock_note FROM products WHERE id = ?", (product_id,)).fetchone()
    if row is None or row["stock_note"] == text:
        return False
    ctx.log_action("stock_note")
    with db.transaction(ctx.conn):
        catalog.update_product(ctx.conn, product_id, stock_note=text)
        db.log(ctx.conn, "stock_note", row["code"])
    if notify:
        ctx.notify()
    return True


def reread_whole_note(ctx: "AppContext", parent: QWidget, doc_id: int) -> bool:
    """Forget the learned names used by this delivery note and read only this note again from scratch (other
    notes keep what they recorded). Shared by the order detail window, Settings → 'Tên trên phiếu đã học'
    and the Đơn hàng list, so a wrong choice can be fixed from wherever the user happens to see the order."""
    if not ask(parent, t("doc.confirm_reread")):
        return False
    ctx.log_action("reread")
    try:
        deliveries.forget_order(ctx.conn, ctx.ws, doc_id)
        result = deliveries.scan(ctx.conn, ctx.ws)
    except Exception as exc:
        error(parent, str(exc))
        return False
    ctx.notify()
    info(parent, t("doc.reread_done") if result.imported else t("doc.reread_pending"))
    return True


def selected_id(table: QTableWidget):
    row = table.currentRow()
    if row < 0:
        return None
    item = table.item(row, 0)
    return item.data(Qt.UserRole) if item else None


def row_id(table: QTableWidget, row: int):
    item = table.item(row, 0)
    return item.data(Qt.UserRole) if item else None


# ---- misc ------------------------------------------------------------------

def open_path(path) -> None:
    QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))


def changes_text(found: list) -> str:
    """What an edit changes (core/changes.compare), for the question before saving it."""
    if not found:
        return t("changes.none")
    lines = [t("changes.title")]
    for c in found:
        if c.kind in ("added", "removed"):
            parts = [f"{what}: {new or old}" for what, old, new in c.fields]
            lines.append(t(f"changes.{c.kind}", name=c.name) + (" — " + ", ".join(parts) if parts else ""))
            continue
        parts = [f"{what}: {old or t('changes.empty')} → {new or t('changes.empty')}" for what, old, new in c.fields]
        lines += [f"• {c.name}: " + "; ".join(parts)] if c.name else [f"• {part}" for part in parts]
    return "\n".join(lines)


def title_label(text: str) -> QLabel:
    label = QLabel(text)
    font = label.font()
    font.setPointSize(font.pointSize() + 5)
    font.setBold(True)
    label.setFont(font)
    return label


def hint_label(text: str) -> QLabel:
    label = QLabel(text)
    label.setWordWrap(True)
    label.setStyleSheet(f"color: {theme_color('hint')};")
    return label


def _ask_long(parent: QWidget, text: str, title: str | None) -> bool:
    """Yes/No question with a long text: the text scrolls, the buttons stay visible (13-inch screens)."""
    dlg = QDialog(parent)
    dlg.setWindowTitle(title or t("app.name"))
    dlg.setWindowFlag(Qt.WindowMaximizeButtonHint, True)
    label = QLabel(text)
    label.setWordWrap(True)
    label.setTextInteractionFlags(Qt.TextSelectableByMouse)
    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setWidget(label)
    yes = QPushButton(t("btn.yes"))
    no = QPushButton(t("btn.no"))
    yes.setDefault(True)
    yes.clicked.connect(dlg.accept)
    no.clicked.connect(dlg.reject)
    buttons = QHBoxLayout()
    buttons.addStretch(1)
    buttons.addWidget(yes)
    buttons.addWidget(no)
    layout = QVBoxLayout(dlg)
    layout.addWidget(scroll, 1)
    layout.addLayout(buttons)
    fit_window(dlg, 720, 700)
    return dlg.exec() == QDialog.Accepted


def ask(parent: QWidget, text: str, title: str | None = None) -> bool:
    if text.count("\n") > 8 or len(text) > 600:
        answer = _ask_long(parent, text, title)
        activity.log("ask", f"{text} → {'yes' if answer else 'no'}")
        return answer
    box = QMessageBox(QMessageBox.Question, title or t("app.name"), text, parent=parent)
    yes = box.addButton(t("btn.yes"), QMessageBox.YesRole)
    box.addButton(t("btn.no"), QMessageBox.NoRole)
    box.exec()
    answer = box.clickedButton() is yes
    activity.log("ask", f"{text} → {'yes' if answer else 'no'}")
    return answer


def info(parent: QWidget, text: str) -> None:
    activity.log("info", text)
    QMessageBox.information(parent, t("app.name"), text)


def error(parent: QWidget, text: str) -> None:
    # called from except blocks all over the app: keep the traceback, the message box only shows str(exc)
    if sys.exc_info()[0] is not None:
        activity.log_exception("error", text)
    else:
        activity.log("error", text)
    QMessageBox.warning(parent, t("app.name"), text)

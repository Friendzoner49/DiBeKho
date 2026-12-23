"""Shared UI helpers: app context, inputs, windows, messages. Colours are in theme.py, values and their cells in
cells.py, tables in tables.py; all of them can be imported from here."""

import re
import sqlite3
import sys
import unicodedata
from datetime import date

from PySide6.QtCore import QEvent, QObject, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QValidator
from PySide6.QtWidgets import (
    QAbstractButton,
    QApplication,
    QComboBox,
    QDateEdit,
    QDialog,
    QDoubleSpinBox,
    QLabel,
    QMenu,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QHBoxLayout,
    QVBoxLayout,
    QWidget,
)

from dibekho import db
from dibekho.core import activity, deliveries
from dibekho.core.text import parse_number
from dibekho.core.workspace import Config, Workspace
from dibekho.i18n import t
from dibekho.ui.theme import (  # noqa: F401 (other modules import these from here)
    GREY,
    ORANGE,
    RED,
    YELLOW,
    _rounded_qss,
    apply_rounded_style,
    is_dark,
    sync_theme_colors,
    theme_color,
)
from dibekho.ui.cells import (  # noqa: F401 (other modules import these from here)
    SortItem,
    both_item,
    date_item,
    fmt_date,
    from_qdate,
    kind_text,
    money_item,
    money_text,
    num_item,
    right_item,
    show_both,
    show_money,
    status_text,
    text_item,
    to_qdate,
)
from dibekho.ui.tables import (  # noqa: F401 (other modules import these from here)
    FrozenColumns,
    MAX_COLUMN_WIDTH,
    PinBar,
    Table,
    enter_moves_down,
    fill_table,
    freeze_columns,
    make_table,
    no_default_buttons,
    numeric_cell_delegate,
    only_editable,
    row_id,
    selected_id,
)


class AppContext(QObject):
    """Holds the open database and notifies screens when data changes."""

    changed = Signal()

    def __init__(self, cfg: Config, ws: Workspace):
        super().__init__()
        self.cfg = cfg
        self.ws = ws
        self.conn: sqlite3.Connection = db.connect(ws.db_path)
        self.online_return_draft = None  # the same for goods sent back from an online order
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


def location_combo(selected=None, places=None) -> "NoWheelCombo":
    """places: what to offer (default all four; a shop delivery note passes the shop's three)."""
    from dibekho.core.stock import LOCATIONS, MAIN

    combo = NoWheelCombo()
    for loc in places or LOCATIONS:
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


# ---- form pieces ---------------------------------------------------------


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


# ---- windows and shared actions --------------------------------------------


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

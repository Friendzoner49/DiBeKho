"""'Kiểm kê': enter physical counts for Kho tổng, Văn phòng Hà Nội and Văn phòng Bắc Ninh side by side (customer,
04/12/2026: no 'Đếm ở' picker any more, the three places are scrolled through with the mouse); a cell left empty is not
counted, so each office still counts only its own goods. The app records the differences.
'Chuyển hàng…' moves goods from one place to another."""

import re
from datetime import date

from PySide6.QtCore import QEvent, Qt
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from dibekho import db
from dibekho.core import catalog, changes, queries
from dibekho.core.stock import (
    LOCATION_CODES,
    LOCATIONS,
    MAIN,
    OFFICE,
    Line,
    record_trial_use,
    stock_count,
    stock_levels,
    transfer,
)
from dibekho.core.text import clean, fmt_qty, matches_words, parse_number
from dibekho.i18n import t
from dibekho.ui.common import (
    date_edit,
    show_picked,
    SortItem,
    enter_moves_down,
    no_default_buttons,
    NoWheelSpin,
    PageWindow,
    PinBar,
    RED,
    YELLOW,
    ask,
    changes_text,
    error,
    fill_table,
    fit_window,
    freeze_columns,
    from_qdate,
    hint_label,
    info,
    location_combo,
    location_name,
    make_table,
    num_item,
    numeric_cell_delegate,
    save_stock_note,
)
from dibekho.ui.page import Page

# The two names, Quy cách, then for each place (Kho tổng, Hà Nội, Bắc Ninh) in app / counted / difference, then the
# stock note (customer, 04/12/2026: the three places at once, short column titles with the full text on hover; no Mã,
# Đơn vị or Loại/màu columns: they show on hover over either name, to leave the room to the numbers. 08/12/2026:
# Quy cách back as a column, to tell apart products of the same name; Nhóm hàng added to the hover text).
# The product id stays on column 0. Rows in code order until a column title is clicked (customer, 08/12/2026).
NAME_COL, ZH_COL, SPEC_COL = 0, 1, 2
FIRST_PLACE_COL = 3
PLACE_COLS = {loc: (FIRST_PLACE_COL + 3 * i, FIRST_PLACE_COL + 1 + 3 * i, FIRST_PLACE_COL + 2 + 3 * i)
              for i, loc in enumerate(LOCATIONS)}  # loc: (app, counted, diff)
APP_COL, COUNT_COL, DIFF_COL = PLACE_COLS[MAIN]
NOTE_COL = FIRST_PLACE_COL + 3 * len(LOCATIONS)
COUNT_COLS = {cols[1]: loc for loc, cols in PLACE_COLS.items()}  # counted column: its place
NUM_WIDTH = 72


def _parse(text: str):
    if not text.strip():
        return None
    return parse_number(text)


def _headers() -> list[tuple[str, str]]:
    """(short title, full text shown on hover) of every column."""
    cols = [(t("col.product"), t("col.product")), (t("col.name_zh"), t("col.name_zh")), (t("col.spec"), t("col.spec"))]
    for loc in LOCATIONS:
        place, short = location_name(loc), t(f"count.short_{LOCATION_CODES[loc]}")
        cols += [(f"{short}\n{t('count.h_app')}", t("count.in_app_at", place=place).replace("\n", " ")),
                 (f"{short}\n{t('count.h_counted')}", t("count.counted_at", place=place).replace("\n", " ")),
                 (f"{short}\n{t('count.h_diff')}", t("count.diff_at", place=place))]
    return cols + [(t("count.h_note"), t("col.stock_note"))]


def _details(p) -> str:
    """Hover text of the two names: Mã, Đơn vị, Loại/màu, Nhóm hàng (the columns the page does not show)."""
    return "\n".join(f"{t(key)}: {p[field]}" for key, field in
                     (("col.code", "code"), ("col.unit", "unit"), ("col.variant", "variant"),
                      ("col.category", "category"))
                     if p[field])


def code_key(code: str) -> list:
    """'SP9' before 'SP10': the digits compared as numbers."""
    return [(0, int(part), "") if part.isdigit() else (1, 0, part.casefold())
            for part in re.split(r"(\d+)", code or "") if part]


class CountPage(Page):
    def __init__(self, ctx, rescan):
        super().__init__(ctx, t("nav.count"), t("count.hint_4"))
        self.rescan = rescan
        bar = QHBoxLayout()
        bar.addWidget(QLabel(t("count.date")))
        self.date = date_edit(date.today())
        self.date.dateChanged.connect(self.refresh)
        bar.addWidget(self.date)
        bar.addWidget(QLabel(t("col.note")))
        self.note = QLineEdit()
        bar.addWidget(self.note, 1)
        move = QPushButton(t("transfer.button"))
        move.setToolTip(t("transfer.tip"))
        move.clicked.connect(self.open_transfer)
        bar.addWidget(move)
        trial = QPushButton(t("trial.button"))
        trial.setToolTip(t("trial.tip"))
        trial.clicked.connect(self.open_trial)
        bar.addWidget(trial)
        self.layout_.addLayout(bar)

        history = QHBoxLayout()
        # the search first on its own row, so the note box keeps its room on a small screen
        self.search = QLineEdit()
        self.search.setPlaceholderText(t("count.search"))
        self.search.setClearButtonEnabled(True)
        self.search.setMinimumWidth(260)
        self.search.textChanged.connect(self._filter)
        history.addWidget(self.search)
        history.addSpacing(16)
        transfers_btn = QPushButton(t("count.transfers_btn"))
        transfers_btn.clicked.connect(lambda: self.open_history("transfer"))
        trials_btn = QPushButton(t("count.trials_btn"))
        trials_btn.clicked.connect(lambda: self.open_history("trial"))
        counts_btn = QPushButton(t("count.counts_btn"))
        counts_btn.clicked.connect(lambda: self.open_history("stock_count"))
        history.addWidget(transfers_btn)
        history.addWidget(trials_btn)
        history.addWidget(counts_btn)
        history.addStretch()
        self.layout_.addLayout(history)
        self._history_windows: dict[str, PageWindow] = {}
        pin_at = self.layout_.count()  # the tick boxes go here once the table they pin exists

        headers = _headers()
        self.table = make_table([short for short, _full in headers], stretch=NAME_COL)
        self._set_header_tips()
        self.table.setEditTriggers(self.table.EditTrigger.AllEditTriggers)
        self.table.setSelectionBehavior(self.table.SelectionBehavior.SelectItems)
        self.table.itemChanged.connect(self._on_edit)
        for col in COUNT_COLS:
            numeric_cell_delegate(self.table, col)
        self.layout_.addWidget(self.table)
        # names kept in view while the table is scrolled sideways, as on Tồn kho
        self.pin_bar = PinBar(ctx, self.table, "pinned_count",
                              [("name", NAME_COL, "stock.pin_name", 260), ("zh", ZH_COL, "col.name_zh", 180)])
        self.pins, self.pin_boxes = self.pin_bar.panes, self.pin_bar.boxes
        self.layout_.insertWidget(pin_at, self.pin_bar)
        # a click on a title sorts by it (customer, 08/12/2026); sorted by hand, see _sort
        self._sorting = False
        header = self.table.horizontalHeader()
        header.setSectionsClickable(True)
        header.setSortIndicatorShown(True)
        header.sortIndicatorChanged.connect(self._sort)
        for col, pane in self.pins.items():
            pane.horizontalHeader().sectionClicked.connect(lambda _c, col=col: self._title_clicked(col))

        bottom = QHBoxLayout()
        self.summary = QLabel()
        bottom.addWidget(self.summary, 1)
        save = QPushButton(t("count.save"))
        save.clicked.connect(self.save)
        bottom.addWidget(save)
        self.layout_.addLayout(bottom)

    def hideEvent(self, event):
        super().hideEvent(event)
        if getattr(self, "_notes_changed", False):  # the other pages show the notes typed here
            self._notes_changed = False
            self.ctx.notify()

    def _set_header_tips(self):
        for c, (_short, full) in enumerate(_headers()):
            self.table.horizontalHeaderItem(c).setToolTip(full)

    def refresh(self):
        """The stock of the day picked at every place. Numbers typed and not saved are dropped (a new day)."""
        self.rescan(quiet=True)  # notes dated before the count must be in first
        on_hand = stock_levels(self.ctx.conn, as_of=from_qdate(self.date.date()), by_location=True)
        self.products = sorted(catalog.products(self.ctx.conn), key=lambda p: code_key(p["code"]))
        self.table.blockSignals(True)
        self._sorting = True  # back to code order: no title clicked
        self.table.horizontalHeader().setSortIndicator(-1, Qt.AscendingOrder)
        self._sorting = False
        rows = []
        for p in self.products:
            row = [p["name_vi"], p["name_zh"], p["spec"]]
            for loc in LOCATIONS:  # counted and difference sorted as numbers (key set as they are typed)
                row += [num_item(on_hand.get((p["id"], loc), 0)), SortItem("", None), SortItem("", None)]
            rows.append(row + [p["stock_note"]])
        fill_table(self.table, rows, ids=[p["id"] for p in self.products])
        tips = {p["id"]: _details(p) for p in self.products}
        for r in range(self.table.rowCount()):
            pid = self.table.item(r, 0).data(Qt.UserRole)
            for c in range(self.table.columnCount()):
                item = self.table.item(r, c)
                if c in COUNT_COLS:
                    item.setBackground(YELLOW)
                elif c == NOTE_COL:
                    item.setToolTip(t("note.edit_tip"))
                else:
                    item.setFlags(item.flags() & ~Qt.ItemIsEditable)
                    if c in (NAME_COL, ZH_COL):
                        item.setToolTip(tips[pid])
        self.table.setSortingEnabled(False)
        self.table.blockSignals(False)
        for cols in PLACE_COLS.values():  # narrow: the three places fit side by side, the titles are short
            for c in cols:
                self.table.setColumnWidth(c, NUM_WIDTH)
        self._filter()
        self.pin_bar.apply()
        self._update_summary()

    def _title_clicked(self, col: int) -> None:
        """A title of a pinned pane: sorts the table as its own title would (asc, then desc)."""
        header = self.table.horizontalHeader()
        order = Qt.DescendingOrder if header.sortIndicatorSection() == col \
            and header.sortIndicatorOrder() == Qt.AscendingOrder else Qt.AscendingOrder
        header.setSortIndicator(col, order)

    def _sort(self, col: int, order) -> None:
        """Sorted once when a title is clicked (customer, 08/12/2026), never again while counts are typed: with Qt's
        own sorting a row sorted by Đếm / Chênh lệch would move away under the number being typed."""
        if col < 0 or self._sorting:
            return
        self._sorting = True
        try:
            self.table.sortItems(col, order)
        finally:
            self._sorting = False
        self._filter()  # hidden rows go by place, not by product: hide them again

    def _by_id(self) -> dict:
        return {p["id"]: p for p in getattr(self, "products", [])}

    def _filter(self, *_):
        """Only the rows matching the search; the numbers typed in the others stay and are saved too."""
        needle = self.search.text().strip()
        by_id = self._by_id()
        views = [self.table] + list(self.table._frozen)
        for r in range(self.table.rowCount()):
            p = by_id.get(self.table.item(r, 0).data(Qt.UserRole))
            hay = f"{p['code']} {p['name_vi']} {p['name_zh']} {p['spec']} {p['variant']}" if p else ""
            hidden = bool(needle) and not matches_words(needle, hay)
            for view in views:
                view.setRowHidden(r, hidden)

    def _on_edit(self, item: QTableWidgetItem):
        if item.column() == NOTE_COL:
            # saved at once, like on Tồn kho; no refresh, so the counts typed so far stay
            save_stock_note(self.ctx, self.table.item(item.row(), 0).data(Qt.UserRole), item.text(), notify=False)
            self._notes_changed = True
            return
        loc = COUNT_COLS.get(item.column())
        if loc is None:
            return
        app_col, count_col, diff_col = PLACE_COLS[loc]
        self.table.blockSignals(True)
        try:
            _parse(item.text())
        except ValueError:
            item.setText("")
        r = item.row()
        counted = _parse(self.table.item(r, count_col).text())
        diff = 0.0 if counted is None else counted - self.table.item(r, app_col).key
        diff_item = self.table.item(r, diff_col)
        self.table.item(r, count_col).key = counted
        diff_item.key = None if counted is None else diff
        if counted is None:
            diff_item.setText("")
            diff_item.setBackground(Qt.transparent)
        else:
            diff_item.setText(("+" if diff > 0 else "") + fmt_qty(diff))
            diff_item.setBackground(RED if abs(diff) > 1e-9 else Qt.transparent)
        self.table.blockSignals(False)
        self._update_summary()

    def _counted(self) -> dict[tuple[int, int], float]:
        """{(product_id, location_id): counted}, every row (also those the search hides); an empty cell is not
        counted: that place keeps its stock."""
        result = {}
        for r in range(self.table.rowCount()):
            pid = self.table.item(r, 0).data(Qt.UserRole)
            for col, loc in COUNT_COLS.items():
                try:
                    value = _parse(self.table.item(r, col).text())
                except ValueError:
                    continue
                if value is not None:
                    result[(pid, loc)] = value
        return result

    def _update_summary(self):
        products = {pid for pid, _ in self._counted()}
        self.summary.setText(t("count.summary", counted=len(products), total=self.table.rowCount()))

    def save(self):
        counted = self._counted()
        if not counted:
            error(self, t("count.nothing"))
            return
        d = from_qdate(self.date.date())
        lines = "\n".join(t("count.confirm_line", place=location_name(loc),
                             count=sum(1 for _pid, at in counted if at == loc))
                          for loc in LOCATIONS if any(at == loc for _pid, at in counted))
        if not ask(self, t("count.confirm_places", date=d.strftime("%d/%m/%Y"), lines=lines)):
            return
        self.ctx.log_action("stock_count")
        with db.transaction(self.ctx.conn):
            stock_count(self.ctx.conn, d, counted, self.note.text().strip())
        self.note.clear()
        self.ctx.notify()
        info(self, t("count.saved"))

    def open_transfer(self):
        open_transfer_dialog(self.ctx, self)

    def open_trial(self):
        open_trial_dialog(self.ctx, self)

    def open_history(self, kind: str) -> None:
        from dibekho.ui.orders_page import OrdersPage

        win = self._history_windows.get(kind)
        if win is None:
            win = self._history_windows[kind] = PageWindow(OrdersPage(self.ctx, fixed_kind=kind), self)
        win.show()
        win.raise_()
        win.activateWindow()


T_PRODUCT, T_SPEC, T_UNIT, T_HAVE, T_QTY, T_REMOVE = range(6)
TRANSFER_START_ROWS = 3


def open_transfer_dialog(ctx, parent, doc_id: int | None = None) -> bool:
    accepted = TransferDialog(ctx, parent, doc_id).exec() == QDialog.Accepted
    if accepted:
        ctx.notify()
    return accepted


class _TransferRow:
    def __init__(self):
        self.product_id: int | None = None
        self.button = QPushButton()
        self.spec, self.unit, self.have = QLabel(), QLabel(), QLabel()
        self.qty = NoWheelSpin()
        self.qty.setRange(0, 1e7)
        self.qty.setDecimals(2)
        self.qty.setSpecialValueText(" ")  # 0 shows empty: nothing typed yet
        self.qty.setStyleSheet(f"QDoubleSpinBox {{ background: {YELLOW.name()}; }}")
        self.remove = QPushButton("✕")
        self.remove.setToolTip(t("receipt_form.remove_row"))


class TransferDialog(QDialog):
    """Goods moved between Kho tổng and Văn phòng: the total stock stays the same. A line per product, picked with
    the search window as on Phiếu xuất kho (customer's request 30/11/2026; it was the whole catalog with a quantity
    column before).
    doc_id: edit an existing active transfer instead of recording a new one (the old one is marked
    'replaced', the new one keeps its code)."""

    def __init__(self, ctx, parent=None, doc_id: int | None = None):
        super().__init__(parent)
        self.ctx = ctx
        self.doc_id = doc_id
        self.setWindowTitle(t("transfer.title_edit") if doc_id else t("transfer.title"))
        fit_window(self, 1100, 650)
        self.old = None  # (head, lines) of the transfer being edited, as they were: what the edit is compared with
        lay = QVBoxLayout(self)
        lay.addWidget(hint_label(t("transfer.hint_4")))

        self.levels = stock_levels(ctx.conn, by_location=True)
        self.products = {p["id"]: p for p in catalog.products(ctx.conn)}
        head, old_lines = None, []
        if doc_id:
            self.old = head, old_lines = queries.document(ctx.conn, doc_id)
            # as if this transfer had not happened yet, so editing its own quantities never looks short
            for ln in old_lines:
                pid = ln["product_id"]
                self.levels[(pid, head["location_id"])] = self.levels.get((pid, head["location_id"]), 0) + ln["qty"]
                self.levels[(pid, head["to_location_id"])] = \
                    self.levels.get((pid, head["to_location_id"]), 0) - ln["qty"]
                if pid not in self.products:  # since set to Ngừng dùng: still shows, to be edited
                    self.products[pid] = ctx.conn.execute("SELECT * FROM products WHERE id = ?", (pid,)).fetchone()

        form = QFormLayout()
        self.date = date_edit(date.fromisoformat(head["doc_date"]) if head else date.today())
        form.addRow(t("transfer.date") + ":", self.date)
        # built with the right place already selected (not set afterwards): setCurrentIndex() on a combo
        # whose signal is already connected would fire _sync() before self.table exists
        self.from_loc = location_combo(head["location_id"] if head else MAIN)
        self.to_loc = location_combo(head["to_location_id"] if head else OFFICE)
        self.from_loc.currentIndexChanged.connect(lambda _: self._sync(self.from_loc, self.to_loc))
        self.to_loc.currentIndexChanged.connect(lambda _: self._sync(self.to_loc, self.from_loc))
        form.addRow(t("transfer.from") + ":", self.from_loc)
        form.addRow(t("transfer.to") + ":", self.to_loc)
        self.note = QLineEdit()
        self.note.setText(head["note"] or "" if head else "")
        form.addRow(t("col.note") + ":", self.note)
        lay.addLayout(form)

        self.rows: list[_TransferRow] = []
        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels([t("col.product"), t("col.spec"), t("col.unit"),
                                              t("transfer.available"), t("transfer.qty"), ""])
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.Interactive)
        header.setSectionResizeMode(T_PRODUCT, QHeaderView.Stretch)
        header.setDefaultAlignment(Qt.AlignCenter | Qt.TextWordWrap)
        header.setMinimumHeight(header.fontMetrics().height() * 2 + 12)
        for col, width in ((T_SPEC, 130), (T_UNIT, 80), (T_HAVE, 150), (T_QTY, 130), (T_REMOVE, 44)):
            self.table.setColumnWidth(col, width)
        self.table.verticalHeader().setDefaultSectionSize(40)
        lay.addWidget(self.table)
        add = QPushButton(t("receipt_form.add_row"))
        add.clicked.connect(lambda: self.add_row())
        add_row = QHBoxLayout()
        add_row.addWidget(add)
        add_row.addStretch()
        lay.addLayout(add_row)

        box = QDialogButtonBox()
        box.addButton(t("transfer.save"), QDialogButtonBox.AcceptRole)
        box.addButton(t("btn.cancel"), QDialogButtonBox.RejectRole)
        box.accepted.connect(self.save)
        box.rejected.connect(self.reject)
        lay.addWidget(box)
        for ln in old_lines:
            row = self.add_row()
            row.product_id = ln["product_id"]
            if round(ln["qty"], 2) != ln["qty"]:  # never round a quantity saved earlier
                row.qty.setDecimals(6)
            row.qty.setValue(ln["qty"])
            self._show_row(row)
        for _ in range(1 if old_lines else TRANSFER_START_ROWS):
            self.add_row()
        no_default_buttons(self)  # Enter never saves (keyPressEvent, eventFilter)

    # ---- rows ------------------------------------------------------------------------------------------------

    def add_row(self) -> _TransferRow:
        row = _TransferRow()
        r = self.table.rowCount()
        self.table.insertRow(r)
        for col, widget in ((T_PRODUCT, row.button), (T_SPEC, row.spec), (T_UNIT, row.unit), (T_HAVE, row.have),
                            (T_QTY, row.qty), (T_REMOVE, row.remove)):
            self.table.setCellWidget(r, col, widget)
        for b in (row.button, row.remove):
            b.setAutoDefault(False)
        row.button.clicked.connect(lambda: self._pick(row))
        row.remove.clicked.connect(lambda: self._remove(row))
        row.qty.valueChanged.connect(lambda _: self._show_stock())
        row.qty.installEventFilter(self)
        row.qty.lineEdit().installEventFilter(self)
        self.rows.append(row)
        self._show_row(row)
        return row

    def _label(self, row: _TransferRow) -> str:
        p = self.products.get(row.product_id) if row.product_id else None
        return catalog.long_label(p) if p else ""

    def _show_row(self, row: _TransferRow):
        text = self._label(row)
        show_picked(row.button, text)
        p = self.products.get(row.product_id) if row.product_id else None
        row.spec.setText(p["spec"] if p else "")
        row.unit.setText(p["unit"] if p else "")
        self._show_stock()

    def _show_stock(self):
        """'Đang có' at the place taken from; red when the quantity is more than it has."""
        src = self.from_loc.currentData()
        for row in self.rows:
            have = self.levels.get((row.product_id, src), 0.0) if row.product_id else None
            row.have.setText("" if have is None else fmt_qty(have))
            over = have is not None and row.qty.value() > have + 1e-9
            row.have.setStyleSheet(f"color: {RED.name()};" if over else "")

    def _pick(self, row: _TransferRow):
        from dibekho.ui.pending_page import ProductPicker

        product_id = ProductPicker(self.ctx, self).choose()
        if not product_id:
            return
        if product_id not in self.products:
            p = self.ctx.conn.execute("SELECT * FROM products WHERE id = ?", (product_id,)).fetchone()
            if p is None:
                return
            self.products[product_id] = p
        other = next((r for r in self.rows if r is not row and r.product_id == product_id), None)
        if other is not None:  # one line per product: go to the row that has it
            info(self, t("receipt_form.already_on_row", product=self._label(other), row=self.rows.index(other) + 1))
            other.qty.setFocus()
            other.qty.selectAll()
            return
        row.product_id = product_id
        self._show_row(row)
        if row is self.rows[-1]:
            self.add_row()
        row.qty.setFocus()
        row.qty.selectAll()

    def _remove(self, row: _TransferRow):
        if row.product_id and row.qty.value() > 0 \
                and not ask(self, t("receipt_form.confirm_remove", product=self._label(row))):
            return
        i = self.rows.index(row)
        self.rows.pop(i)
        self.table.removeRow(i)

    def eventFilter(self, obj, event):
        """Enter in a quantity box takes the number and goes on; it never reaches the buttons."""
        if event.type() == QEvent.KeyPress and event.key() in (Qt.Key_Return, Qt.Key_Enter):
            box = obj if isinstance(obj, NoWheelSpin) else obj.parent()
            if isinstance(box, NoWheelSpin):
                box.interpretText()
                box.focusNextChild()
            return True
        return super().eventFilter(obj, event)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Return, Qt.Key_Enter):
            event.accept()
            return
        super().keyPressEvent(event)

    def _sync(self, changed, other):
        """The two places are always different."""
        if changed.currentData() == other.currentData():
            other.blockSignals(True)
            other.setCurrentIndex(max(other.findData(next(x for x in LOCATIONS if x != changed.currentData())), 0))
            other.blockSignals(False)
        self._show_stock()

    # ---- save ------------------------------------------------------------------------------------------------

    def _changes(self, typed: dict[int, float], src: int, dst: int) -> list:
        head, lines = self.old

        def heading(day, a, b, note):
            return [(t("transfer.date"), day.strftime("%d/%m/%Y")), (t("transfer.from"), location_name(a)),
                    (t("transfer.to"), location_name(b)), (t("col.note"), clean(note))]

        def item(pid, qty):
            return changes.Item(pid, catalog.long_label(self.products[pid]), [(t("col.qty"), fmt_qty(qty))])

        return changes.compare(
            heading(date.fromisoformat(head["doc_date"]), head["location_id"], head["to_location_id"], head["note"]),
            heading(from_qdate(self.date.date()), src, dst, self.note.text()),
            [item(ln["product_id"], ln["qty"]) for ln in lines], [item(pid, q) for pid, q in typed.items()])

    def _typed(self) -> dict[int, float]:
        for row in self.rows:
            row.qty.interpretText()
        return {row.product_id: row.qty.value() for row in self.rows if row.product_id and row.qty.value() > 0}

    def save(self):
        typed = self._typed()
        # a row half filled in is said, never dropped without a word
        if any(row.product_id is None and row.qty.value() > 0 for row in self.rows):
            error(self, t("transfer.need_product"))
            return
        missing = [self._label(row) for row in self.rows if row.product_id and row.qty.value() <= 0]
        if missing:
            error(self, t("transfer.need_qty", names=", ".join(missing)))
            return
        if not typed:
            error(self, t("transfer.nothing"))
            return
        src, dst = self.from_loc.currentData(), self.to_loc.currentData()
        names = self.products
        lines = "\n".join(f"• {catalog.long_label(names[pid])}: {fmt_qty(q)} {names[pid]['unit']}".rstrip()
                          for pid, q in typed.items())
        short = [catalog.long_label(names[pid]) for pid, q in typed.items() if q > self.levels.get((pid, src), 0) + 1e-9]
        text = t("transfer.confirm", src=location_name(src), dst=location_name(dst), lines=lines)
        if short:
            text += "\n\n" + t("transfer.confirm_short", place=location_name(src), names=", ".join(short))
        if self.old:  # first what the edit changes, then the whole transfer
            text = changes_text(self._changes(typed, src, dst)) + "\n\n" + t("changes.after") + "\n" + text
        if not ask(self, text):
            return
        self.ctx.log_action("transfer_edit" if self.doc_id else "transfer")
        with db.transaction(self.ctx.conn):
            transfer(self.ctx.conn, from_qdate(self.date.date()), src, dst,
                     [Line(pid, q) for pid, q in typed.items()], self.note.text().strip(), replaces=self.doc_id)
        info(self, t("transfer.saved"))
        self.accept()


TRIAL_CODE, TRIAL_NAME, TRIAL_ZH, TRIAL_SPEC, TRIAL_VARIANT, TRIAL_UNIT, TRIAL_CATEGORY, TRIAL_AVAILABLE, \
    TRIAL_QTY = range(9)


def open_trial_dialog(ctx, parent) -> bool:
    accepted = TrialUseDialog(ctx, parent).exec() == QDialog.Accepted
    if accepted:
        ctx.notify()
    return accepted


class TrialUseDialog(QDialog):
    """Goods taken out of stock for internal trial/testing use (no customer): replaces the sham delivery
    notes staff used to make to self-deduct stock for this. A mistake is fixed with Huỷ phiếu + Hoàn tác,
    like a stock count -- there is no edit for this kind."""

    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self.setWindowTitle(t("trial.title"))
        fit_window(self, 1000, 600)
        lay = QVBoxLayout(self)
        lay.addWidget(hint_label(t("trial.hint")))

        self.levels = stock_levels(ctx.conn, by_location=True)

        form = QFormLayout()
        self.date = date_edit(date.today())
        form.addRow(t("trial.date") + ":", self.date)
        self.location = location_combo(MAIN)
        self.location.currentIndexChanged.connect(self._fill)
        form.addRow(t("trial.location") + ":", self.location)
        self.note = QLineEdit()
        form.addRow(t("col.note") + ":", self.note)
        lay.addLayout(form)

        self.products = catalog.products(ctx.conn)
        self.table = make_table([t("col.code"), t("col.product"), t("col.name_zh"), t("col.spec"),
                                 t("col.variant"), t("col.unit"), t("col.category"), t("trial.available"),
                                 t("trial.qty")], stretch=TRIAL_NAME)
        self.table.setEditTriggers(self.table.EditTrigger.DoubleClicked | self.table.EditTrigger.EditKeyPressed
                                   | self.table.EditTrigger.AnyKeyPressed)
        self.table.setSelectionBehavior(self.table.SelectionBehavior.SelectItems)
        lay.addWidget(self.table)
        self._fill()
        self.frozen = freeze_columns(self.table, [TRIAL_AVAILABLE, TRIAL_QTY], side="right", editable=True)
        numeric_cell_delegate(self.table, TRIAL_QTY)
        numeric_cell_delegate(self.frozen, TRIAL_QTY)
        box = QDialogButtonBox()
        box.addButton(t("trial.save"), QDialogButtonBox.AcceptRole)
        box.addButton(t("btn.cancel"), QDialogButtonBox.RejectRole)
        box.accepted.connect(self.save)
        box.rejected.connect(self.reject)
        lay.addWidget(box)
        no_default_buttons(self)  # Enter moves down the quantities (keyPressEvent), it never saves

    def keyPressEvent(self, event):
        if not enter_moves_down(self, self.table, event):
            super().keyPressEvent(event)

    def _fill(self):
        typed = self._typed() if self.table.rowCount() else {}
        loc = self.location.currentData()
        fill_table(self.table, [[p["code"], p["name_vi"], p["name_zh"], p["spec"], p["variant"], p["unit"],
                                 p["category"], num_item(self.levels.get((p["id"], loc), 0)),
                                 fmt_qty(typed[p["id"]]) if p["id"] in typed else ""] for p in self.products],
                   ids=[p["id"] for p in self.products])
        for r in range(self.table.rowCount()):
            for c in range(self.table.columnCount()):
                item = self.table.item(r, c)
                if c == TRIAL_QTY:
                    item.setBackground(YELLOW)
                else:
                    item.setFlags(item.flags() & ~Qt.ItemIsEditable)
        # capped: both are pinned (freeze_columns), and the long header label must not widen them
        for col in (TRIAL_AVAILABLE, TRIAL_QTY):
            self.table.setColumnWidth(col, min(self.table.columnWidth(col), 110))
        self.table.setSortingEnabled(False)

    def _typed(self) -> dict[int, float]:
        result = {}
        for r in range(self.table.rowCount()):
            try:
                value = _parse(self.table.item(r, TRIAL_QTY).text())
            except ValueError:
                value = None
            if value:
                result[self.table.item(r, 0).data(Qt.UserRole)] = value
        return result

    def save(self):
        typed = self._typed()
        if not typed or any(q < 0 for q in typed.values()):
            error(self, t("trial.nothing"))
            return
        loc = self.location.currentData()
        names = {p["id"]: p for p in self.products}
        lines = "\n".join(f"• {catalog.long_label(names[pid])}: {fmt_qty(q)} {names[pid]['unit']}".rstrip()
                          for pid, q in typed.items())
        short = [catalog.long_label(names[pid]) for pid, q in typed.items() if q > self.levels.get((pid, loc), 0) + 1e-9]
        text = t("trial.confirm", place=location_name(loc), lines=lines)
        if short:
            text += "\n\n" + t("trial.confirm_short", place=location_name(loc), names=", ".join(short))
        if not ask(self, text):
            return
        self.ctx.log_action("trial_use")
        with db.transaction(self.ctx.conn):
            record_trial_use(self.ctx.conn, from_qdate(self.date.date()), loc,
                             [Line(pid, q) for pid, q in typed.items()], self.note.text().strip())
        info(self, t("trial.saved"))
        self.accept()

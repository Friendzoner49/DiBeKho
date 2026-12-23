"""'Phiếu xuất kho…': goods out to a customer, typed in the app instead of written in Excel.

The customer (picked from the list, or typed), the date, and the lines: each product says how many are taken from
Kho tổng and how many from Văn phòng (both may be filled), with the price (the customer's last one is filled in).
The same product may stand on several lines: another quantity, another price (user, 15/11/2026).
'Lưu phiếu' writes the Excel file (output/phieu-xuat/) and lowers the stock at once (core/issues.py).

While the ₫ | ¥ switch shows yuan, the note is a yuan note (user, 21/11/2026; before, the yuan typed were turned into
dong): the prices are typed in yuan and the file and the data keep them in yuan (currency CNY), with the rate the
window opened with only to show '≈ … ₫'. A note being edited keeps its own currency, whatever the switch shows.

A row may be '★ Mặt hàng mới' (customer, 15/11/2026): a product not in the catalog yet, made on save (core/issues.py),
its stock goes below zero until the goods come in (Hàng về).
"""

from datetime import date
from pathlib import Path

from PySide6.QtCore import QEvent, QStringListModel, Qt
from PySide6.QtWidgets import (
    QComboBox,
    QCompleter,
    QFileDialog,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMenu,
    QPushButton,
    QTableWidget,
    QVBoxLayout,
)

from dibekho import i18n
from dibekho.core import activity, catalog, changes, fx, issues
from dibekho.core.issues import IssueInput, IssueLineInput
from dibekho.core.stock import BAC_NINH, MAIN, OFFICE, ONLINE, stock_levels
from dibekho.core.text import clean, fmt_money, fmt_qty
from dibekho.i18n import t
from dibekho.ui.common import (
    date_edit,
    show_picked,
    RED,
    NoWheelCombo,
    NoWheelDate,
    NoWheelSpin,
    ask,
    changes_text,
    error,
    fit_window,
    from_qdate,
    hint_label,
    location_name,
    open_path,
    title_label,
    to_qdate,
)

(PRODUCT, SPEC, UNIT, HAVE_MAIN, QTY_MAIN, HAVE_OFFICE, QTY_OFFICE, HAVE_BN, QTY_BN, HAVE_ONLINE, QTY_ONLINE, PRICE,
 AMOUNT, NOTE, REMOVE) = range(15)  # an online order shows the Kho sàn pair only, a shop note the other three
# (place, its 'Đang có' column, its 'Lấy' column), in the order of the table
PLACE_COLS = ((MAIN, HAVE_MAIN, QTY_MAIN), (OFFICE, HAVE_OFFICE, QTY_OFFICE), (BAC_NINH, HAVE_BN, QTY_BN),
              (ONLINE, HAVE_ONLINE, QTY_ONLINE))
START_ROWS = 3


def _spin(maximum: float, width: int) -> NoWheelSpin:
    box = NoWheelSpin()
    box.setRange(0, maximum)
    box.setDecimals(2)
    box.setSpecialValueText(" ")  # 0 shows empty: nothing typed yet
    box.setMinimumWidth(width)
    return box


class _Row:
    def __init__(self):
        self.product_id: int | None = None
        self.new = None  # receipts.NewProduct: not in the catalog yet, made on save
        self.button = QPushButton()
        self.qty_main = _spin(1e7, 100)
        self.qty_office = _spin(1e7, 100)
        self.qty_bn = _spin(1e7, 100)
        self.qty_online = _spin(1e7, 100)
        self.price = _spin(1e12, 120)
        self.price_typed = False  # typed by the user: the app no longer fills it in
        self.keep_price = False  # a note being edited: the price on it stays until the product changes
        self.note = QLineEdit()
        self.remove = QPushButton("✕")
        self.remove.setToolTip(t("receipt_form.remove_row"))

    def boxes(self) -> dict[int, NoWheelSpin]:
        """place -> the box of how many are taken there"""
        return {MAIN: self.qty_main, OFFICE: self.qty_office, BAC_NINH: self.qty_bn, ONLINE: self.qty_online}

    def qty(self) -> float:
        return sum(box.value() for box in self.boxes().values())


class IssueForm(QDialog):
    def __init__(self, ctx, parent=None, edit_doc: int | None = None, draft: Path | None = None,
                 online: bool = False):
        """online: an online marketplace order (the customer is the marketplace, the goods come from Kho sàn). A note
        being edited says so itself."""
        super().__init__(parent)
        self.ctx = ctx
        self.saved_doc: int | None = None
        self.edit_doc = edit_doc  # a recorded note being corrected (same code), else a new one
        self.edit_code, self.old = "", None
        if edit_doc:
            self.edit_code, self.old = issues.load(ctx.conn, edit_doc)
        self.online = self.old.online if self.old else online
        # a draft order opened again (Xuất từ phiếu nháp…): its file, code and lines; nothing of it is recorded
        self.draft_path, self.draft_code, self.draft = draft, "", None
        if draft and not edit_doc:
            self.draft_code, self.draft = issues.load_draft(ctx.conn, draft)
        self.open_draft: Path | None = None  # another draft picked: open_issue_form opens it in a fresh form
        self.setWindowFlag(Qt.WindowMaximizeButtonHint, True)
        if self.online:
            title = t("online.edit_title", code=self.edit_code) if edit_doc else t("online.title")
        else:
            title = t("issue.edit_title", code=self.edit_code) if edit_doc \
                else t("issue.draft_title", code=self.draft_code) if self.draft else t("issue.title")
        self.setWindowTitle(title)
        fit_window(self, 1500, 760)
        self.products = {p["id"]: p for p in catalog.products(ctx.conn)}
        self.levels = stock_levels(ctx.conn, by_location=True)
        if self.old:  # the note being edited has already taken its goods: they are free again for the new version
            for ln in self.old.filled():
                for loc, qty in ln.by_place():
                    self.levels[(ln.product_id, loc)] = self.levels.get((ln.product_id, loc), 0.0) + qty
                self.products.setdefault(ln.product_id, ctx.conn.execute(
                    "SELECT * FROM products WHERE id = ?", (ln.product_id,)).fetchone())
        for ln in (self.draft.lines if self.draft else []):  # a product no longer in use still shows
            if ln.product_id and ln.product_id not in self.products:
                self.products[ln.product_id] = ctx.conn.execute("SELECT * FROM products WHERE id = ?",
                                                                (ln.product_id,)).fetchone()
        self.customers = issues.customer_choices(ctx.conn)
        self._filled_from = None  # the customer whose details are in the boxes under the name
        self.rows: list[_Row] = []
        # a yuan note: new while the switch shows yuan, or an edited note / a draft in yuan
        prefill = self.old or self.draft
        self.cny = (prefill.currency == "CNY") if prefill else fx.Display.in_cny()
        # dong for one yuan: only to show '≈ … ₫' (and to turn a last price of the other currency)
        self.vnd_per_cny = (self.old.fx_rate if self.old and self.old.currency == "CNY" and self.old.fx_rate else None) \
            or (fx.Display.rate.vnd_per_cny if fx.Display.rate else None)

        lay = QVBoxLayout(self)
        lay.addWidget(title_label(self.windowTitle()))
        if self.online:
            hint = t("online.edit_hint", code=self.edit_code) if edit_doc else t("online.form_hint")
        else:
            hint = t("issue.edit_hint", code=self.edit_code) if edit_doc \
                else t("issue.draft_hint", code=self.draft_code) if self.draft else t("issue.hint")
        lay.addWidget(hint_label(hint))
        if self.cny:
            lay.addWidget(hint_label(t("issue.cny_hint", rate=fmt_money(round(self.vnd_per_cny))
                                       if self.vnd_per_cny else "—")))
        form = QFormLayout()
        self.date = date_edit(date.today(), NoWheelDate)
        form.addRow(t("issue.date") + ":", self.date)
        self.customer = NoWheelCombo()
        self.customer.setEditable(True)
        self.customer.setInsertPolicy(QComboBox.NoInsert)  # a name typed is a new customer, not a new list entry
        self.customer.setMinimumWidth(520)
        self.phone, self.contact, self.address = QLineEdit(), QLineEdit(), QLineEdit()
        self.tax_code, self.email, self.ref_code = QLineEdit(), QLineEdit(), QLineEdit()
        if self.online:  # the marketplace instead of a customer, its order number instead of the customer's details
            self.customer.addItems(issues.platforms(ctx.conn))
            self.customer.setCurrentIndex(-1)
            self.customer.lineEdit().setPlaceholderText(t("online.platform_placeholder"))
            self.customer.currentTextChanged.connect(lambda _: [self._fill_price(row) for row in self.rows])
            form.addRow(t("online.platform") + ":", self.customer)
            form.addRow(t("online.ref") + ":", self.ref_code)
            # the company that bought, when the marketplace tells it (customer, 23/12/2026); all may stay empty
            self.company = QLineEdit()
            for key, box in (("online.company", self.company), ("issue.contact", self.contact),
                             ("issue.phone", self.phone), ("issue.address", self.address), ("col.email", self.email)):
                form.addRow(t(key) + ":", box)
        else:
            self._customer_box(form)
        lay.addLayout(form)

        lay.addWidget(QLabel(t("issue.step_lines")))
        self.table = QTableWidget(0, 15)
        places = []
        for loc, _, _ in PLACE_COLS:
            places += [t("issue.have", place=location_name(loc)), t("issue.take", place=location_name(loc))]
        self.table.setHorizontalHeaderLabels([
            t("col.product"), t("col.spec"), t("col.unit"), *places,
            t("issue.price_cny" if self.cny else "issue.price"),
            t("issue.amount_cny" if self.cny else "issue.amount"), t("col.note"), ""])
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(PRODUCT, QHeaderView.Stretch)
        header.setDefaultAlignment(Qt.AlignCenter | Qt.TextWordWrap)  # 'Lấy ở / Văn phòng / Bắc Ninh': three lines
        header.setMinimumHeight(header.fontMetrics().height() * 3 + 12)
        for col, width in ((SPEC, 100), (UNIT, 60), (HAVE_MAIN, 80), (QTY_MAIN, 100), (HAVE_OFFICE, 128),
                           (QTY_OFFICE, 128), (HAVE_BN, 128), (QTY_BN, 128), (HAVE_ONLINE, 128), (QTY_ONLINE, 128),
                           (PRICE, 120), (AMOUNT, 110), (NOTE, 130), (REMOVE, 44)):
            header.setSectionResizeMode(col, QHeaderView.Interactive)
            self.table.setColumnWidth(col, width)
        for loc, have_col, qty_col in PLACE_COLS:
            for col in (have_col, qty_col):
                self.table.setColumnHidden(col, (loc == ONLINE) != self.online)
        self.table.verticalHeader().setDefaultSectionSize(40)
        lay.addWidget(self.table)
        add = QPushButton(t("receipt_form.add_row"))
        add.clicked.connect(lambda: self.add_row())
        add_row = QHBoxLayout()
        add_row.addWidget(add)
        add_row.addStretch()
        self.summary = QLabel()
        add_row.addWidget(self.summary)
        lay.addLayout(add_row)

        buttons = QHBoxLayout()
        if not edit_doc and not self.online:  # draft orders (customer's request 21/11/2026): count in neither stock nor revenue
            self.from_draft_btn = QPushButton(t("issue.from_draft"))
            self.from_draft_btn.setToolTip(t("issue.from_draft_tip"))
            self.from_draft_btn.clicked.connect(self.pick_draft)
            self.draft_btn = QPushButton(t("issue.save_draft"))
            self.draft_btn.setToolTip(t("issue.save_draft_tip"))
            self.draft_btn.clicked.connect(self.save_draft)
            for b in (self.from_draft_btn, self.draft_btn):
                b.setAutoDefault(False)
                b.setDefault(False)
                buttons.addWidget(b)
        buttons.addStretch()
        cancel = QPushButton(t("btn.cancel"))
        cancel.clicked.connect(self.reject)
        self.save_btn = QPushButton(t("issue.save"))
        for b in (cancel, self.save_btn):  # Enter never saves (see keyPressEvent)
            b.setAutoDefault(False)
            b.setDefault(False)
        f = self.save_btn.font()
        f.setBold(True)
        self.save_btn.setFont(f)
        self.save_btn.clicked.connect(self.save)
        buttons.addWidget(cancel)
        buttons.addWidget(self.save_btn)
        lay.addLayout(buttons)
        if prefill:
            self._fill_from(prefill)
        else:
            for _ in range(START_ROWS):
                self.add_row()
        self._update_summary()

    def _customer_box(self, form: QFormLayout):
        """The customer of a shop note: picked from the list or typed, with the details under the name."""
        self.customer.addItem("", None)
        self._customer_labels = [issues.customer_label(c) for c in self.customers]
        for i, label in enumerate(self._customer_labels):
            self.customer.addItem(label, i)
        self.customer.lineEdit().setPlaceholderText(t("issue.customer_placeholder"))
        self.customer.currentIndexChanged.connect(lambda _: self._customer_picked())
        # the customers that fit what is being typed, offered under the box (user's request 24/11/2026)
        self._suggestions = QStringListModel([], self)
        completer = QCompleter(self._suggestions, self)
        completer.setCompletionMode(QCompleter.UnfilteredPopupCompletion)  # the list is filtered here, by core rule
        completer.setCaseSensitivity(Qt.CaseInsensitive)
        completer.activated[str].connect(self._suggestion_picked)
        self.customer.setCompleter(completer)
        self._customer_completer = completer
        self.customer.lineEdit().textEdited.connect(self._customer_typed)
        customer_row = QHBoxLayout()
        customer_row.addWidget(self.customer, 1)
        self.new_customer_btn = QPushButton(t("issue.new_customer"))
        self.new_customer_btn.setToolTip(t("issue.new_customer_tip"))
        self.new_customer_btn.setAutoDefault(False)
        self.new_customer_btn.clicked.connect(self.new_customer)
        customer_row.addWidget(self.new_customer_btn)
        form.addRow(t("issue.customer") + ":", customer_row)
        form.addRow(t("issue.phone") + ":", self.phone)
        form.addRow(t("issue.contact") + ":", self.contact)
        form.addRow(t("issue.address") + ":", self.address)
        form.addRow(t("col.tax_code") + ":", self.tax_code)
        form.addRow(t("col.email") + ":", self.email)

    def _fill_from(self, old: IssueInput):
        """Show the note being edited (or the draft): its date, customer and lines (prices as written, not looked up
        again)."""
        self.date.setDate(to_qdate(old.doc_date))
        self.customer.setCurrentIndex(0)
        self.customer.setEditText(old.platform or old.customer_name)
        self.ref_code.setText(old.ref_code)
        if self.online:
            self.company.setText(old.customer_name if old.platform else "")
        if not self.online or old.platform:  # a marketplace's own details are not the buyer's
            for box, value in ((self.phone, old.phone), (self.contact, old.contact), (self.address, old.address),
                               (self.tax_code, old.tax_code), (self.email, old.email)):
                box.setText(value)
        for ln in old.lines:
            row = self.add_row()
            row.product_id, row.new, row.keep_price = ln.product_id, ln.new, True
            row.qty_main.setValue(ln.qty_main)
            row.qty_office.setValue(ln.qty_office)
            row.qty_bn.setValue(ln.qty_bn)
            row.qty_online.setValue(ln.qty_online)
            row.note.setText(ln.note)
            row.price.blockSignals(True)
            row.price.setValue(ln.unit_price or 0)
            row.price.blockSignals(False)
            self._show_row(row)
        self.add_row()

    # ---- state -----------------------------------------------------------------------------------------------

    def data(self) -> IssueInput:
        name, platform = self.customer.currentText().split(" · ")[0].strip(), ""
        company = self.company.text().strip() if self.online else ""
        if company:  # the company is the customer, the marketplace goes beside it
            name, platform = (company, name) if name else ("", "")
        return IssueInput(
            from_qdate(self.date.date()), name, platform=platform,
            phone=self.phone.text(), contact=self.contact.text(), address=self.address.text(),
            tax_code=self.tax_code.text(), email=self.email.text(),
            lines=[IssueLineInput(r.product_id, r.qty_main.value(), r.qty_office.value(),
                                  self._price(r), r.note.text(), new=r.new, qty_bn=r.qty_bn.value(),
                                  qty_online=r.qty_online.value())
                   for r in self.rows],
            currency="CNY" if self.cny else "VND", fx_rate=self.vnd_per_cny if self.cny else None,
            online=self.online, ref_code=self.ref_code.text())

    def _price(self, row: _Row) -> float | None:
        """The row's price as typed and saved: dong, or yuan on a yuan note."""
        return row.price.value() or None

    def _money(self, amount: float) -> str:
        """An amount of this note: dong, or yuan on a yuan note."""
        return fx.cny_text(amount, i18n.language()) if self.cny else fmt_money(amount)

    def _customer_typed(self, text: str):
        """Every letter typed in the customer box: the customers that fit go under it (issues.suggest_customers,
        the rule of the search boxes: no accents needed, words in any order, the phone counts too)."""
        hits = [self._customer_labels[i] for i in issues.suggest_customers(self._customer_labels, text)]
        self._suggestions.setStringList(hits)
        if hits and text.strip():
            self._customer_completer.complete()
        else:
            self._customer_completer.popup().hide()
        # the name typed in full is that customer, without picking from the list (what the box's own completion
        # used to do before this list replaced it)
        i = issues.picked_customer(text, self._customer_labels)
        if i is not None:
            self._show_customer(self.customers[i])
            self._filled_from = self.customers[i]
        elif self._filled_from is not None:
            # typing on past that name ('Công ty A' -> 'Công ty AB'): its values go, what the user changed stays
            boxes = {"phone": self.phone.text(), "contact": self.contact.text(), "address": self.address.text(),
                     "tax_code": self.tax_code.text(), "email": self.email.text()}
            left = issues.unfilled(boxes, self._filled_from)
            for box, key in ((self.phone, "phone"), (self.contact, "contact"), (self.address, "address"),
                             (self.tax_code, "tax_code"), (self.email, "email")):
                box.setText(left[key])
            self._filled_from = None
        for row in self.rows:
            self._fill_price(row)

    def _suggestion_picked(self, label: str):
        """One of the names offered was chosen: the box takes it and the customer's details follow."""
        i = self.customer.findText(label)
        if i >= 0:
            self.customer.setCurrentIndex(i)
            # the same customer again (the box never left them): no index change, so nothing would be filled
            self._customer_picked()

    def _customer_picked(self):
        i = self.customer.currentData()
        if i is None or self.customer.itemText(self.customer.currentIndex()) != self.customer.currentText():
            return
        c = self.customers[i]
        self._show_customer(c)
        self._filled_from = c
        for row in self.rows:
            self._fill_price(row)

    def _show_customer(self, c):
        for box, key in ((self.phone, "phone"), (self.contact, "contact"), (self.address, "address"),
                         (self.tax_code, "tax_code"), (self.email, "email")):
            box.setText(c[key] or "")

    def new_customer(self):
        """'＋ Khách hàng mới…': every field of a customer not in the list yet; saved with the note (the note is read
        back like any delivery note, which adds the customer). One already in the list is picked instead."""
        from dibekho.ui.customer_form import CustomerInfoDialog

        values: dict = {}
        while True:
            dlg = CustomerInfoDialog(self, t("cust.new_title"), values, t("issue.new_customer_hint"))
            if dlg.exec() != QDialog.Accepted:
                return
            values = dlg.values()
            twin = (catalog.customer_owning_phone(self.ctx.conn, values["phone"])
                    or catalog.customer_named(self.ctx.conn, values["name"]))
            if twin is None:
                break
            if ask(self, t("issue.customer_exists", name=twin["name"])):
                i = next(n for n, c in enumerate(self.customers) if c["id"] == twin["id"])
                self.customer.setCurrentIndex(self.customer.findData(i))
                return
        self.customer.setCurrentIndex(0)
        self.customer.setEditText(values["name"])
        self._show_customer(values)
        for row in self.rows:
            self._fill_price(row)

    # ---- rows ------------------------------------------------------------------------------------------------

    def add_row(self) -> _Row:
        row = _Row()
        r = self.table.rowCount()
        self.table.insertRow(r)
        self.table.setCellWidget(r, PRODUCT, row.button)
        for loc, _, qty_col in PLACE_COLS:
            self.table.setCellWidget(r, qty_col, row.boxes()[loc])
        self.table.setCellWidget(r, PRICE, row.price)
        self.table.setCellWidget(r, NOTE, row.note)
        self.table.setCellWidget(r, REMOVE, row.remove)
        for col in (SPEC, UNIT, HAVE_MAIN, HAVE_OFFICE, HAVE_BN, HAVE_ONLINE, AMOUNT):
            self.table.setCellWidget(r, col, QLabel())
        row.button.clicked.connect(lambda: self._choose(row))
        row.remove.clicked.connect(lambda: self._remove(row))
        row.price.lineEdit().textEdited.connect(lambda _: setattr(row, "price_typed", True))
        for box in (*row.boxes().values(), row.price):
            box.valueChanged.connect(lambda _: self._show_row(row))
            box.installEventFilter(self)
            box.lineEdit().installEventFilter(self)
        self.rows.append(row)
        self._show_row(row)
        return row

    def _remove(self, row: _Row):
        if row.qty() > 0 and not ask(self, t("receipt_form.confirm_remove", product=self._label(row))):
            return
        i = self.rows.index(row)
        self.rows.pop(i)
        self.table.removeRow(i)
        self._update_summary()

    def _label(self, row: _Row) -> str:
        if row.new:
            return "★ " + row.new.label()
        p = self.products.get(row.product_id) if row.product_id else None
        return catalog.long_label(p) if p else ""

    def _show_row(self, row: _Row):
        i = self.rows.index(row)
        text = self._label(row)
        show_picked(row.button, text)
        p = self.products.get(row.product_id) if row.product_id else None
        self.table.cellWidget(i, SPEC).setText(row.new.spec if row.new else (p["spec"] if p else ""))
        self.table.cellWidget(i, UNIT).setText(row.new.unit if row.new else (p["unit"] if p else ""))
        price = self._price(row)
        amount = row.qty() * price if price else None
        self.table.cellWidget(i, AMOUNT).setText(self._money(amount) if amount else "")
        self._show_stock()
        self._update_summary()

    def _show_stock(self):
        """'Đang có' of every row; red when the rows of that product together take more than the place has."""
        asked: dict[tuple, float] = {}
        for r in self.rows:
            if r.product_id:
                for loc, box in r.boxes().items():
                    asked[(r.product_id, loc)] = asked.get((r.product_id, loc), 0.0) + box.value()
        for i, r in enumerate(self.rows):
            for loc, col, _ in PLACE_COLS:
                label = self.table.cellWidget(i, col)
                if label is None:
                    continue
                have = self.levels.get((r.product_id, loc), 0.0) if r.product_id in self.products else None
                if r.new:
                    have = 0.0  # a new product has nothing yet
                label.setText("" if have is None else fmt_qty(have))
                taken = r.boxes()[loc].value() if r.new else \
                    asked.get((r.product_id, loc), 0.0)
                over = have is not None and taken > have
                label.setStyleSheet(f"color: {RED.name()};" if over else "")

    def _fill_price(self, row: _Row):
        if row.price_typed or row.keep_price or not row.product_id:
            return
        data = self.data()
        price = issues.last_price(self.ctx.conn, data.platform or data.customer_name, row.product_id,
                                  "CNY" if self.cny else "VND", self.vnd_per_cny, self.online)
        row.price.blockSignals(True)
        row.price.setValue(price or 0)
        row.price.blockSignals(False)
        self._show_row(row)

    def _choose(self, row: _Row):
        """Pick a product of the catalog, or describe a new one (as in Hàng về)."""
        menu = QMenu(self)
        pick = menu.addAction(t("receipt_form.pick_existing"))
        new = menu.addAction(t("receipt_form.pick_new"))
        edit_new = menu.addAction(t("receipt_form.edit_new")) if row.new else None
        clear = menu.addAction(t("receipt_form.clear_row")) if (row.product_id or row.new) else None
        chosen = self._open_menu(menu, row)
        if chosen is None:
            return
        if chosen is pick:
            self._pick_existing(row)
        elif chosen in (new, edit_new):
            from dibekho.ui.receipt_form import NewProductDialog

            dlg = NewProductDialog(self.ctx, row.new, self)
            if dlg.exec() == QDialog.Accepted and dlg.result_product:
                self._set_new(row, dlg.result_product)
        elif chosen is clear:
            row.product_id, row.new, row.price_typed, row.keep_price = None, None, False, False
            row.price.setValue(0)
            self._show_row(row)

    def _open_menu(self, menu: QMenu, row: _Row):
        """The menu under the row's button; a method of its own so tests can answer it (patching QMenu.exec does
        not reach PySide once the method was looked up)."""
        return menu.exec(row.button.mapToGlobal(row.button.rect().bottomLeft()))

    def _set_new(self, row: _Row, new):
        row.product_id, row.new = None, new
        row.price_typed = row.keep_price = False
        row.price.setValue(0)
        self._show_row(row)
        self._after_pick(row)

    def _after_pick(self, row: _Row):
        if row is self.rows[-1]:
            self.add_row()
        box = row.qty_online if self.online else row.qty_main
        box.setFocus()
        box.selectAll()

    def _pick_existing(self, row: _Row):
        from dibekho.ui.pending_page import ProductPicker

        product_id = ProductPicker(self.ctx, self, self.data().customer_name).choose()
        if not product_id:
            return
        if product_id not in self.products:  # a product no longer in use: still allowed, shown like the others
            p = self.ctx.conn.execute("SELECT * FROM products WHERE id = ?", (product_id,)).fetchone()
            if p is None:
                return
            self.products[product_id] = p
        self._set_existing(row, product_id)
        self._after_pick(row)

    def _set_existing(self, row: _Row, product_id: int):
        if product_id != row.product_id or row.new:
            row.price_typed = row.keep_price = False
        row.product_id, row.new = product_id, None
        self._fill_price(row)
        self._show_row(row)

    def _update_summary(self):
        data = self.data()
        lines = data.filled()
        money = sum(ln.qty * ln.unit_price for ln in lines if ln.unit_price)
        self.summary.setText(t("issue.summary", lines=len(lines), qty=fmt_qty(sum(ln.qty for ln in lines)),
                               money=self._money(money)))

    # ---- save ------------------------------------------------------------------------------------------------

    def _confirm_text(self, data: IssueInput) -> str:
        lines = []
        for ln in data.filled():
            if ln.new:
                name, unit = "★ " + ln.new.label(), ln.new.unit
            else:
                p = self.products[ln.product_id]
                name, unit = catalog.long_label(p), p["unit"]
            parts = [f"{location_name(loc)} {fmt_qty(q)}" for loc, q in ln.by_place() if q]
            money = f" × {self._both(ln.unit_price)}" if ln.unit_price else ""
            lines.append(f"• {name}: {' + '.join(parts)} {unit}".rstrip() + money)
        total = sum(ln.qty * ln.unit_price for ln in data.filled() if ln.unit_price)
        key = "online" if self.online else "issue"
        text = t(f"{key}.confirm_edit" if self.edit_doc else f"{key}.confirm", code=self.edit_code,
                 date=data.doc_date.strftime("%d/%m/%Y"),
                 customer=f"{data.platform} · {t('online.company')}: {data.customer_name}" if data.platform else data.customer_name,
                 lines="\n".join(lines), money=self._both(total))
        if any(ln.new for ln in data.filled()):
            text += "\n\n" + t("issue.confirm_new")
        return text

    def _changes(self, data: IssueInput) -> list:
        def head(d: IssueInput):
            if self.online:
                return [(t("issue.date"), d.doc_date.strftime("%d/%m/%Y")), (t("online.platform"), clean(d.platform or d.customer_name)),
                        (t("online.company"), clean(d.customer_name) if d.platform else ""),
                        (t("online.ref"), clean(d.ref_code)), (t("issue.contact"), clean(d.contact)),
                        (t("issue.phone"), clean(d.phone)), (t("issue.address"), clean(d.address)),
                        (t("col.email"), clean(d.email))]
            return [(t("issue.date"), d.doc_date.strftime("%d/%m/%Y")), (t("issue.customer"), clean(d.customer_name)),
                    (t("issue.phone"), clean(d.phone)), (t("issue.contact"), clean(d.contact)),
                    (t("issue.address"), clean(d.address)), (t("col.tax_code"), clean(d.tax_code)),
                    (t("col.email"), clean(d.email))]

        def items(d: IssueInput):
            return [changes.Item(
                issues.new_key(ln.new) if ln.new else ln.product_id,
                "★ " + ln.new.label() if ln.new else catalog.long_label(self.products[ln.product_id]),
                [*((location_name(loc), fmt_qty(q) if q else "") for loc, q in ln.by_place()),
                 (t("col.unit_price"), self._money(ln.unit_price) if ln.unit_price else ""),
                 (t("col.note"), clean(ln.note))]) for ln in d.filled()]

        return changes.compare(head(self.old), head(data), items(self.old), items(data))

    def _both(self, amount: float) -> str:
        """Before saving the user sees what is written: dong, or the yuan of the note and about how many dong."""
        if not self.cny or not self.vnd_per_cny:
            return self._money(amount)
        return f"{self._money(amount)} ≈ {fmt_money(round(amount * self.vnd_per_cny))} ₫"

    def _refused(self, data: IssueInput) -> bool:
        """What is missing, said once (True: the note cannot be saved yet)."""
        found = issues.problems(self.ctx.conn, data)
        if found:
            texts = []
            for key, values in found:
                if "id" in values:
                    values = {"product": catalog.long_label(self.products[values["id"]])}
                texts.append("• " + t(key, **values))
            error(self, t("issue.cannot_save") + "\n\n" + "\n".join(dict.fromkeys(texts)))
        return bool(found)

    def save_draft(self):
        """Lưu nháp: the file only (NHÁP in the title), nothing recorded; the draft opened again keeps its code."""
        data = self.data()
        if self._refused(data):
            return
        activity.log("issue_draft", f"{len(data.filled())} mặt hàng")
        try:
            path = issues.save_draft(self.ctx.conn, self.ctx.ws, data, self.draft_path)
        except (ValueError, OSError) as exc:
            error(self, t("issue.draft_failed", error=str(exc)))
            return
        if ask(self, t("issue.draft_saved", path=str(path))):
            open_path(path)
        super().accept()  # saved: closing asks nothing

    def pick_draft(self):
        """Xuất từ phiếu nháp…: choose a draft file; it opens in a fresh form (open_issue_form)."""
        folder = issues.drafts_folder(self.ctx.ws)
        folder.mkdir(parents=True, exist_ok=True)
        name, _ = QFileDialog.getOpenFileName(self, t("issue.draft_pick"), str(folder), "Excel (*.xlsx)")
        if not name:
            return
        try:
            issues.load_draft(self.ctx.conn, Path(name))
        except ValueError as exc:
            error(self, t("issue.draft_bad", error=str(exc)))
            return
        if any(r.qty() > 0 for r in self.rows) and not ask(self, t("issue.draft_replace")):
            return
        activity.log("click", "issue_from_draft")
        self.open_draft = Path(name)
        super().reject()

    def save(self):
        data = self.data()
        if self._refused(data):
            return
        for ln, existing in issues.same_as_existing(self.ctx.conn, data):
            if ask(self, t("receipt_form.already_in_catalog", new=ln.new.label(), code=existing["code"],
                           product=catalog.long_label(existing))):
                self.products.setdefault(existing["id"], existing)
                for row in [r for r in self.rows if r.new is not None and issues.new_key(r.new) == issues.new_key(ln.new)]:
                    self._set_existing(row, existing["id"])
        data = self.data()
        short = issues.short_of(self.ctx.conn, data, self.old)
        if short:
            text = "\n".join(t("issue.short_line", product=catalog.long_label(self.products[pid]),
                               place=location_name(loc), asked=fmt_qty(asked), have=fmt_qty(have))
                             for pid, loc, asked, have in short)
            if not ask(self, t("issue.short", lines=text)):
                return
        if data.doc_date > date.today() and not ask(self, t("receipt_form.future_date")):
            return
        title = t("issue.confirm_edit_title" if self.edit_doc
                  else "online.confirm_title" if self.online else "issue.confirm_title")
        text = self._confirm_text(data)
        if self.old:  # first what the edit changes, then the whole note
            text = changes_text(self._changes(data)) + "\n\n" + t("changes.after") + "\n" + text
        if not ask(self, text, title):
            return
        activity.log("issue_edit" if self.edit_doc else "issue", f"{len(data.filled())} mặt hàng")
        self.ctx.log_action("issue_edit" if self.edit_doc else "issue_note")
        try:
            if self.edit_doc:
                doc, path = issues.edit(self.ctx.conn, self.ctx.ws, self.edit_doc, data)
            else:
                doc, path = issues.save(self.ctx.conn, self.ctx.ws, data)
        except Exception as exc:
            error(self, t("issue.failed", error=str(exc)))
            return
        self.saved_doc = doc
        if self.draft_path:  # the draft became this note: its file goes to da-chot/
            try:
                issues.close_draft(self.ctx.ws, self.draft_path)
            except OSError:
                pass  # still open in Excel: it stays, the note is saved anyway
        self.ctx.notify()
        code = self.ctx.conn.execute("SELECT code FROM documents WHERE id = ?", (doc,)).fetchone()[0]
        if ask(self, t("issue.saved_edit" if self.edit_doc else "issue.saved", code=code, path=str(path))):
            open_path(path)
        self.accept()

    def eventFilter(self, obj, event):
        """Enter in a number box takes the number and goes on; it never reaches the buttons."""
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

    def reject(self):
        if self.saved_doc is None and any(r.qty() > 0 for r in self.rows) and not ask(self, t("issue.confirm_close")):
            return
        super().reject()


def open_issue_form(ctx, parent, edit_doc: int | None = None, draft: Path | None = None,
                    online: bool = False) -> int | None:
    while True:
        form = IssueForm(ctx, parent, edit_doc, draft, online)
        form.exec()
        if form.open_draft is None:
            return form.saved_doc
        edit_doc, draft = None, form.open_draft  # Xuất từ phiếu nháp…: the draft in a fresh form

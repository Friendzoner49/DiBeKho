"""'Nhập hàng về…': one window to record goods in, instead of filling an Excel template.

Where the goods come from (border gate / parent company, or a customer sending goods back), the date, and the
lines: 3 products are suggested (changed or cleared freely), '＋ Thêm dòng' adds more, a product that is not in
the catalog yet can be entered on its row. Nothing is written until 'Lưu'; then the receipt is recorded, an
action is logged, and the receipt is written to an Excel file in output/hang-ve/.

The same window edits a saved receipt (the old one is marked replaced).

online: goods sent back from an online order (tab Bán online, 23/12/2026): the marketplace instead of the customer,
always into Kho sàn, nothing to do with the receipts of Hàng về.
"""

from datetime import date

from PySide6.QtCore import QEvent, Qt
from PySide6.QtWidgets import (
    QButtonGroup,
    QComboBox,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMenu,
    QPushButton,
    QRadioButton,
    QTableWidget,
    QVBoxLayout,
    QWidget,
)

from dibekho.core import activity, catalog, changes, costs, fx, issues, receipts
from dibekho.core.receipts import NAMED, ONLINE_RETURN, OTHER, RETURN, RETURNS, SUPPLIER, NewProduct, ReceiptInput, ReceiptLineInput
from dibekho.core.stock import ONLINE
from dibekho.core.text import clean, fmt_money, fmt_qty, unaccent
from dibekho.i18n import language, t
from dibekho.ui import cost_switch
from dibekho.ui.common import (
    date_edit,
    show_picked,
    NoWheelCombo,
    NoWheelDate,
    NoWheelSpin,
    ask,
    changes_text,
    error,
    fit_window,
    from_qdate,
    hint_label,
    info,
    location_combo,
    location_name,
    open_path,
    title_label,
    to_qdate,
)
from dibekho.ui.catalog_page import ProductEditor

PRODUCT, SPEC, UNIT, QTY, PRICE, COST, NOTE, REMOVE = range(8)


class NewProductDialog(ProductEditor):
    """The product editor of the settings, without saving: the product is created with the receipt."""

    def __init__(self, ctx, draft: NewProduct | None = None, parent=None):
        super().__init__(ctx, None, parent)
        self.setWindowTitle(t("receipt_form.new_product_title"))
        form = self.layout()
        form.setRowVisible(self.active, False)
        if draft:
            self.name_vi.setText(draft.name_vi)
            self.name_zh.setText(draft.name_zh)
            self.spec.setText(draft.spec)
            self.variant.setText(draft.variant)
            self.unit.setText(draft.unit)
            self.category.setCurrentText(draft.category)
        self.result_product: NewProduct | None = None

    def save(self):
        if not self.name_vi.text().strip():
            self.name_vi.setFocus()
            return
        self.result_product = NewProduct(**self.fields())
        self.accept()


class _Row:
    def __init__(self):
        self.product_id: int | None = None
        self.new: NewProduct | None = None
        self.suggested = False  # put there by the app; replaced when the supplier/customer changes
        self.button = QPushButton()
        self.qty = NoWheelSpin()
        self.qty.setRange(0, 1e7)
        self.qty.setDecimals(2)
        self.qty.setSpecialValueText(" ")  # 0 shows empty: nothing typed yet
        self.qty.setMinimumWidth(110)
        # a customer's return only: what they get back per unit (comes off the revenue); 0 shows empty = not known
        self.price = NoWheelSpin()
        self.price.setRange(0, 1e12)
        self.price.setDecimals(2)
        self.price.setSpecialValueText(" ")
        self.price.setMinimumWidth(120)
        self.price_typed = False  # the user typed it: the app no longer fills it in
        # the owner, goods that are not a return: the import price per unit (core/costs); 0 shows empty = left blank
        self.cost = NoWheelSpin()
        self.cost.setRange(0, 1e12)
        self.cost.setDecimals(2)
        self.cost.setSpecialValueText(" ")
        self.cost.setMinimumWidth(120)
        self.note = QLineEdit()
        self.remove = QPushButton("✕")
        self.remove.setToolTip(t("receipt_form.remove_row"))

    def touched(self) -> bool:
        return self.qty.value() > 0 or bool(self.note.text().strip()) or not self.suggested


class ReceiptForm(QDialog):
    def __init__(self, ctx, parent=None, doc_id: int | None = None, draft: ReceiptInput | None = None,
                 online: bool = False, prefilled: bool = False):
        """prefilled: the draft is a whole-order return the app filled in, not the user's kept work."""
        super().__init__(parent)
        self.ctx, self.doc_id, self.prefilled = ctx, doc_id, prefilled
        self.old = receipts.load(ctx.conn, doc_id) if doc_id else None  # what the edit is compared with
        self.online = self.old.source == ONLINE_RETURN if self.old else online
        self.dropped = 0  # rows of a resumed draft whose product no longer exists
        self.saved_doc: int | None = None
        self.setWindowFlag(Qt.WindowMaximizeButtonHint, True)
        titles = ("online.return_edit_title", "online.return_title") if self.online else ("receipt_form.title_edit",
                                                                                          "receipt_form.title")
        self.setWindowTitle(t(titles[0] if doc_id else titles[1]))
        fit_window(self, 1150, 760)
        self.products = {p["id"]: p for p in catalog.products(ctx.conn, include_inactive=True)}
        self.rows: list[_Row] = []
        self._loading = True
        self._last_source = SUPPLIER  # the supplier list is refilled when the source changes

        lay = QVBoxLayout(self)
        lay.addWidget(title_label(self.windowTitle()))

        # 1. where from
        step = QLabel(t("receipt_form.step_source"))
        lay.addWidget(step)
        src_row = QHBoxLayout()
        self.src_supplier = QRadioButton(t("receipt_form.source_supplier"))
        self.src_return = QRadioButton(t("receipt_form.source_return"))
        self.src_other = QRadioButton(t("receipt_form.source_other"))
        self.sources = QButtonGroup(self)
        for b in (self.src_supplier, self.src_return, self.src_other):
            f = b.font()
            f.setPointSize(f.pointSize() + 2)
            f.setBold(True)
            b.setFont(f)
            self.sources.addButton(b)
            src_row.addWidget(b)
        src_row.addStretch()
        lay.addLayout(src_row)
        lay.addWidget(hint_label(t("online.return_form_hint" if self.online else "receipt_form.fix_stock_hint")))
        if self.online:
            for w in (step, self.src_supplier, self.src_return, self.src_other):
                w.hide()

        form = QFormLayout()
        self.date = date_edit(date.today(), NoWheelDate)
        form.addRow(t("receipt_form.date") + ":", self.date)
        self.location = location_combo()
        form.addRow(t("loc.put_in") + ":", self.location)
        form.setRowVisible(self.location, not self.online)  # always Kho sàn

        self.supplier = NoWheelCombo()
        self.supplier.setEditable(True)
        self.supplier.addItems(receipts.supplier_names(ctx.conn))
        self.supplier.lineEdit().setPlaceholderText(t("receipt_form.supplier_placeholder"))
        self.supplier.setMinimumWidth(520)
        self.supplier_label = QLabel(t("receipt_form.supplier") + ":")
        form.addRow(self.supplier_label, self.supplier)
        # 'Nhà cung cấp khác': the 3 most recent ones, one click each (the name can still be typed)
        self.recent_box = QWidget()
        recent_row = QHBoxLayout(self.recent_box)
        recent_row.setContentsMargins(0, 0, 0, 0)
        self.recent_label = QLabel(t("receipt_form.recent_suppliers"))
        recent_row.addWidget(self.recent_label)
        self.recent_buttons = []
        for name in receipts.supplier_names(ctx.conn, OTHER, receipts.RECENT):
            b = QPushButton(name)
            b.clicked.connect(lambda _=False, n=name: self.supplier.setCurrentText(n))
            recent_row.addWidget(b)
            self.recent_buttons.append(b)
        recent_row.addStretch()
        form.addRow("", self.recent_box)

        self.customer = NoWheelCombo()
        self.customer.setEditable(True)
        self.customer.addItem("", None)
        if self.online:
            self.customer.addItems(issues.platforms(ctx.conn))
        for c in [] if self.online else ctx.conn.execute("SELECT id, name, phone FROM customers ORDER BY name"):
            self.customer.addItem(" · ".join(x for x in (c["name"], c["phone"]) if x), c["id"])
        self.customer.lineEdit().setPlaceholderText(
            t("online.platform_placeholder" if self.online else "receipt_form.customer_placeholder"))
        self.customer.setMinimumWidth(520)
        self.customer_label = QLabel(t(self._who_key()) + ":")
        form.addRow(self.customer_label, self.customer)

        self.order = NoWheelCombo()
        self.order.setEditable(True)
        self.order.lineEdit().setPlaceholderText(t("receipt_form.order_placeholder"))
        self.order_label = QLabel(t(self._order_key()) + ":")
        form.addRow(self.order_label, self.order)

        self.currency = NoWheelCombo()
        for code in costs.CURRENCIES:
            self.currency.addItem(f"{cost_switch.SIGNS[code]}  {t(f'cost.currency_{code.lower()}')}", code)
        self.currency.setCurrentIndex(max(self.currency.findData(ctx.cfg.cost_currency), 0))
        self.currency.setSizeAdjustPolicy(QComboBox.AdjustToContents)
        self.currency_label = QLabel(t("receipt_form.cost_currency") + ":")
        form.addRow(self.currency_label, self.currency)

        self.note = QLineEdit()
        form.addRow(t("col.note") + ":", self.note)
        lay.addLayout(form)

        # 2. lines
        lay.addWidget(QLabel(t("receipt_form.step_lines")))
        lay.addWidget(hint_label(t("receipt_form.lines_hint")))
        self.table = QTableWidget(0, 8)
        self.table.setHorizontalHeaderLabels([t("col.product"), t("col.spec"), t("col.unit"), t("col.qty"),
                                              t("receipt_form.return_price"), t("col.cost"), t("col.note"), ""])
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(PRODUCT, QHeaderView.Stretch)
        for col, width in ((SPEC, 120), (UNIT, 80), (QTY, 130), (PRICE, 150), (COST, 150), (NOTE, 200), (REMOVE, 50)):
            header.setSectionResizeMode(col, QHeaderView.Interactive)
            self.table.setColumnWidth(col, width)
        self.table.verticalHeader().setDefaultSectionSize(40)
        lay.addWidget(self.table)
        self.price_hint = hint_label(t("online.return_price_hint" if self.online else "receipt_form.return_price_hint"))
        lay.addWidget(self.price_hint)
        self.cost_hint = hint_label(t("receipt_form.cost_hint"))
        lay.addWidget(self.cost_hint)
        add = QPushButton(t("receipt_form.add_row"))
        add.clicked.connect(lambda: self.add_row())
        add_row = QHBoxLayout()
        add_row.addWidget(add)
        add_row.addStretch()
        self.summary = QLabel()
        add_row.addWidget(self.summary)
        lay.addLayout(add_row)

        buttons = QHBoxLayout()
        buttons.addStretch()
        cancel = QPushButton(t("btn.cancel"))
        cancel.clicked.connect(self.reject)
        self.save_btn = QPushButton(t("receipt_form.save"))
        # never pressed by Enter: Enter after typing a quantity used to open "save?" and, pressed again, save a
        # half-entered receipt (tester log 07/11/2026); see keyPressEvent
        for b in (cancel, self.save_btn):
            b.setAutoDefault(False)
            b.setDefault(False)
        f = self.save_btn.font()
        f.setBold(True)
        self.save_btn.setFont(f)
        self.save_btn.clicked.connect(self.save)
        buttons.addWidget(cancel)
        buttons.addWidget(self.save_btn)
        lay.addLayout(buttons)

        if self.old:
            self._load(self.old)
        elif draft is not None:
            self._load(draft)
        else:
            self.src_supplier.setChecked(True)
            self._last_source = SUPPLIER
            names = receipts.supplier_names(ctx.conn, SUPPLIER)
            self.supplier.clear()
            self.supplier.addItems(names)
            self.supplier.setCurrentText(names[0] if names else "")
            for _ in range(receipts.SUGGESTED):
                self.add_row(suggested=True)
        self._loading = False
        self.sources.buttonToggled.connect(lambda *_: self._context_changed())
        self.supplier.currentTextChanged.connect(lambda _: self._context_changed())
        (self.customer.currentTextChanged if self.online else self.customer.currentIndexChanged).connect(
            lambda _: self._customer_changed())
        self.order.currentTextChanged.connect(lambda _: self._context_changed())
        self._show_source()
        if not doc_id and draft is None:
            self._suggest()
        self._update_summary()

    # ---- state -----------------------------------------------------------------------------------------------

    def _who_key(self) -> str:
        return "online.platform" if self.online else "receipt_form.customer"

    def _order_key(self) -> str:
        return "online.ref" if self.online else "receipt_form.order"

    def source(self) -> str:
        if self.online:
            return ONLINE_RETURN
        return RETURN if self.src_return.isChecked() else OTHER if self.src_other.isChecked() else SUPPLIER

    def costed(self) -> bool:
        """The import prices are typed here: the owner's receipt, not a customer's return."""
        return cost_switch.shown(self.ctx) and self.source() not in RETURNS

    def customer_id(self) -> int | None:
        if self.online:  # a marketplace is known by its name, picked or typed
            row = self.ctx.conn.execute("SELECT id FROM customers WHERE unaccent(name) = ?",
                                        (unaccent(clean(self.customer.currentText())),)).fetchone()
            return row[0] if row else None
        i = self.customer.currentIndex()
        if i > 0 and self.customer.itemText(i) == self.customer.currentText():
            return self.customer.itemData(i)
        return None

    def data(self) -> ReceiptInput:
        return ReceiptInput(
            from_qdate(self.date.date()), self.source(),
            supplier_name=self.supplier.currentText().strip(),
            customer_name=self.customer.currentText().split(" · ")[0].strip(), customer_id=self.customer_id(),
            ref_code=self.order.currentText().strip(), note=self.note.text().strip(),
            lines=[ReceiptLineInput(r.qty.value(), r.product_id, r.new, r.note.text(),
                                    unit_price=(r.price.value() or None) if self.source() in RETURNS else None,
                                    unit_cost=(r.cost.value() or None) if self.costed() else None)
                   for r in self.rows],
            location_id=ONLINE if self.online else self.location.currentData(),
            cost_currency=self.currency.currentData() if self.costed() else None)

    def dirty(self) -> bool:
        return any(r.qty.value() > 0 for r in self.rows) or self.doc_id is not None

    def _load(self, data: ReceiptInput):
        {RETURN: self.src_return, OTHER: self.src_other}.get(data.source, self.src_supplier).setChecked(True)
        self._last_source = data.source
        self.date.setDate(to_qdate(data.doc_date))
        self.location.setCurrentIndex(max(self.location.findData(data.location_id), 0))
        self.supplier.setCurrentText(data.supplier_name)
        if data.customer_id and not self.online:
            i = self.customer.findData(data.customer_id)
            if i >= 0:
                self.customer.setCurrentIndex(i)
        elif data.customer_name:  # a kept draft whose customer was typed, not picked
            self.customer.setCurrentText(data.customer_name)
        self._fill_orders()
        self.order.setCurrentText(data.ref_code)
        self.note.setText(data.note)
        if data.cost_currency:
            self.currency.setCurrentIndex(max(self.currency.findData(data.cost_currency), 0))
        for ln in data.lines:
            if ln.product_id and ln.product_id not in self.products and not ln.new:
                self.dropped += 1  # deleted or merged since the draft was kept
                continue
            row = self.add_row()
            self._set_product(row, ln.product_id, ln.new)
            row.qty.setValue(ln.qty)
            row.price.setValue(ln.unit_price or 0)
            row.price_typed = True  # a saved receipt or a kept draft: its prices are the user's
            row.cost.setValue(ln.unit_cost or 0)
            row.note.setText(ln.note)

    # ---- rows ------------------------------------------------------------------------------------------------

    def add_row(self, suggested=False) -> _Row:
        row = _Row()
        row.suggested = suggested
        r = self.table.rowCount()
        self.table.insertRow(r)
        self.table.setCellWidget(r, PRODUCT, row.button)
        self.table.setCellWidget(r, QTY, row.qty)
        self.table.setCellWidget(r, PRICE, row.price)
        row.price.lineEdit().textEdited.connect(lambda _: setattr(row, "price_typed", True))
        self.table.setCellWidget(r, COST, row.cost)
        self.table.setCellWidget(r, NOTE, row.note)
        self.table.setCellWidget(r, REMOVE, row.remove)
        for col in (SPEC, UNIT):
            self.table.setCellWidget(r, col, QLabel())
        row.button.clicked.connect(lambda: self._choose(row))
        row.remove.clicked.connect(lambda: self._remove(row))
        row.qty.valueChanged.connect(lambda _: self._update_summary())
        self.rows.append(row)
        row.qty.installEventFilter(self)
        row.qty.lineEdit().installEventFilter(self)
        row.cost.installEventFilter(self)
        row.cost.lineEdit().installEventFilter(self)
        self._show_row(row)
        if not self._loading and not suggested:
            self.table.scrollToBottom()
        return row

    def _remove(self, row: _Row):
        if row.qty.value() > 0 and not ask(self, t("receipt_form.confirm_remove", product=self._label(row))):
            return
        i = self.rows.index(row)
        self.rows.pop(i)
        self.table.removeRow(i)
        self._update_summary()

    def _label(self, row: _Row) -> str:
        if row.new:
            return "★ " + row.new.label()
        if row.product_id and row.product_id in self.products:
            return catalog.long_label(self.products[row.product_id])
        return ""

    def _show_row(self, row: _Row):
        i = self.rows.index(row)
        text = self._label(row)
        show_picked(row.button, text)
        p = self.products.get(row.product_id) if row.product_id else None
        spec = row.new.spec if row.new else (p["spec"] if p else "")
        unit = row.new.unit if row.new else (p["unit"] if p else "")
        self.table.cellWidget(i, SPEC).setText(spec)
        self.table.cellWidget(i, UNIT).setText(unit)

    def _fill_price(self, row: _Row):
        """The price this customer paid (the order named, else their latest purchase), unless the user typed one."""
        if row.price_typed or self._loading:
            return
        price = None
        if self.source() in RETURNS and row.product_id:
            price = receipts.return_price(self.ctx.conn, self.customer_id(), row.product_id,
                                          self.order.currentText().strip(), from_qdate(self.date.date()),
                                          online=self.online)
        row.price.setValue(price or 0)

    def _set_product(self, row: _Row, product_id: int | None, new: NewProduct | None = None):
        if (product_id, new) != (row.product_id, row.new):
            row.price_typed = False  # another product: its own price
        row.product_id, row.new = product_id, new
        self._fill_price(row)
        self._show_row(row)
        self._update_summary()

    def _choose(self, row: _Row):
        menu = QMenu(self)
        pick = menu.addAction(t("receipt_form.pick_existing"))
        new = menu.addAction(t("receipt_form.pick_new"))
        edit_new = menu.addAction(t("receipt_form.edit_new")) if row.new else None
        clear = menu.addAction(t("receipt_form.clear_row")) if (row.product_id or row.new) else None
        chosen = menu.exec(row.button.mapToGlobal(row.button.rect().bottomLeft()))
        if chosen is None:
            return
        if chosen is pick:
            from dibekho.ui.pending_page import ProductPicker

            self._picked(row, ProductPicker(self.ctx, self).choose())
        elif chosen in (new, edit_new):
            dlg = NewProductDialog(self.ctx, row.new, self)
            if dlg.exec() == QDialog.Accepted and dlg.result_product:
                row.suggested = False
                self._set_product(row, None, dlg.result_product)
        elif chosen is clear:
            row.suggested = False
            self._set_product(row, None)

    def _picked(self, row: _Row, product_id: int | None):
        """A product chosen in the picker for this row."""
        if not product_id:
            return
        other = next((r for r in self.rows if r is not row and r.product_id == product_id), None)
        if other is not None and other.qty.value() > 0:
            # the same product on two rows cannot be saved: say so now, not after the whole receipt is typed
            info(self, t("receipt_form.already_on_row", product=self._label(other), row=self.rows.index(other) + 1))
            other.qty.setFocus()
            other.qty.selectAll()
            return
        if other is not None:  # an empty row (often one the app suggested) with the same product gives way
            i = self.rows.index(other)
            self.rows.pop(i)
            self.table.removeRow(i)
        row.suggested = False
        self._set_product(row, product_id)

    def _update_summary(self):
        lines = self.data().filled()
        total = sum(ln.qty for ln in lines)
        self.summary.setText(t("receipt_form.summary", lines=len(lines), qty=fmt_qty(total)))

    # ---- supplier / customer ---------------------------------------------------------------------------------

    def _show_source(self):
        ret = self.source() in RETURNS
        for w in (self.supplier, self.supplier_label):
            w.setVisible(not ret)
        self.recent_box.setVisible(self.source() == OTHER and bool(self.recent_buttons))
        if self.source() != self._last_source and not self._loading:
            self._last_source = self.source()
            self._fill_suppliers()
        for w in (self.customer, self.customer_label, self.order, self.order_label, self.price_hint):
            w.setVisible(ret)
        self.table.setColumnHidden(PRICE, not ret)
        self.table.setColumnHidden(COST, not self.costed())
        for w in (self.currency, self.currency_label, self.cost_hint):
            w.setVisible(self.costed())

    def _fill_suppliers(self):
        """The supplier list of the chosen source; 'Nhà cung cấp khác' starts empty (the user types or clicks)."""
        if self.source() not in NAMED:
            return
        names = receipts.supplier_names(self.ctx.conn, self.source())
        self.supplier.blockSignals(True)
        self.supplier.clear()
        self.supplier.addItems(names)
        self.supplier.setCurrentText(names[0] if names and self.source() == SUPPLIER else "")
        self.supplier.blockSignals(False)

    def _fill_orders(self):
        text = self.order.currentText()
        self.order.blockSignals(True)
        self.order.clear()
        self.order.addItem("")
        cid = self.customer_id()
        if cid:
            self.order.addItems(receipts.customer_orders(self.ctx.conn, cid, online=self.online))
        self.order.setCurrentText(text if self.order.findText(text) >= 0 else "")
        self.order.blockSignals(False)

    def _customer_changed(self):
        self._fill_orders()
        self._context_changed()

    def _context_changed(self):
        if self._loading:
            return
        self._show_source()
        for row in self.rows:  # another customer or order: other prices
            self._fill_price(row)
        if not self.doc_id:
            self._suggest()

    def _suggest(self):
        """Put suggested products on the rows the user has not touched."""
        free = [r for r in self.rows if not r.touched()]
        ids = receipts.suggestions(self.ctx.conn, self.source(), self.supplier.currentText(), self.customer_id(),
                                   self.order.currentText().strip())
        used = {r.product_id for r in self.rows if r.touched()}
        ids = [p for p in ids if p not in used and p in self.products]
        for row in free:
            row.suggested = True
            self._set_product(row, ids.pop(0) if ids else None)

    # ---- save / close ----------------------------------------------------------------------------------------

    def save(self):
        data = self.data()
        found = receipts.problems(data)
        if found:
            texts = []
            for key, values in found:
                if "id" in values:
                    values = {"product": catalog.long_label(self.products[values["id"]])}
                texts.append("• " + t(key, **values))
            error(self, t("receipt_form.cannot_save") + "\n\n" + "\n".join(dict.fromkeys(texts)))
            return
        if (data.source in NAMED and receipts.looks_like_place(data.supplier_name)
                and not ask(self, t("receipt_form.supplier_is_place", name=data.supplier_name))):
            self.supplier.setFocus()
            return
        for ln, existing in receipts.same_as_existing(self.ctx.conn, data):
            if ask(self, t("receipt_form.already_in_catalog", new=ln.new.label(), code=existing["code"],
                           product=catalog.long_label(existing))):
                row = next(r for r in self.rows if r.new is ln.new)
                self._set_product(row, existing["id"])
                self.products.setdefault(existing["id"], existing)
        data = self.data()
        if data.doc_date > date.today() and not ask(self, t("receipt_form.future_date")):
            return
        text = self._confirm_text(data)
        if self.old:  # first what the edit changes, then the whole receipt
            text = changes_text(self._changes(data)) + "\n\n" + t("changes.after") + "\n" + text
        if not ask(self, text, t("receipt_form.confirm_title")):
            return
        # the log goes to the developer's machine: without the import prices
        activity.log("receipt", self._confirm_text(data, costs_too=False).split("\n\n" + t("receipt_form.confirm_new"))[0])
        self.ctx.log_action("receipt_edit" if self.doc_id else "receipt")
        try:
            doc = receipts.save(self.ctx.conn, data, replaces=self.doc_id, ws=self.ctx.ws)
        except Exception as exc:
            error(self, str(exc))
            return
        self.saved_doc = doc
        if data.cost_currency and data.cost_currency != self.ctx.cfg.cost_currency:
            self.ctx.cfg.cost_currency = data.cost_currency  # offered again next time
            try:
                self.ctx.cfg.save()
            except OSError:
                pass  # only a preference
        if not self.doc_id and not self.prefilled:
            setattr(self.ctx, _draft_slot(self.online), None)
        self.ctx.notify()
        code = self.ctx.conn.execute("SELECT code FROM documents WHERE id = ?", (doc,)).fetchone()[0]
        try:
            path = receipts.export_file(self.ctx.conn, self.ctx.ws, doc)
        except Exception as exc:  # e.g. a file of the same name open in Excel: the receipt is recorded anyway
            info(self, t("receipt_form.saved_no_file", code=code, error=str(exc)))
            self.accept()
            return
        if ask(self, t("receipt_form.saved", code=code, path=str(path))):
            open_path(path)
        self.accept()

    def _confirm_text(self, data: ReceiptInput, costs_too: bool = True) -> str:
        if data.source in NAMED:
            who = t(f"receipt_form.source_{data.source}") + ": " + data.supplier_name
        else:
            who = t(f"receipt_form.source_{data.source}") + ": " + data.customer_name
            if data.ref_code:
                who += " · " + t(self._order_key()) + " " + data.ref_code
        who += "\n" + t("loc.put_in") + ": " + location_name(data.location_id)
        lines = []
        for ln in data.filled():
            name = ("★ " + ln.new.label()) if ln.new else catalog.long_label(self.products[ln.product_id])
            unit = ln.new.unit if ln.new else self.products[ln.product_id]["unit"]
            money = (f" × {fmt_money(ln.unit_price)} = {fmt_money(receipts.line_amount(ln.qty, ln.unit_price))}"
                     if data.source in RETURNS and ln.unit_price else "")
            if costs_too and data.cost_currency and ln.unit_cost:  # the sign shows a wrong currency before it is saved
                cur = data.cost_currency
                money = (f" × {fx.own_text(ln.unit_cost, cur, language())} = "
                         f"{fx.own_text(costs.amount(ln.qty, ln.unit_cost), cur, language())}")
            lines.append(f"• {name}: {fmt_qty(ln.qty)} {unit}".rstrip() + money)
        skipped = sum(1 for r in self.rows if (r.product_id or r.new) and r.qty.value() <= 0)
        text = t("receipt_form.confirm", date=data.doc_date.strftime("%d/%m/%Y"), who=who,
                 lines="\n".join(lines), total=fmt_qty(sum(ln.qty for ln in data.filled())))
        if any(ln.new for ln in data.filled()):
            text += "\n\n" + t("receipt_form.confirm_new")
        if skipped:
            text += "\n\n" + t("receipt_form.confirm_skipped", count=skipped)
        if self.doc_id:
            text += "\n\n" + t("receipt_form.confirm_edit")
        return text

    def _changes(self, data: ReceiptInput) -> list:
        def head(d: ReceiptInput):
            ret = d.source in RETURNS
            return [(t("receipt_form.date"), d.doc_date.strftime("%d/%m/%Y")), (t("loc.put_in"), location_name(d.location_id)),
                    (t("receipt_form.source"), t(f"receipt_form.source_{d.source}")),
                    (t("receipt_form.supplier"), "" if ret else clean(d.supplier_name)),
                    (t(self._who_key()), clean(d.customer_name) if ret else ""),
                    (t(self._order_key()), clean(d.ref_code) if ret else ""), (t("col.note"), clean(d.note))]

        def item(d: ReceiptInput, ln):
            price = ln.unit_price if d.source in RETURNS else None
            cost = ln.unit_cost if cost_switch.shown(self.ctx) and d.cost_currency else None  # never shown to staff
            return changes.Item(
                ln.new or ln.product_id,
                "★ " + ln.new.label() if ln.new else catalog.long_label(self.products[ln.product_id]),
                [(t("col.qty"), fmt_qty(ln.qty)), (t("receipt_form.return_price"), fmt_money(price) if price else ""),
                 (t("col.cost"), fx.own_text(cost, d.cost_currency, language()) if cost else ""),
                 (t("col.note"), clean(ln.note))])

        return changes.compare(head(self.old), head(data), [item(self.old, ln) for ln in self.old.filled()],
                               [item(data, ln) for ln in data.filled()])

    def _enter_in_quantity(self, focus) -> None:
        """Enter in a quantity or import price box: take the typed number and go to the same box of the next row."""
        for i, r in enumerate(self.rows):
            for name in ("qty", "cost"):
                box = getattr(r, name)
                if focus is box or (focus is not None and box.isAncestorOf(focus)):
                    box.interpretText()
                    if i + 1 < len(self.rows):
                        after = getattr(self.rows[i + 1], name)
                        after.setFocus()
                        after.selectAll()
                    return

    def eventFilter(self, obj, event):
        """The quantity boxes (and the line edit inside) handle Enter here, before the spin box or the dialog
        can: not every platform passes the key on to the dialog (a Mac CI run did not), and Enter must never
        reach the dialog's buttons."""
        if event.type() == QEvent.KeyPress and event.key() in (Qt.Key_Return, Qt.Key_Enter):
            self._enter_in_quantity(obj)
            return True
        return super().eventFilter(obj, event)

    def keyPressEvent(self, event):
        """Enter anywhere else in the form: never saves (only a click on 'Lưu phiếu' does)."""
        if event.key() in (Qt.Key_Return, Qt.Key_Enter):
            self._enter_in_quantity(self.focusWidget())
            event.accept()
            return
        super().keyPressEvent(event)

    def reject(self):
        if self.prefilled:  # nothing typed to lose, and a kept return stays kept
            super().reject()
            return
        if self.saved_doc is None and self.doc_id is None and self.dirty():
            # a new receipt is kept, not lost: the user often closes it to fix a product in Settings first.
            # Products by code: ids may change meanwhile (a data package or a backup put back)
            data = self.data()
            codes = {ln.product_id: self.products[ln.product_id]["code"] for ln in data.lines
                     if ln.product_id in self.products}
            setattr(self.ctx, _draft_slot(self.online), (data, codes))
            info(self, t("online.return_draft_kept" if self.online else "receipt_form.draft_kept"))
        elif self.saved_doc is None and self.dirty() and not ask(self, t("receipt_form.confirm_close")):
            return
        super().reject()


def _draft_slot(online: bool) -> str:
    """Where an unfinished receipt waits: goods in and online returns never offer each other's."""
    return "online_return_draft" if online else "receipt_draft"


def open_whole_return(ctx, parent, data: ReceiptInput) -> int | None:
    """The window of an online return with everything of one order on it; the user checks and saves."""
    form = ReceiptForm(ctx, parent, draft=data, online=True, prefilled=True)
    form.exec()
    return form.saved_doc


def open_receipt_form(ctx, parent, doc_id: int | None = None, online: bool = False) -> int | None:
    """online: a new return of an online order (an edit knows it from the receipt). Returns the id of the saved receipt, or None if the user closed the window."""
    draft = None
    slot = _draft_slot(online)
    if doc_id is None and getattr(ctx, slot) is not None:
        kept, codes = getattr(ctx, slot)
        setattr(ctx, slot, None)
        if ask(parent, t("receipt_form.resume_draft", lines=len(kept.filled()))):
            draft = kept
            for ln in draft.lines:  # back to today's ids; a product gone since then is dropped by _load
                if ln.product_id:
                    row = ctx.conn.execute("SELECT id FROM products WHERE code = ?",
                                           (codes.get(ln.product_id, ""),)).fetchone()
                    ln.product_id = row[0] if row else -1
            if draft.customer_id:  # a customer return: keep the id only if it is still that customer
                row = ctx.conn.execute("SELECT name FROM customers WHERE id = ?", (draft.customer_id,)).fetchone()
                if row is None or unaccent(row[0]) != unaccent(draft.customer_name):
                    draft.customer_id = None
    form = ReceiptForm(ctx, parent, doc_id, draft, online)
    if form.dropped:
        info(parent, t("receipt_form.draft_dropped", count=form.dropped))
    form.exec()
    return form.saved_doc


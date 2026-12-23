"""Detail windows: order (document), customer, product. They link to each other."""

from datetime import date, datetime

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
)

from dibekho import db
from dibekho.core import activity, costs, deliveries, issues, queries, receipts
from dibekho.core.receipts import RETURNS
from dibekho.excel import report
from dibekho.core.stock import MAIN, SHOP_LOCATIONS, close_document, is_mixed, set_location
from dibekho.core.text import fmt_qty, is_online
from dibekho.i18n import t
from dibekho.ui import cost_switch, originals
from dibekho.ui.common import (
    date_edit,
    RED,
    AppContext,
    ask,
    date_item,
    error,
    fill_table,
    show_both,
    show_money,
    fit_window,
    fmt_date,
    from_qdate,
    hint_label,
    kind_text,
    location_combo,
    location_name,
    make_table,
    both_item,
    money_item,
    num_item,
    open_path,
    reread_whole_note,
    row_id,
    status_text,
    theme_color,
    title_label,
)


def _link(text: str, on_click) -> QLabel:
    label = QLabel(f'<a href="#">{text}</a>')
    label.setTextInteractionFlags(Qt.TextBrowserInteraction)
    label.linkActivated.connect(lambda _: on_click())
    return label


def _selectable(text: str) -> QLabel:
    label = QLabel(text or "—")
    label.setTextInteractionFlags(Qt.TextSelectableByMouse)
    label.setWordWrap(True)
    return label


class _Base(QDialog):
    def __init__(self, ctx: AppContext, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self.setWindowFlag(Qt.WindowMaximizeButtonHint, True)
        fit_window(self, 1100, 700)
        self.layout_ = QVBoxLayout(self)

    def add_close(self) -> None:
        box = QDialogButtonBox()
        box.addButton(t("btn.close"), QDialogButtonBox.RejectRole)
        box.rejected.connect(self.reject)
        self.layout_.addWidget(box)


# ---- order / document ------------------------------------------------------

class DocumentDialog(_Base):
    def __init__(self, ctx: AppContext, doc_id: int, parent=None):
        super().__init__(ctx, parent)
        self.doc_id = doc_id
        head, lines = queries.document(ctx.conn, doc_id)
        self.head = head
        kind = head["kind"]
        self.setWindowTitle(f"{kind_text(kind)} {head['code']}".strip())

        if kind == "delivery":
            title = t("doc.title_delivery", code=head["code"])
        elif head["receipt_source"] == "online_return":
            title = t("doc.title_online_return", code=head["code"])
        elif kind == "receipt" and head["code"]:
            title = t("doc.title_receipt", code=head["code"])
        else:
            title = kind_text(kind)
        self.layout_.addWidget(title_label(title))

        form = QFormLayout()
        form.addRow(t("col.date") + ":", QLabel(fmt_date(head["doc_date"])))
        status = QLabel(status_text(head["status"]))
        if head["status"] != "active":
            status.setStyleSheet(f"color: {theme_color('alert')}; font-weight: bold;")
        form.addRow(t("col.status") + ":", status)
        online = kind == "delivery" and is_online(head["code"])
        if online:  # the marketplace and its order number; it only ever takes from Kho sàn
            self._add_buyer(form, head)
            form.addRow(t("online.ref") + ":", _selectable(head["ref_code"]))
        elif kind == "delivery":
            if head["customer_id"]:
                form.addRow(t("col.customer") + ":", _link(head["customer_name"], self.open_customer))
            form.addRow(t("col.contact") + ":", _selectable(head["contact"]))
            form.addRow(t("col.phone") + ":", _selectable(head["phone"]))
            form.addRow(t("col.address") + ":", _selectable(head["address"]))
        self.mixed = kind == "delivery" and is_mixed(ctx.conn, doc_id)
        if self.mixed:  # a stock issue note taking from both places: the place is on each line
            form.addRow(t("loc.taken_from") + ":", QLabel(t("loc.both")))
        elif kind == "delivery" and not online:
            self.location = location_combo(head["location_id"], SHOP_LOCATIONS)
            self.location.setEnabled(head["status"] == "active")
            self.location.currentIndexChanged.connect(self.change_location)
            place = QHBoxLayout()
            place.addWidget(self.location)
            if not head["location_set"] and head["status"] == "active":
                place.addWidget(hint_label(t("doc.location_unset")))
            else:
                place.addWidget(hint_label(t("doc.location_change_hint")))
            place.addStretch()
            form.addRow(t("loc.taken_from") + ":", place)
        elif kind == "receipt":
            form.addRow(t("loc.put_in") + ":", QLabel(location_name(head["location_id"])))
        elif kind == "transfer":
            form.addRow(t("transfer.from") + ":", QLabel(location_name(head["location_id"])))
            form.addRow(t("transfer.to") + ":", QLabel(location_name(head["to_location_id"])))
        elif kind == "trial":
            form.addRow(t("trial.location") + ":", QLabel(location_name(head["location_id"])))
        if kind == "receipt" and head["receipt_source"]:
            form.addRow(t("receipt_form.source") + ":",
                        QLabel(t(f"receipt_form.source_short_{head['receipt_source']}")))
            if head["receipt_source"] in RETURNS:
                back = head["receipt_source"] == "online_return"
                if back:
                    self._add_buyer(form, head)
                elif head["customer_id"]:
                    form.addRow(t("col.customer") + ":", _link(head["customer_name"], self.open_customer))
                if head["ref_code"]:
                    form.addRow(t("online.ref" if back else "receipt_form.order") + ":", _selectable(head["ref_code"]))
            else:
                form.addRow(t("receipt_form.supplier") + ":", _selectable(head["supplier_name"]))
        if head["note"]:
            form.addRow(t("col.note") + ":", _selectable(head["note"]))
        if head["source_file"]:
            form.addRow(t("col.file") + ":", _selectable(head["source_file"]))
        form.addRow(t("doc.read_at") + ":", QLabel(fmt_date(head["created_at"]) + head["created_at"][10:16]))
        self.layout_.addLayout(form)

        if kind == "stock_count":
            diffs = queries.count_differences(ctx.conn, doc_id)
            headers = [t("col.code"), t("col.product"), t("col.name_zh"), t("col.spec"), t("col.variant"),
                       t("col.place"), t("col.counted"), t("col.difference")]
            rows = [[ln["code"], ln["name_vi"], ln["name_zh"], ln["spec"], ln["variant"],
                     location_name(ln["location_id"]) if ln["location_id"] else t("loc.total"),
                     num_item(ln["qty"]), num_item(diffs.get((ln["product_id"], ln["location_id"] or MAIN), 0))]
                    for ln in lines]
        elif kind == "delivery":
            headers = [t("col.code"), t("col.product"), t("col.name_zh"), t("col.spec"), t("col.variant"), t("col.qty"),
                       t("col.unit"), t("col.unit_price"), t("col.amount"), t("col.note")]
            cur, rate = head["currency"], head["fx_rate"]
            rows = [[ln["code"], ln["name_vi"], ln["name_zh"], ln["spec"], ln["variant"], num_item(ln["qty"]), ln["unit"],
                     money_item(ln["unit_price"], cur, rate, approx=False),
                     money_item(ln["amount"], cur, rate, approx=False), ln["note"]] for ln in lines]
            if self.mixed:
                headers.insert(5, t("col.place"))
                taken: dict = {}  # product -> [(place, qty)]: a line taken from both places has no single place
                for m in self.ctx.conn.execute(
                        "SELECT product_id, location_id, -SUM(qty) AS qty FROM stock_movements WHERE document_id = ? "
                        "AND kind = 'delivery_out' GROUP BY product_id, location_id ORDER BY location_id",
                        (self.doc_id,)):
                    taken.setdefault(m["product_id"], []).append((m["location_id"], m["qty"]))
                for row, ln in zip(rows, lines):
                    both = taken.get(ln["product_id"], [])
                    row.insert(5, location_name(ln["location_id"]) if ln["location_id"] else
                               " · ".join(f"{location_name(loc)} {fmt_qty(q)}" for loc, q in both))
        else:
            headers = [t("col.code"), t("col.product"), t("col.name_zh"), t("col.spec"), t("col.variant"), t("col.qty"),
                       t("col.unit"),
                       t("col.note")]
            rows = [[ln["code"], ln["name_vi"], ln["name_zh"], ln["spec"], ln["variant"], num_item(ln["qty"]), ln["unit"],
                     ln["note"]] for ln in lines]
        values = None
        if kind == "receipt" and cost_switch.shown(ctx):  # the import prices; a return: at the latest ones
            values = costs.receipt_lines(ctx.conn, doc_id)  # in line order, as `lines`
            headers[7:7] = [t("col.cost"), t("col.cost_amount")]
            for row, (_line, cost, cur, amount) in zip(rows, values):
                row[7:7] = [cost_switch.item(ctx, cost, cur), cost_switch.item(ctx, amount, cur)]
        self.table = make_table(headers, stretch=1)
        fill_table(self.table, rows, ids=[ln["product_id"] for ln in lines])
        self.table.doubleClicked.connect(lambda idx: self.open_product(row_id(self.table, idx.row())))
        self.layout_.addWidget(self.table)
        if kind in ("delivery", "receipt", "transfer", "trial"):
            total = sum(ln["qty"] for ln in lines)
            self.layout_.addWidget(hint_label(t("doc.total", lines=len(lines), qty=fmt_qty(total))))
        if values is not None:
            total = costs.receipt_total(ctx.conn, doc_id)
            switch = cost_switch.CostSwitch(ctx)
            switch.hide_buttons()
            switch.sync(set(total.sums))
            self.layout_.addWidget(QLabel(cost_switch.total_text(ctx, "cost.receipt_total", total)))
            self.layout_.addWidget(switch)
            self.layout_.addWidget(hint_label(
                t("cost.return_hint" if head["receipt_source"] in RETURNS else "cost.receipt_hint")))
        if kind == "delivery" and head["order_total"] is not None:
            cur, rate = head["currency"], head["fx_rate"]
            self.layout_.addWidget(QLabel(t("doc.money", goods=show_money(head["goods_amount"] or 0, cur, rate, False),
                                            fees=show_money(head["fee_amount"] or 0, cur, rate, False),
                                            total=show_money(head["order_total"], cur, rate))))
            if cur == "CNY":
                self.layout_.addWidget(hint_label(
                    t("doc.in_cny_rate", rate=fmt_qty(round(rate))) if rate else t("doc.in_cny")))
            printed = head["note_total"]
            if printed is not None and abs(printed - head["order_total"]) >= 1:
                self.layout_.addWidget(hint_label(t("doc.money_printed", total=show_money(printed, cur, rate, False))))
        if kind == "delivery" and head["unpriced_lines"]:
            self.layout_.addWidget(hint_label(t("doc.unpriced", count=head["unpriced_lines"])))
        self.layout_.addWidget(hint_label(t("doc.hint_open_product")))

        buttons = QHBoxLayout()
        if head["source_hash"] and kind == "delivery":
            b = QPushButton(t("btn.open_original"))
            b.clicked.connect(self.open_original)
            buttons.addWidget(b)
            self.download_button = QPushButton(t("btn.download_original"))
            self.download_button.clicked.connect(lambda: self._download_original())
            buttons.addWidget(self.download_button)
            if not originals.allowed(ctx.cfg) or deliveries.original_copy(ctx.ws, head["source_hash"]) is not None:
                self.download_button.hide()  # (setVisible(True) here would flash it as a window of its own)
        if head["status"] == "active" and head["source_hash"] and kind == "delivery":
            b = QPushButton(t("btn.reread_doc"))
            b.setToolTip(t("doc.reread_tip"))
            b.clicked.connect(self.reread_doc)
            buttons.addWidget(b)
        if kind == "receipt" and receipts.exported_file(ctx.ws, head["source_file"]):
            b = QPushButton(t("receipt_form.open_file"))
            b.clicked.connect(lambda: open_path(receipts.exported_file(ctx.ws, head["source_file"])))
            buttons.addWidget(b)
        if kind == "receipt" and head["status"] == "active":
            b = QPushButton(t("receipts.edit"))
            b.setToolTip(t("receipts.edit_tip"))
            b.clicked.connect(self.edit_receipt)
            buttons.addWidget(b)
        if kind == "transfer" and head["status"] == "active":
            b = QPushButton(t("transfer.edit"))
            b.setToolTip(t("transfer.edit_tip"))
            b.clicked.connect(self.edit_transfer)
            buttons.addWidget(b)
        # sent back whole: editing or cancelling the order now would count the goods twice
        returned = online and head["status"] == "active" and doc_id in receipts.returned_orders(ctx.conn)
        if returned:
            self.layout_.addWidget(hint_label(t("online.returned_note")))
        if kind == "delivery" and issues.can_edit(head) and not returned:
            b = QPushButton(t("online.edit_btn" if online else "issue.edit_btn"))
            b.setToolTip(t("online.edit_tip" if online else "issue.edit_tip"))
            b.clicked.connect(self.edit_issue)
            buttons.addWidget(b)
        if head["status"] == "active" and not returned:
            b = QPushButton(t("btn.cancel_doc"))
            b.clicked.connect(self.cancel_doc)
            buttons.addWidget(b)
        buttons.addStretch()
        self.layout_.addLayout(buttons)
        self.add_close()

    def _add_buyer(self, form, head):
        """An online document: the marketplace and, when named, the company that bought (click it for how to reach it)."""
        if head["platform"]:
            form.addRow(t("online.platform") + ":", _selectable(head["platform"]))
            form.addRow(t("online.company") + ":", _link(head["customer_name"], self.open_customer))
        elif head["customer_id"]:
            form.addRow(t("online.platform") + ":", _link(head["customer_name"], self.open_customer))

    def open_customer(self):
        CustomerDialog(self.ctx, self.head["customer_id"], self).exec()

    def change_location(self):
        self.ctx.log_action("places")
        with db.transaction(self.ctx.conn):
            set_location(self.ctx.conn, self.doc_id, self.location.currentData())
        self.ctx.notify()

    def open_product(self, product_id):
        if product_id:
            ProductDialog(self.ctx, product_id, self).exec()

    def open_original(self):
        source_hash, name = self.head["source_hash"], self.head["source_file"] or ""
        copy = deliveries.viewing_copy(self.ctx.ws, source_hash, name)
        if copy is not None:
            open_path(copy)
            return
        if not source_hash or not originals.allowed(self.ctx.cfg):
            error(self, t("doc.original_missing"))
            return
        # this computer lacks it (a new machine, or the order was made on another one): download it first
        self._download_original(open_after=True)

    def _download_original(self, open_after: bool = False):
        source_hash, name = self.head["source_hash"], self.head["source_file"] or ""
        orders = [(source_hash, self.head["code"])]

        def then(result):
            if result is None or result.failed:
                error(self, t("doc.original_not_fetched"))
                return
            if result.absent:
                error(self, originals.summary(result, orders))
                return
            self.download_button.hide()
            copy = deliveries.viewing_copy(self.ctx.ws, source_hash, name)
            if copy is None:
                error(self, t("doc.original_missing"))
            elif open_after or ask(self, t("originals.open_now")):
                open_path(copy)

        originals.download(self, self.ctx, orders, then)

    def cancel_doc(self):
        if not ask(self, t("doc.confirm_cancel")):
            return
        if self.head["kind"] == "delivery" and issues.is_issue_code(self.head["code"]) and \
                ask(self, t("doc.ask_delete_issue", code=self.head["code"])):
            self.ctx.log_action("delete_issue")
            try:
                with db.transaction(self.ctx.conn):
                    issues.delete(self.ctx.conn, self.ctx.ws, self.doc_id)
            except ValueError as exc:
                error(self, str(exc))
                return
            self.ctx.notify()
            self.accept()
            return
        self.ctx.log_action("cancel_doc")
        try:
            with db.transaction(self.ctx.conn):
                close_document(self.ctx.conn, self.doc_id, "cancelled")
                if self.head["kind"] == "delivery":
                    # the file stays in the folder; don't warn about it later
                    self.ctx.conn.execute(
                        "UPDATE scanned_files SET status = 'imported' WHERE document_id = ? AND status = 'missing'",
                        (self.doc_id,))
        except ValueError as exc:
            error(self, str(exc))
            return
        self.ctx.notify()
        self.accept()

    def edit_issue(self):
        from dibekho.ui.issue_form import open_issue_form

        if open_issue_form(self.ctx, self, self.doc_id):
            self.accept()

    def edit_receipt(self):
        from dibekho.ui.receipt_form import open_receipt_form

        if open_receipt_form(self.ctx, self, self.doc_id):
            self.accept()

    def edit_transfer(self):
        from dibekho.ui.count_page import open_transfer_dialog

        if open_transfer_dialog(self.ctx, self, self.doc_id):
            self.accept()

    def reread_doc(self):
        if reread_whole_note(self.ctx, self, self.doc_id):
            self.accept()


# ---- customer --------------------------------------------------------------

class CustomerDialog(_Base):
    def __init__(self, ctx: AppContext, customer_id: int, parent=None):
        super().__init__(ctx, parent)
        self.customer_id = customer_id
        c = queries.customer(ctx.conn, customer_id)
        self.setWindowTitle(c["name"])
        head = QHBoxLayout()
        self.title = title_label(c["name"])
        head.addWidget(self.title, 1)
        edit = QPushButton(t("cust.edit_button"))
        edit.setToolTip(t("cust.edit_tip"))
        edit.clicked.connect(self.edit_info)
        head.addWidget(edit)
        self.layout_.addLayout(head)

        form = QFormLayout()
        self.fields = {key: _selectable(c[key]) for key in ("contact", "phone", "address", "tax_code", "email")}
        for key, label in (("contact", "col.contact"), ("phone", "col.phone"), ("address", "col.address"),
                           ("tax_code", "col.tax_code"), ("email", "col.email")):
            form.addRow(t(label) + ":", self.fields[key])
        form.addRow(t("cust.summary") + ":", QLabel(t("cust.summary_value", count=c["order_count"],
                                                         first=fmt_date(c["first_order"]),
                                                         last=fmt_date(c["last_order"]))))
        self.money = QLabel()
        form.addRow(t("cust.money") + ":", self.money)
        self.unpriced = hint_label("")
        self.layout_.addLayout(form)
        self.layout_.addWidget(self.unpriced)

        bar = QHBoxLayout()
        self.all_time = QCheckBox(t("filter.all_time"))
        self.all_time.setChecked(True)
        today = date.today()
        self.date_from, self.date_to = date_edit(date(today.year, 1, 1)), date_edit(today)
        bar.addWidget(self.all_time)
        bar.addWidget(QLabel(t("filter.from")))
        bar.addWidget(self.date_from)
        bar.addWidget(QLabel(t("filter.to")))
        bar.addWidget(self.date_to)
        bar.addStretch()
        export = QPushButton(t("cust.export"))
        export.setToolTip(t("cust.export_tip"))
        export.clicked.connect(self.export)
        bar.addWidget(export)
        self.layout_.addLayout(bar)
        for sig in (self.all_time.toggled, self.date_from.dateChanged, self.date_to.dateChanged):
            sig.connect(self.refresh)

        box1 = QGroupBox(t("cust.products_title"))
        l1 = QVBoxLayout(box1)
        self.products = make_table([t("col.product"), t("col.name_zh"), t("col.spec"), t("col.variant"),
                                    t("col.total_qty"), t("col.unit"), t("col.revenue"), t("col.price_range"),
                                    t("col.times"), t("col.last_date")], stretch=0)
        self.products.doubleClicked.connect(
            lambda idx: ProductDialog(self.ctx, row_id(self.products, idx.row()), self).exec())
        l1.addWidget(self.products)
        box2 = QGroupBox(t("cust.orders_title"))
        l2 = QVBoxLayout(box2)
        self.orders = QTreeWidget()
        self.orders.setHeaderLabels([t("col.order_or_product"), t("col.name_zh"), t("col.spec"), t("col.qty"),
                                     t("col.unit"), t("col.unit_price"), t("col.amount"), t("col.note")])
        self.orders.setAlternatingRowColors(True)
        self.orders.itemDoubleClicked.connect(self.open_order)
        l2.addWidget(self.orders)
        self.layout_.addWidget(box1, 2)
        self.layout_.addWidget(box2, 3)
        self.add_close()
        self.refresh()

    def edit_info(self):
        from dibekho.ui.customer_form import edit_customer

        if not edit_customer(self.ctx, self, self.customer_id):
            return
        c = queries.customer(self.ctx.conn, self.customer_id)
        self.setWindowTitle(c["name"])
        self.title.setText(c["name"])
        for key, label in self.fields.items():
            label.setText(c[key] or "—")

    def _range(self):
        if self.all_time.isChecked():
            return None, None
        return from_qdate(self.date_from.date()), from_qdate(self.date_to.date())

    def refresh(self):
        self.date_from.setEnabled(not self.all_time.isChecked())
        self.date_to.setEnabled(not self.all_time.isChecked())
        start, end = self._range()
        money = queries.customer_money(self.ctx.conn, self.customer_id, start, end)
        yuan = money["cny"]
        self.money.setText(t("cust.money_value", total=show_both(money["total"] or 0, yuan["total"], money["approx"]),
                             orders=money["orders"],
                             goods=show_both(money["goods"] or 0, yuan["goods"], brackets=False),
                             fees=show_both(money["fees"] or 0, yuan["fees"], brackets=False))
                           + (t("money.returned", returned=show_both(money["returned"], yuan["returned"], brackets=False))
                              if money["returned"] or yuan["returned"] else ""))
        self.unpriced.setText(t("cust.unpriced", count=money["unpriced"]) if money["unpriced"] else "")
        self.unpriced.setVisible(bool(money["unpriced"]))
        prods = queries.customer_products(self.ctx.conn, self.customer_id, start, end)
        fill_table(self.products,
                   [[p["name_vi"], p["name_zh"], p["spec"], p["variant"], num_item(p["total_qty"]), p["unit"],
                     both_item(p["revenue"], p["revenue_cny"], p["revenue_approx"]), _price_ranges(p),
                     num_item(p["times"]),
                     date_item(p["last_date"])] for p in prods],
                   ids=[p["id"] for p in prods])
        self._fill_orders(start, end)

    def _fill_orders(self, start, end):
        """Each order (newest first) with its lines and prices underneath, then its other fees."""
        docs = queries.documents(self.ctx.conn, "delivery", start, end, customer_id=self.customer_id, online=False)
        lines: dict[int, list] = {}
        for ln in queries.customer_lines(self.ctx.conn, self.customer_id, start, end):
            lines.setdefault(ln["document_id"], []).append(ln)
        right = Qt.AlignRight | Qt.AlignVCenter
        self.orders.clear()
        for d in docs:
            head = QTreeWidgetItem([t("cust.order_head", date=fmt_date(d["doc_date"]), code=d["code"]), "", "",
                                    t("cust.order_lines", count=d["line_count"]), "", "",
                                    show_money(d["goods_amount"], d["currency"], d["fx_rate"]), ""])  # goods only
            head.setData(0, Qt.UserRole, d["id"])
            font = head.font(0)
            font.setBold(True)
            for c in (0, 6):
                head.setFont(c, font)
            head.setTextAlignment(6, right)
            for ln in lines.get(d["id"], []):
                name = " · ".join(x for x in (ln["name_vi"], ln["variant"]) if x)
                child = QTreeWidgetItem([name, ln["name_zh"], ln["spec"], fmt_qty(ln["qty"]), ln["unit"],
                                         show_money(ln["unit_price"], ln["currency"], ln["fx_rate"], False),
                                         show_money(ln["amount"], ln["currency"], ln["fx_rate"], False), ln["note"]])
                child.setData(0, Qt.UserRole, d["id"])
                for c in (3, 5, 6):
                    child.setTextAlignment(c, right)
                head.addChild(child)
            if d["fee_amount"]:
                fee = QTreeWidgetItem([t("cust.fees"), "", "", "", "", "",
                                       show_money(d["fee_amount"], d["currency"], d["fx_rate"], False), ""])
                fee.setData(0, Qt.UserRole, d["id"])
                fee.setTextAlignment(6, right)
                head.addChild(fee)
            self.orders.addTopLevelItem(head)
        self.orders.expandAll()
        for c in range(self.orders.columnCount()):
            self.orders.resizeColumnToContents(c)

    def export(self):
        """The orders and products of this customer in the chosen period, with prices, to output/."""
        start, end = self._range()
        label = t("filter.all_time") if start is None else f"{fmt_date(start)} – {fmt_date(end)}"
        name = queries.customer(self.ctx.conn, self.customer_id)["name"]
        safe = "".join(ch if ch.isalnum() else "-" for ch in f"{name}_{label}").strip("-")[:80]
        path = self.ctx.ws.output / f"KhachHang_{safe}_{datetime.now():%Y%m%d-%H%M%S}.xlsx"
        try:
            report.export_customer(path, self.ctx.conn, self.customer_id, start, end, label)
        except PermissionError:
            error(self, t("stats.export_locked"))
            return
        activity.log("export", path.name)
        if ask(self, t("stats.exported", path=str(path))):
            open_path(path)

    def open_order(self, item, _column=0):
        doc_id = item.data(0, Qt.UserRole)
        if doc_id:
            DocumentDialog(self.ctx, doc_id, self).exec()
            self.refresh()


def _price_range(low, high, currency: str = "") -> str:
    """'1.200.000', or '1.100.000 – 1.200.000' when the price changed over the period."""
    if low is None:
        return show_money(None)
    one = show_money(low, currency, approx=False)
    return one if abs(high - low) < 0.005 * max(abs(high), 1) or abs(high - low) < 0.005 \
        else f"{one} – {show_money(high, currency, approx=False)}"


def _price_ranges(p) -> str:
    """The price range of a product a customer buys: the prices in dong and those in yuan apart."""
    if p["min_price_cny"] is None:
        return _price_range(p["min_price"], p["max_price"])
    yuan = _price_range(p["min_price_cny"], p["max_price_cny"], "CNY")
    return yuan if p["min_price"] is None else f"{_price_range(p['min_price'], p['max_price'])} · {yuan}"


# ---- product ---------------------------------------------------------------

class ProductDialog(_Base):
    def __init__(self, ctx: AppContext, product_id: int, parent=None):
        super().__init__(ctx, parent)
        p = queries.product(ctx.conn, product_id)
        self.setWindowTitle(p["name_vi"])
        self.layout_.addWidget(title_label(" — ".join(x for x in (p['name_vi'], p['spec'], p['variant']) if x)))
        form = QFormLayout()
        form.addRow(t("col.code") + ":", QLabel(p["code"]))
        form.addRow(t("col.name_zh") + ":", _selectable(p["name_zh"]))
        form.addRow(t("col.category") + ":", QLabel(p["category"] or "—"))
        stock = QLabel(f"{fmt_qty(p['stock'])} {p['unit']}")
        font = stock.font()
        font.setBold(True)
        font.setPointSize(font.pointSize() + 3)
        stock.setFont(font)
        form.addRow(t("col.stock") + ":", stock)
        form.addRow(t("prod.places") + ":", QLabel(t("prod.places_value_4", main=fmt_qty(p["stock_main"]),
                                                     office=fmt_qty(p["stock_office"]), bn=fmt_qty(p["stock_bn"]),
                                                     online=fmt_qty(p["stock_online"]), unit=p["unit"])))
        if p["stock_note"]:
            note = _selectable(p["stock_note"])
            note.setStyleSheet(f"color: {theme_color('warn')}; font-weight: bold;")
            form.addRow(t("col.stock_note") + ":", note)
        self.layout_.addLayout(form)

        box1 = QGroupBox(t("prod.history_title"))
        l1 = QVBoxLayout(box1)
        self.history = make_table([t("col.date"), t("col.kind"), t("col.doc_code"), t("col.customer"),
                                   t("col.place"), t("col.qty_change"), t("col.balance")], stretch=3)
        rows, ids, colors = [], [], []
        for m in reversed(queries.product_history(ctx.conn, product_id)):
            rows.append([date_item(m["occurred_on"]), t(f"move.{m['kind']}"), m["code"], m["customer_name"],
                         location_name(m["location_id"]), num_item(m["qty"]), num_item(m["balance"])])
            ids.append(m["document_id"])
            colors.append(RED if m["balance"] < 0 else None)
        fill_table(self.history, rows, ids=ids, colors=colors)
        self.history.doubleClicked.connect(
            lambda idx: DocumentDialog(self.ctx, row_id(self.history, idx.row()), self).exec())
        l1.addWidget(self.history)

        box2 = QGroupBox(t("prod.customers_title"))
        l2 = QVBoxLayout(box2)
        self.customers = make_table([t("col.customer"), t("col.total_qty"), t("col.revenue"), t("col.times"),
                                     t("col.last_date")], stretch=0)
        tops = queries.product_top_customers(ctx.conn, product_id)
        fill_table(self.customers,
                   [[c["name"], num_item(c["total_qty"]),
                     both_item(c["revenue"], c["revenue_cny"], c["revenue_approx"]), num_item(c["times"]),
                     date_item(c["last_date"])]
                    for c in tops],
                   ids=[c["id"] for c in tops])
        self.customers.doubleClicked.connect(
            lambda idx: CustomerDialog(self.ctx, row_id(self.customers, idx.row()), self).exec())
        l2.addWidget(self.customers)
        self.layout_.addWidget(box1, 3)
        self.layout_.addWidget(box2, 2)
        self.add_close()


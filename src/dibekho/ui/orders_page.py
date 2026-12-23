"""'Đơn hàng' (all documents with filters) and 'Khách hàng' (customer list)."""

from datetime import date, timedelta

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QPushButton,
    QTabBar,
    QVBoxLayout,
)

from dibekho import db, i18n
from dibekho.core import catalog, deliveries, fx, queries, receipts
from dibekho.core.text import fmt_money
from dibekho.i18n import t
from dibekho.ui import originals
from dibekho.ui.common import (
    date_edit,
    GREY,
    ask,
    error,
    location_name,
    date_item,
    fill_table,
    from_qdate,
    hint_label,
    info,
    make_table,
    both_item,
    money_item,
    num_item,
    reread_whole_note,
    row_id,
    status_text,
)
from dibekho.ui.details import CustomerDialog, DocumentDialog
from dibekho.ui.page import Page

KINDS = ("delivery", "receipt", "stock_count", "transfer", "trial")
# table columns hidden when fixed_kind is set: always blank outside 'delivery'. The goods of a note priced in dong
# and of one priced in yuan stand in two columns (user, 15/11/2026: one column read as one sum)
GOODS_COL, GOODS_CNY_COL, FEES_COL = 6, 7, 8


def _place(d) -> str:
    """Delivery: taken from; receipt: put in; transfer: from → to ('?' while a note waits for its place)."""
    if d["kind"] == "transfer":
        return f"{location_name(d['location_id'])} → {location_name(d['to_location_id'])}"
    if d["kind"] == "delivery" and d["places"] > 1:  # a stock issue note taking from both places
        return t("loc.both")
    if d["kind"] in ("delivery", "receipt"):
        return location_name(d["location_id"]) + ("" if d["location_set"] else " (?)")
    if d["kind"] == "trial":
        return location_name(d["location_id"])
    return ""


class OrdersPage(Page):
    def __init__(self, ctx, fixed_kind: str | None = None, online: bool = False):
        """online: the 'Bán online' tab, the marketplace orders only (they are left out of 'Đơn hàng'),
        and beside them the goods customers sent back from those orders: two lists with nothing in common."""
        fixed_kind = "delivery" if online else fixed_kind
        if online:
            super().__init__(ctx, t("nav.online"), t("online.hint"))
        else:
            super().__init__(ctx, t(f"kind.{fixed_kind}_plural") if fixed_kind else t("nav.orders"), t("orders.hint"))
        self.fixed_kind, self.online = fixed_kind, online
        if online:
            self.view = QTabBar()
            self.view.setExpanding(False)
            for key in ("online.tab_orders", "online.tab_returns"):
                self.view.addTab(t(key))
            self.view.currentChanged.connect(self._show_view)
            self.layout_.addWidget(self.view)
        grid = QGridLayout()
        self.kind = QComboBox()
        for k in KINDS:
            self.kind.addItem(t(f"kind.{k}_plural"), k)
        self.all_time = QCheckBox(t("filter.all_time"))
        self.all_time.setChecked(bool(fixed_kind))  # a transfer/count is rare; don't hide one past 90 days
        today = date.today()
        self.date_from, self.date_to = date_edit(today - timedelta(days=90)), date_edit(today)
        self.customer = QComboBox()
        self.product = QComboBox()
        for combo in (self.customer, self.product):
            combo.setEditable(True)
            combo.setInsertPolicy(QComboBox.NoInsert)
        self.text = QLineEdit()
        self.text.setPlaceholderText(t("online.text_filter" if online else "orders.text_filter"))
        self.text.setClearButtonEnabled(True)
        self.closed = QCheckBox(t("orders.include_cancelled"))
        # which money the order was paid in (user, 15/11/2026: tell the orders in yuan from those in dong)
        self.currency = QComboBox()
        self.currency.addItem(t("orders.currency_all"), "")
        self.currency.addItem(t("orders.currency_vnd"), "VND")
        self.currency.addItem(t("orders.currency_cny"), "CNY")

        self.kind_label = QLabel(t("orders.kind"))
        grid.addWidget(self.kind_label, 0, 0)
        grid.addWidget(self.kind, 0, 1)
        grid.addWidget(QLabel(t("filter.from")), 0, 2)
        grid.addWidget(self.date_from, 0, 3)
        grid.addWidget(QLabel(t("filter.to")), 0, 4)
        grid.addWidget(self.date_to, 0, 5)
        grid.addWidget(self.all_time, 0, 6)
        self.customer_label = QLabel(t("col.customer"))
        grid.addWidget(self.customer_label, 1, 0)
        grid.addWidget(self.customer, 1, 1, 1, 2)
        grid.addWidget(QLabel(t("col.product")), 1, 3)
        grid.addWidget(self.product, 1, 4, 1, 2)
        grid.addWidget(self.closed, 1, 6)
        grid.addWidget(self.text, 2, 0, 1, 5)
        self.currency_label = QLabel(t("col.currency"))
        grid.addWidget(self.currency_label, 2, 5, Qt.AlignRight)
        grid.addWidget(self.currency, 2, 6)
        grid.setColumnStretch(2, 1)
        grid.setColumnStretch(5, 1)
        self.layout_.addLayout(grid)

        if fixed_kind:
            self.kind.setCurrentIndex(max(self.kind.findData(fixed_kind), 0))
            for w in (self.kind_label, self.kind, self.customer_label, self.customer, self.currency_label,
                      self.currency):
                w.setVisible(False)

        top = QHBoxLayout()
        self.count = QLabel()
        top.addWidget(self.count, 1)
        if online:
            self.new_order = new = QPushButton(t("online.new"))
            new.clicked.connect(self.new_online_order)
            self.edit_return = QPushButton(t("receipts.edit_selected"))
            self.edit_return.clicked.connect(self.edit_return_selected)
            self.edit_return.hide()
            back = QPushButton(t("online.return_new"))
            back.clicked.connect(self.new_online_return)
            self.whole_return = QPushButton(t("online.return_all"))
            self.whole_return.setToolTip(t("online.return_all_tip"))
            self.whole_return.clicked.connect(self.return_selected)
            for b in (self.edit_return, self.whole_return, new, back):
                top.addWidget(b)
        if fixed_kind == "transfer":
            edit = QPushButton(t("transfer.edit_selected"))
            edit.clicked.connect(self.edit_transfer_selected)
            top.addWidget(edit)
        # the original files of the chosen orders, from the cloud (user, 27/11/2026)
        self.download_button = QPushButton(t("btn.download_original"))
        self.download_button.setToolTip(t("originals.tip"))
        self.download_button.clicked.connect(self.download_selected)
        self.download_button.hide()  # _load shows it on the delivery list of a signed-in owner
        top.addWidget(self.download_button)
        self.layout_.addLayout(top)
        self.table = make_table([t("col.date"), t("col.doc_code"), t("online.platform" if online else "col.customer"),
                                 t("online.ref" if online else "col.place"),
                                 t("col.lines"), t("col.total_qty"), t("col.goods_vnd"), t("col.goods_cny"), t("col.fees"),
                                 t("col.status"), t("col.file"), *([t("online.company")] if online else [])], stretch=2)
        if online:  # shown beside the marketplace; the column numbers stay those of the other lists
            self.table.horizontalHeader().moveSection(self.table.columnCount() - 1, 3)
        self.table.setSelectionMode(self.table.SelectionMode.ExtendedSelection)  # several orders to download at once
        self.table.doubleClicked.connect(self.open_doc)
        self.table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._context_menu)
        if fixed_kind:
            for col in (FEES_COL,) if online else (GOODS_COL, GOODS_CNY_COL, FEES_COL):
                self.table.setColumnHidden(col, True)
        self.layout_.addWidget(self.table)

        for sig in (self.kind.currentIndexChanged, self.all_time.toggled, self.date_from.dateChanged,
                    self.date_to.dateChanged, self.customer.currentIndexChanged, self.product.currentIndexChanged,
                    self.text.textChanged, self.closed.toggled, self.currency.currentIndexChanged):
            sig.connect(self._load)

    def _show_view(self, i: int):
        """Bán online: the orders (0) or the returns (1)."""
        self.edit_return.setVisible(i == 1)
        self.new_order.setVisible(i == 0)
        self.whole_return.setVisible(i == 0)
        self.kind.setCurrentIndex(self.kind.findData("receipt" if i == 1 else "delivery"))  # loads the list

    def refresh(self):
        conn = self.ctx.conn
        for combo, items in (
            (self.customer, [(c["name"], c["id"]) for c in queries.customers(conn)]),
            (self.product, [(catalog.long_label(p), p["id"]) for p in catalog.products(conn, True)]),
        ):
            current = combo.currentData()
            combo.blockSignals(True)
            combo.clear()
            combo.addItem(t("filter.all"), None)
            for text, value in items:
                combo.addItem(text, value)
            combo.setCurrentIndex(max(combo.findData(current), 0))
            combo.blockSignals(False)
        self._load()

    def _load(self):
        all_time = self.all_time.isChecked()
        self.date_from.setEnabled(not all_time)
        self.date_to.setEnabled(not all_time)
        start = None if all_time else from_qdate(self.date_from.date())
        end = None if all_time else from_qdate(self.date_to.date())
        docs = queries.documents(
            self.ctx.conn, self.kind.currentData(), start, end,
            customer_id=self.customer.currentData(), product_id=self.product.currentData(),
            include_closed=self.closed.isChecked(), text=self.text.text().strip(),
            online=self.online if self.kind.currentData() in ("delivery", "receipt") else None,
        )
        self.download_button.setVisible(self.kind.currentData() == "delivery" and originals.allowed(self.ctx.cfg))
        if self.online and self.kind.currentData() == "delivery":  # all sent back: it stands under 'Khách trả lại'
            gone = receipts.returned_orders(self.ctx.conn)
            docs = [d for d in docs if d["id"] not in gone]
        want = self.currency.currentData() if self.kind.currentData() == "delivery" else ""
        if want:
            docs = [d for d in docs if (d["currency"] == "CNY") == (want == "CNY")]
        rows, colors = [], []
        for d in docs:
            sale, cur, rate = d["kind"] == "delivery" or self.online, d["currency"], d["fx_rate"]
            yuan = cur == "CNY"
            rows.append([date_item(d["doc_date"]), d["code"],
                         (d["platform"] or d["customer_name"]) if self.online else d["customer_name"],
                         d["ref_code"] if self.online else _place(d),
                         num_item(d["line_count"]),
                         num_item(d["total_qty"]),
                         money_item(d["goods_amount"], cur, rate) if sale and not yuan else "",
                         money_item(d["goods_amount"], cur, rate) if sale and yuan else "",
                         money_item(d["fee_amount"], cur, rate, approx=False) if sale and d["fee_amount"] else "",
                         status_text(d["status"]), d["source_file"],
                         *([d["customer_name"] if d["platform"] else ""] if self.online else [])])
            colors.append(GREY if d["status"] != "active" else None)
        fill_table(self.table, rows, ids=[d["id"] for d in docs])
        for r, color in enumerate(colors):
            if color is not None:
                for c in range(self.table.columnCount()):
                    self.table.item(r, c).setForeground(color)
        if self.online:  # the two currencies are never added together; cancelled orders are not money
            sums = {cny: sum(d["goods_amount"] or 0 for d in docs
                             if d["status"] == "active" and (d["currency"] == "CNY") == cny) for cny in (False, True)}
            key = "online.count" if self.kind.currentData() == "delivery" else "online.return_count"
            self.count.setText(t(key, count=len(docs), vnd=fmt_money(sums[False]),
                                 cny=fx.cny_text(sums[True], i18n.language())))
        else:
            self.count.setText(t("orders.count", count=len(docs)))

    def new_online_order(self):
        from dibekho.ui.issue_form import open_issue_form

        if open_issue_form(self.ctx, self, online=True) is not None:
            self.ctx.notify()

    def new_online_return(self):
        from dibekho.ui.receipt_form import open_receipt_form

        if open_receipt_form(self.ctx, self, online=True) is not None:
            self.view.setCurrentIndex(1)  # show what was just recorded
            self._load()

    def return_selected(self):
        from dibekho.ui.receipt_form import open_whole_return

        rows = self.table.selectionModel().selectedRows()
        if len(rows) != 1:
            error(self, t("online.return_select_one"))
            return
        data = receipts.whole_return(self.ctx.conn, row_id(self.table, rows[0].row()), date.today())
        if data is None:
            error(self, t("online.return_nothing"))
            return
        if open_whole_return(self.ctx, self, data) is not None:
            self.view.setCurrentIndex(1)
            self._load()

    def edit_return_selected(self):
        from dibekho.ui.receipt_form import open_receipt_form

        rows = self.table.selectionModel().selectedRows()
        if not rows:
            error(self, t("orders.select_first"))
            return
        doc_id = row_id(self.table, rows[0].row())
        if self.ctx.conn.execute("SELECT status FROM documents WHERE id = ?", (doc_id,)).fetchone()[0] != "active":
            error(self, t("receipts.not_active"))
            return
        if open_receipt_form(self.ctx, self, doc_id):
            self._load()

    def download_selected(self):
        ids = [row_id(self.table, i.row()) for i in sorted(self.table.selectionModel().selectedRows(),
                                                           key=lambda i: i.row())]
        if not ids:
            error(self, t("originals.select_first"))
            return
        orders = {}
        for doc_id in ids:
            d = self.ctx.conn.execute("SELECT code, source_hash FROM documents WHERE id = ?", (doc_id,)).fetchone()
            if d["source_hash"] and deliveries.original_copy(self.ctx.ws, d["source_hash"]) is None:
                orders.setdefault(d["source_hash"], d["code"])
        if not orders:
            info(self, t("originals.have_all"))
            return
        wanted = list(orders.items())

        def then(result):
            if result is None:
                error(self, t("originals.offline"))
            elif result.absent or result.failed:
                error(self, originals.summary(result, wanted))
            else:
                info(self, originals.summary(result, wanted))

        originals.download(self, self.ctx, wanted, then)

    def open_doc(self, idx):
        DocumentDialog(self.ctx, row_id(self.table, idx.row()), self).exec()

    def _context_menu(self, pos):
        idx = self.table.indexAt(pos)
        if not idx.isValid():
            return
        doc_id = row_id(self.table, idx.row())
        row = self.ctx.conn.execute("SELECT kind, status FROM documents WHERE id = ?", (doc_id,)).fetchone()
        if row is None or row["kind"] != "delivery" or row["status"] != "active":
            return
        menu = QMenu(self)
        menu.addAction(t("btn.reread_doc"), lambda: self._reread(doc_id))
        menu.exec(self.table.viewport().mapToGlobal(pos))

    def _reread(self, doc_id):
        if reread_whole_note(self.ctx, self, doc_id):
            self._load()

    def edit_transfer_selected(self):
        rows = self.table.selectionModel().selectedRows()
        if not rows:
            error(self, t("orders.select_first"))
            return
        doc_id = row_id(self.table, rows[0].row())
        status = self.ctx.conn.execute("SELECT status FROM documents WHERE id = ?", (doc_id,)).fetchone()[0]
        if status != "active":
            error(self, t("orders.not_active"))
            return
        from dibekho.ui.count_page import open_transfer_dialog

        if open_transfer_dialog(self.ctx, self, doc_id):
            self._load()


class CustomersPage(Page):
    def __init__(self, ctx):
        super().__init__(ctx, t("nav.customers"), t("customers.hint"))
        bar = QHBoxLayout()
        self.text = QLineEdit()
        self.text.setPlaceholderText(t("customers.filter"))
        self.text.setClearButtonEnabled(True)
        self.text.textChanged.connect(self.refresh)
        bar.addWidget(self.text, 1)
        merge = QPushButton(t("cust.merge_button"))
        merge.setToolTip(t("cust.merge_tip"))
        merge.clicked.connect(self.merge_selected)
        bar.addWidget(merge)
        self.layout_.addLayout(bar)
        self.table = make_table([t("col.customer"), t("col.contact"), t("col.phone"), t("col.address"),
                                 t("col.orders"), t("col.revenue"), t("col.first_order"), t("col.last_order"),
                                 t("col.tax_code"), t("col.email")],
                                stretch=3)
        self.table.setSelectionMode(self.table.SelectionMode.ExtendedSelection)
        self.table.doubleClicked.connect(
            lambda idx: (CustomerDialog(self.ctx, row_id(self.table, idx.row()), self).exec(), self.refresh()))
        self.layout_.addWidget(self.table)

    def refresh(self):
        rows = queries.customers(self.ctx.conn, self.text.text().strip())
        fill_table(self.table,
                   [[c["name"], c["contact"], c["phone"], c["address"], num_item(c["order_count"]),
                     both_item(c["revenue"], c["revenue_cny"], c["revenue_approx"]),
                     date_item(c["first_order"]), date_item(c["last_order"]), c["tax_code"], c["email"]]
                    for c in rows],
                   ids=[c["id"] for c in rows])

    def merge_selected(self):
        rows = sorted({idx.row() for idx in self.table.selectionModel().selectedRows()})
        if len(rows) < 2:
            error(self, t("cust.merge_select_first"))
            return
        picked = [(row_id(self.table, r), self.table.item(r, 0).text(), self.table.item(r, 4).key)
                 for r in rows]
        dlg = _MergeCustomersDialog(self, picked)
        if dlg.exec() != QDialog.Accepted:
            return
        name = dlg.name()
        if not name:
            error(self, t("cust.merge_need_name"))
            return
        listing = "\n".join(f"• {n} ({t('cust.merge_order_count', count=int(c))})" for _, n, c in picked)
        if not ask(self, t("cust.merge_confirm", count=len(picked), name=name, names=listing)):
            return
        self.ctx.log_action("customers_merged")
        with db.transaction(self.ctx.conn):
            catalog.merge_customers(self.ctx.conn, [cid for cid, _, _ in picked], name)
        self.refresh()
        info(self, t("cust.merge_saved"))


class _MergeCustomersDialog(QDialog):
    """Pick the shared name the selected customers will be merged into (an existing customer, or a new one
    such as 'Văn phòng DiBeKho')."""

    def __init__(self, parent, picked: list[tuple[int, str, float]]):
        super().__init__(parent)
        self.setWindowTitle(t("cust.merge_title"))
        lay = QVBoxLayout(self)
        lay.addWidget(hint_label(t("cust.merge_hint")))
        listing = QLabel("\n".join(f"• {n} ({t('cust.merge_order_count', count=int(c))})" for _, n, c in picked))
        listing.setWordWrap(True)
        lay.addWidget(listing)
        form = QHBoxLayout()
        form.addWidget(QLabel(t("cust.merge_name_label")))
        self.combo = QComboBox()
        self.combo.setEditable(True)
        self.combo.setInsertPolicy(QComboBox.NoInsert)
        for _, n, _ in picked:
            self.combo.addItem(n)
        self.combo.setCurrentText("")
        self.combo.lineEdit().setPlaceholderText(t("cust.merge_name_placeholder"))
        form.addWidget(self.combo, 1)
        lay.addLayout(form)
        box = QDialogButtonBox()
        box.addButton(t("btn.save"), QDialogButtonBox.AcceptRole)
        box.addButton(t("btn.cancel"), QDialogButtonBox.RejectRole)
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        lay.addWidget(box)

    def name(self) -> str:
        return self.combo.currentText().strip()

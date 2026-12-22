from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QCheckBox, QComboBox, QFrame, QHBoxLayout, QLabel, QLineEdit, QPushButton

from dibekho.core import catalog, costs
from dibekho.core.stock import is_low, low_stock_default, stock_table
from dibekho.core.text import fmt_qty, matches_words
from dibekho.i18n import t
from dibekho.ui import cost_switch
from dibekho.ui.catalog_import import start_catalog_import
from dibekho.ui.common import (
    ORANGE,
    RED,
    PinBar,
    date_item,
    fill_table,
    make_table,
    num_item,
    only_editable,
    row_id,
    save_stock_note,
    theme_color,
)
from dibekho.ui.details import ProductDialog
from dibekho.ui.page import Page

# Tồn kho (the total) sticks to the left edge once scrolled past, so the detail-by-place columns near the end can
# be reached without losing sight of the running total -- see FrozenColumns(sticky=True). The user may pin Mã, the
# Vietnamese name and the Chinese name as well, to read a name across to its numbers (customer, 30/11/2026).
CODE, NAME, ZH, SPEC, VARIANT, CATEGORY, UNIT, STOCK, VALUE, NOTE, MAIN, OFFICE, BAC_NINH, ONLINE, LAST_OUT = range(15)
# the columns the user may pin: (key in config.json, column, label of its tick box, no extra width cap: refresh() caps)
PINNABLE = [("code", CODE, "col.code", None), ("name", NAME, "stock.pin_name", None), ("zh", ZH, "col.name_zh", None)]


def _narrow(key: str) -> str:
    """A title on two lines: the columns the user looks at least take as little room as they can (30/11/2026)."""
    return t(key).replace(" ", "\n", 1)


class StockPage(Page):
    def __init__(self, ctx):
        super().__init__(ctx, t("nav.stock"), t("stock.hint_4"))
        bar = QHBoxLayout()
        self.filter = QLineEdit()
        self.filter.setPlaceholderText(t("stock.filter"))
        self.filter.setClearButtonEnabled(True)
        self.filter.textChanged.connect(self.refresh)
        self.category = QComboBox()
        self.category.currentIndexChanged.connect(self.refresh)
        self.only_low = QCheckBox(t("stock.only_low"))
        self.only_low.toggled.connect(self.refresh)
        bar.addWidget(self.filter, 3)
        bar.addWidget(QLabel(t("col.category") + ":"))
        bar.addWidget(self.category, 1)
        bar.addWidget(self.only_low)
        self.layout_.addLayout(bar)

        pin_at = self.layout_.count()  # the tick boxes go here once the table they pin exists

        # shown only while the catalog is empty (first start)
        self.empty = QFrame()
        self.empty.setStyleSheet(f"QFrame {{ background: {theme_color('banner')}; border-radius: 6px; }}")
        empty_lay = QHBoxLayout(self.empty)
        empty_text = QLabel(t("stock.empty_hint"))
        empty_text.setWordWrap(True)
        empty_lay.addWidget(empty_text, 1)
        empty_btn = QPushButton(t("catalog.import_btn"))
        empty_btn.clicked.connect(lambda: start_catalog_import(self.ctx, self))
        empty_lay.addWidget(empty_btn)
        self.layout_.addWidget(self.empty)

        # products running low: order more
        self.alarm = QLabel()
        self.alarm.setWordWrap(True)
        self.alarm.setStyleSheet(f"QLabel {{ background: {ORANGE.name()}; color: {theme_color('warn')}; "
                                 "font-weight: bold; border-radius: 6px; padding: 6px; }}")
        self.layout_.addWidget(self.alarm)

        self.summary = QLabel()
        self.layout_.addWidget(self.summary)
        # the owner: what the stock on the rows shown is worth at the latest import prices
        self.total = QLabel()
        f = self.total.font()
        f.setPointSize(f.pointSize() + 2)
        self.total.setFont(f)
        self.total.setWordWrap(True)
        self.total.setToolTip(t("cost.stock_tip"))
        self.layout_.addWidget(self.total)
        self.costs = cost_switch.CostSwitch(ctx)
        self.layout_.addWidget(self.costs)
        self.table = make_table([t("col.code"), t("col.product"), t("col.name_zh"), t("col.spec"),
                                 t("col.variant"), _narrow("col.category"), t("col.unit"), t("col.stock"),
                                 _narrow("col.stock_value"),
                                 t("col.stock_note"), t("loc.main"), t("loc.office"), t("loc.office_bn"),
                                 t("loc.online"), t("col.last_out")], stretch=None)
        self.table.setEditTriggers(self.table.EditTrigger.DoubleClicked | self.table.EditTrigger.EditKeyPressed
                                   | self.table.EditTrigger.AnyKeyPressed)
        self.table.doubleClicked.connect(self._open)
        self.table.itemChanged.connect(self._note_edited)
        self.layout_.addWidget(self.table)
        # the pinned names line up in the table's order, Tồn after them
        pin_bar = PinBar(ctx, self.table, "pinned_columns", PINNABLE, always=(STOCK,))
        self.pins, self.pin_boxes = pin_bar.panes, pin_bar.boxes
        self.layout_.insertWidget(pin_at, pin_bar)

    def refresh(self):
        current = self.category.currentData()
        self.category.blockSignals(True)
        self.category.clear()
        self.category.addItem(t("filter.all"), None)
        for c in catalog.categories(self.ctx.conn):
            self.category.addItem(c, c)
        idx = self.category.findData(current)
        self.category.setCurrentIndex(max(idx, 0))
        self.category.blockSignals(False)

        needle = self.filter.text().strip()
        category = self.category.currentData()
        default = low_stock_default(self.ctx.conn)
        rows, ids, colors = [], [], []
        low = negative = 0
        priced = cost_switch.shown(self.ctx)
        newest = costs.latest(self.ctx.conn) if priced else {}
        worth = []  # (stock, unit cost, currency) of the rows shown
        for p in stock_table(self.ctx.conn):
            if category and p["category"] != category:
                continue
            haystack = f"{p['code']} {p['name_vi']} {p['name_zh']} {p['spec']} {p['variant']}"
            if needle and not matches_words(needle, haystack):
                continue
            color = None
            if p["stock"] < 0:
                color, negative = RED, negative + 1
            elif is_low(p["stock"], default):
                color, low = ORANGE, low + 1
            if self.only_low.isChecked() and color is None:
                continue
            cost, currency = newest.get(p["id"], (None, ""))
            worth.append((p["stock"], cost, currency))
            rows.append([p["code"], p["name_vi"], p["name_zh"], p["spec"], p["variant"], p["category"], p["unit"],
                         num_item(p["stock"]), self._value(p["stock"], cost, currency), p["stock_note"],
                         num_item(p["stock_main"]), num_item(p["stock_office"]), num_item(p["stock_bn"]),
                         num_item(p["stock_online"]), date_item(p["last_out"])])
            ids.append(p["id"])
            colors.append(color)
        self.table.blockSignals(True)
        fill_table(self.table, rows, ids=ids, colors=colors)
        only_editable(self.table, {NOTE})
        header = self.table.horizontalHeader()
        for r in range(self.table.rowCount()):  # real names can be long; always show the rest on hover
            for col in (NAME, ZH, SPEC, VARIANT, CATEGORY):
                item = self.table.item(r, col)
                item.setToolTip(item.text())
        # capped so real (long) product names don't balloon the table width on their own
        for col, width in ((NAME, 180), (ZH, 150), (SPEC, 100), (VARIANT, 90), (UNIT, 60),
                           (CATEGORY, header.sectionSizeHint(CATEGORY))):  # its title; hover to read a group in full
            self.table.setColumnWidth(col, min(self.table.columnWidth(col), width))
        self.table.setColumnWidth(NOTE, 160)  # long notes: elided, hover to read in full
        self.table.blockSignals(False)
        self.empty.setVisible(not catalog.products(self.ctx.conn, include_inactive=True))
        self.alarm.setText(t("stock.alarm_banner", count=low, level=fmt_qty(default)))
        self.alarm.setVisible(bool(low))
        self.summary.setText(t("stock.summary", count=len(rows), low=low, negative=negative))
        self.table.setColumnHidden(VALUE, not priced)
        total = costs.stock_total(worth)
        self.costs.sync({currency for _q, cost, currency in worth if cost is not None} if priced else set())
        self.total.setVisible(priced)
        self.total.setText(cost_switch.total_text(self.ctx, "cost.stock_total", total, "cost.unpriced_products"))

    def _value(self, stock, cost, currency):
        """What the stock of a product is worth; hover to see its import price (no column of its own, 30/11/2026)."""
        cell = cost_switch.item(self.ctx, costs.amount(stock, cost), currency)
        if cost is not None:
            cell.setToolTip(t("stock.cost_tip", price=cost_switch.item(self.ctx, cost, currency).text()))
        return cell

    def _open(self, idx):
        if idx.column() != NOTE:  # the note cell is typed into instead
            ProductDialog(self.ctx, row_id(self.table, idx.row()), self).exec()

    def _note_edited(self, item):
        # the table is rebuilt after the edit is committed, not inside it (the edited item would be replaced)
        if item.column() == NOTE and save_stock_note(self.ctx, row_id(self.table, item.row()), item.text(),
                                                     notify=False):
            QTimer.singleShot(0, self.ctx.notify)

"""Values as the screens show them (dates, quantities, amounts) and the table cells holding them."""

from datetime import date

from PySide6.QtCore import QDate, Qt
from PySide6.QtWidgets import (
    QTableWidgetItem,
)

from dibekho import i18n
from dibekho.core import fx
from dibekho.core.text import fmt_qty
from dibekho.i18n import t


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


def status_text(status: str) -> str:
    return t(f"status.{status}")


def kind_text(kind: str) -> str:
    return t(f"kind.{kind}")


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

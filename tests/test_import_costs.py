"""Import prices (giá nhập, the owner 29/11/2026): app migration 014, core/costs, receipts.save / load."""

from datetime import date

from dibekho import db
from dibekho.core import catalog, costs, receipts, reset
from dibekho.core.receipts import RETURN, SUPPLIER, ReceiptInput, ReceiptLineInput


def _products(conn, n=2):
    with db.transaction(conn):
        return [catalog.create_product(conn, f"Keo {x}", spec="15kg", unit="thùng") for x in "ABCD"[:n]]


def _in(conn, day, lines, currency="VND", replaces=None, source=SUPPLIER):
    data = ReceiptInput(date(2026, 11, day), source, supplier_name="Cửa khẩu", customer_name="Khách A",
                        cost_currency=currency, lines=[ReceiptLineInput(q, p, unit_cost=c) for p, q, c in lines])
    return receipts.save(conn, data, replaces=replaces)


def _of(conn, doc):
    return [(c, cur) for _line, c, cur, _amount in costs.receipt_lines(conn, doc)]


def test_a_receipt_keeps_its_prices_in_its_own_currency(conn):
    a, b = _products(conn)
    doc = _in(conn, 1, [(a, 10, 12.5), (b, 4, None)], "CNY")
    assert _of(conn, doc) == [(12.5, "CNY"), (None, "CNY")]
    total = costs.receipt_total(conn, doc)
    assert total.sums == {"CNY": 125.0} and total.unpriced == 1
    loaded = receipts.load(conn, doc)
    assert loaded.cost_currency == "CNY" and [ln.unit_cost for ln in loaded.lines] == [12.5, None]
    assert conn.execute("SELECT COUNT(*) FROM document_lines WHERE unit_price IS NOT NULL").fetchone()[0] == 0


def test_nothing_typed_writes_nothing(conn):
    a, _b = _products(conn)
    _in(conn, 1, [(a, 10, None)])
    assert conn.execute("SELECT COUNT(*) FROM receipt_costs").fetchone()[0] == 0


def test_latest_price_follows_the_date_goods_came_not_the_order_of_typing(conn):
    a, b = _products(conn)
    old = _in(conn, 1, [(a, 10, None), (b, 1, 7)])
    _in(conn, 20, [(a, 5, 120)], "USD")
    _in(conn, 25, [(a, 5, None)])  # newer, left blank: not a price of 0
    _in(conn, 1, [(a, 10, 90), (b, 1, 7)], replaces=old)  # the old one filled in later
    assert costs.latest(conn) == {a: (120, "USD"), b: (7, "VND")}


def test_same_day_the_higher_receipt_number_wins_even_after_an_edit(conn):
    a, _b = _products(conn)
    first = _in(conn, 3, [(a, 1, 100)])
    _in(conn, 3, [(a, 1, 200)])
    _in(conn, 3, [(a, 1, 150)], replaces=first)
    assert costs.latest(conn)[a] == (200, "VND")


def test_an_editor_who_cannot_see_prices_does_not_lose_them(conn):
    a, b = _products(conn)
    doc = _in(conn, 1, [(a, 10, 3), (b, 2, 4)], "USD")
    # a staff machine: no currency, no prices; the quantities change and the lines are in another order
    edited = _in(conn, 1, [(b, 5, None), (a, 6, None)], None, replaces=doc)
    assert _of(conn, edited) == [(4, "USD"), (3, "USD")]
    twice = _in(conn, 1, [(a, 6, None)], None, replaces=edited)
    assert _of(conn, twice) == [(3, "USD")]
    # the owner opens it and clears the price: it stays cleared
    cleared = _in(conn, 1, [(a, 6, None)], "USD", replaces=twice)
    assert _of(conn, cleared) == [(None, "USD")] and costs.latest(conn) == {}


def test_a_return_is_valued_at_the_latest_price_and_never_sets_it(conn):
    a, _b = _products(conn)
    _in(conn, 1, [(a, 10, 50)])
    back = _in(conn, 9, [(a, 2, 999)], source=RETURN)
    assert _of(conn, back) == [(50, "VND")]
    assert costs.latest(conn)[a] == (50, "VND")


def test_stock_total_keeps_currencies_apart_and_leaves_negative_stock_out(conn):
    total = costs.stock_total([(10, 2.0, "USD"), (3, 100.0, "VND"), (-5, 100.0, "VND"), (4, None, ""), (0, None, "")])
    assert total.sums == {"USD": 20.0, "VND": 300.0} and total.unpriced == 1


def test_merging_two_products_keeps_the_prices_and_a_reset_removes_them(conn, ws):
    a, b = _products(conn)
    doc = _in(conn, 1, [(b, 10, 8)])
    with db.transaction(conn):
        catalog.merge_products(conn, a, b)
    assert costs.latest(conn) == {a: (8, "VND")} and _of(conn, doc) == [(8, "VND")]
    reset.reset_stock(conn, ws)
    assert conn.execute("SELECT COUNT(*) FROM receipt_costs").fetchone()[0] == 0

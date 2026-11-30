"""Products used most and goods to order (core/advice.py; made-up data)."""

from datetime import date, timedelta

from dibekho import db
from dibekho.core import advice, catalog
from dibekho.core.stock import Line, close_document, insert_document, record_trial_use, stock_count

TODAY = date(2026, 11, 30)


def _product(conn, name):
    return catalog.create_product(conn, name, "", "", unit="thùng")


def _sell(conn, pid, qty, days_ago, customer=None):
    code = str(1 + conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0])  # one order number each
    return insert_document(conn, "delivery", TODAY - timedelta(days=days_ago), [Line(pid, qty)], code=code,
                           code_norm=code, customer_id=customer)


def test_frequent_puts_the_customer_first_then_everyone(conn):
    with db.transaction(conn):
        a, b, c, old, off = (_product(conn, n) for n in ("A", "B", "C", "Cũ", "Ngừng"))
        conn.execute("INSERT INTO customers(id, name) VALUES (1, 'Khách Mẫu')")
        for i in range(3):
            _sell(conn, a, 1, i)
        _sell(conn, b, 100, 1)  # the number of orders counts, not the quantity
        _sell(conn, c, 1, 5, customer=1)
        _sell(conn, old, 1, 90)  # 91 days with today: outside
        for i in range(5):
            _sell(conn, off, 1, i)
        conn.execute("UPDATE products SET active = 0 WHERE id = ?", (off,))
        close_document(conn, _sell(conn, b, 1, 1))
        close_document(conn, _sell(conn, b, 1, 1))
    assert advice.frequent(conn, today=TODAY) == [a, b, c]
    assert advice.frequent(conn, "Khách Mẫu", TODAY) == [c, a, b]
    assert advice.frequent(conn, "Không có", TODAY) == [a, b, c]


def test_at_most_ten_are_offered(conn):
    with db.transaction(conn):
        for i in range(12):
            _sell(conn, _product(conn, f"P{i}"), 1, 1)
    assert len(advice.frequent(conn, today=TODAY)) == advice.FREQUENT


def test_goods_to_order_from_the_speed_they_sell(conn):
    with db.transaction(conn):
        slow, fast, out, enough, unsold = (_product(conn, n) for n in ("Chậm", "Nhanh", "Hết", "Đủ", "Chưa bán"))
        start = TODAY - timedelta(days=200)
        stock_count(conn, start, {slow: 60, fast: 110, out: 45, enough: 500, unsold: 5})
        _sell(conn, slow, 1, 150)   # sold for a long time: over 90 days
        _sell(conn, slow, 44, 10)   # 15 left, 44 in 90 days
        _sell(conn, fast, 90, 9)    # 10 days only: over 30 days, 3 a day; 20 left
        _sell(conn, out, 45, 89)    # the first of the 90 days
        _sell(conn, enough, 90, 80)
        record_trial_use(conn, TODAY, 1, [Line(unsold, 4)])  # not a sale
    tips = {tip.product_id: tip for tip in advice.to_order(conn, TODAY)}
    assert [tip.product_id for tip in advice.to_order(conn, TODAY)] == [out, fast, slow]
    assert (tips[fast].stock, tips[fast].days_left, tips[fast].quantity) == (20, 6, 250)
    assert (tips[out].days_left, tips[out].quantity) == (0, 45)
    assert (tips[slow].days_left, tips[slow].quantity) == (30, 29)


def test_returns_and_cancelled_notes_do_not_count_as_sold(conn):
    with db.transaction(conn):
        p = _product(conn, "Hàng")
        _sell(conn, p, 30, 89)
        close_document(conn, _sell(conn, p, 500, 5))
        back = insert_document(conn, "receipt", TODAY, [Line(p, 10)])
        conn.execute("UPDATE documents SET receipt_source = 'return' WHERE id = ?", (back,))
        insert_document(conn, "receipt", TODAY, [Line(p, 5)])  # goods in from the supplier
    (tip,) = advice.to_order(conn, TODAY)
    assert (tip.sold, tip.stock, tip.quantity) == (20, -15, 35)

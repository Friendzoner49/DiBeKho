"""Orders read after a stock count that had already counted their goods: keep the count, or subtract them too."""

from datetime import date

from dibekho import db
from dibekho.core.stock import stock_count, stock_levels


COUNT_CHECKED_KEY = "count_checked"  # meta: notes (by file hash) the user decided about after a stock count


def _checked(conn) -> list[str]:
    return [x for x in db.get_meta(conn, COUNT_CHECKED_KEY, "").split(",") if x]


def count_conflicts(conn) -> list:
    """Orders dated on or before a stock count but first read into the app after that count. If their goods
    had already left when the shelf was counted, the count includes them and the order subtracts them a
    second time. Only orders whose place is chosen (that is where the goods were taken from). One row per
    order, with the latest such count; orders the user already decided about are left out."""
    checked, seen, result = set(_checked(conn)), set(), []
    for r in _conflicts_of(conn):
        if r["id"] not in seen and (r["source_hash"] or f"#{r['id']}") not in checked:
            seen.add(r["id"])
            result.append(r)
    return result


def _conflicts_of(conn, doc_id: int | None = None) -> list:
    """(order, count) pairs as described in count_conflicts, latest count first; one order or all."""
    return conn.execute(
        """
        SELECT d.id, d.code, d.doc_date, d.source_hash, COALESCE(cu.name, '') AS customer,
               c.id AS count_id, c.doc_date AS count_date
        FROM documents d
        JOIN documents c ON c.kind = 'stock_count' AND c.status = 'active' AND c.doc_date >= d.doc_date
        LEFT JOIN customers cu ON cu.id = d.customer_id
        WHERE d.kind = 'delivery' AND d.status = 'active' AND d.location_set = 1
          AND c.created_at < {_FIRST_IN}
          -- the count covered where the goods were taken from: that place, or the total
          AND EXISTS (SELECT 1 FROM stock_movements m JOIN document_lines cl ON cl.product_id = m.product_id
                      AND (cl.location_id IS NULL OR cl.location_id = m.location_id)
                      WHERE m.document_id = d.id AND m.kind = 'delivery_out' AND cl.document_id = c.id)
          AND (? IS NULL OR d.id = ?)
        ORDER BY d.doc_date, d.id, c.doc_date DESC, c.id DESC
        """.format(_FIRST_IN=_FIRST_IN), (doc_id, doc_id)
    ).fetchall()


# when an order first came into the app (a note read again or edited later keeps its first time)
_FIRST_IN = """(SELECT MIN(x.created_at) FROM documents x WHERE x.kind = 'delivery' AND x.code_norm = d.code_norm
                AND (x.source_hash = d.source_hash OR x.customer_id IS d.customer_id))"""


def _mark_checked(conn, doc_id: int) -> None:
    doc = conn.execute("SELECT source_hash FROM documents WHERE id = ?", (doc_id,)).fetchone()
    key = doc["source_hash"] or f"#{doc_id}"
    checked = _checked(conn)
    if key not in checked:
        db.set_meta(conn, COUNT_CHECKED_KEY, ",".join(checked + [key]))


def keep_counted(conn, doc_id: int) -> None:
    """'The count was right': give back exactly this order's quantities, product by product and place by
    place, wherever a count made before the order came in already saw the goods gone (that place counted, or
    the total). The correction is a count adjustment dated on the earliest such count, so receipts, other
    orders and decisions made since stay as they are, and later counts line up by themselves."""
    code = conn.execute("SELECT code FROM documents WHERE id = ?", (doc_id,)).fetchone()["code"]
    rows = conn.execute(
        f"""
        SELECT m.product_id, m.location_id, SUM(m.qty) AS qty,
               (SELECT MIN(c.doc_date) FROM documents c JOIN document_lines cl ON cl.document_id = c.id
                WHERE c.kind = 'stock_count' AND c.status = 'active' AND c.doc_date >= d.doc_date
                  AND c.created_at < {_FIRST_IN} AND cl.product_id = m.product_id
                  AND (cl.location_id IS NULL OR cl.location_id = m.location_id)) AS day
        FROM stock_movements m JOIN documents d ON d.id = m.document_id
        WHERE m.document_id = ? AND m.kind = 'delivery_out'
        GROUP BY m.product_id, m.location_id
        """, (doc_id,)).fetchall()
    by_day: dict[str, list] = {}
    for r in rows:
        if r["day"] and r["qty"]:
            by_day.setdefault(r["day"], []).append(r)
    with db.transaction(conn):
        for day, items in sorted(by_day.items()):
            d = date.fromisoformat(day)
            placed = stock_levels(conn, as_of=d, by_location=True)
            counted = {(r["product_id"], r["location_id"]):
                       placed.get((r["product_id"], r["location_id"]), 0.0) - r["qty"] for r in items}
            stock_count(conn, d, counted, f"Giữ số kiểm kê ngày {d:%d/%m/%Y} (đơn {code})")
        _mark_checked(conn, doc_id)


def subtract_too(conn, doc_id: int) -> None:
    """'The goods left after the count': the order stays subtracted, nothing to change."""
    with db.transaction(conn):
        _mark_checked(conn, doc_id)
        db.touch(conn)

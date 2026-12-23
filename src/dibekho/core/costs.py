"""Import prices (giá nhập): what the shop paid for the goods of a goods-in receipt, in dong, yuan or US dollars
(the owner, 29/11/2026). Typed by the owner only; sale prices (document_lines.unit_price) are something else.

Rules:
- one currency per receipt; a blank price is "not known", never 0;
- the price of a product = that of the newest receipt (by the date the goods came, then its HV number) that has one;
  a customer's return carries none and never changes it, it is valued at that latest price;
- a receipt edited by a machine that cannot see the prices (staff) has none of its own: they are those of the
  version it replaces, product by product, so nothing is lost;
- amounts of different currencies are only added after converting at today's rate (core/fx)."""

from dataclasses import dataclass, field

CURRENCIES = ("VND", "CNY", "USD")


def clean_cost(value) -> float | None:
    return float(value) if value is not None and value >= 0 else None


def _own(conn, doc_id: int) -> dict[int, tuple[float | None, str]]:
    """line id -> (unit cost, currency) as written on this version (the newest row of a line wins)."""
    return {r[0]: (r[1], r[2]) for r in conn.execute(
        "SELECT c.line_id, c.unit_cost, c.currency FROM receipt_costs c JOIN document_lines l ON l.id = c.line_id "
        "WHERE l.document_id = ? ORDER BY c.id", (doc_id,))}


def of_receipt(conn, doc_id: int) -> dict[int, tuple[float | None, str]]:
    """line id -> (unit cost or None, currency) of a receipt; {} when no price was ever written for it."""
    own = _own(conn, doc_id)
    if own:
        return own
    head = conn.execute("SELECT code, kind FROM documents WHERE id = ?", (doc_id,)).fetchone()
    if head is None or head["kind"] != "receipt" or not head["code"]:
        return {}
    for (older,) in conn.execute(
            "SELECT id FROM documents WHERE kind = 'receipt' AND code = ? AND status = 'replaced' AND id <> ? "
            "ORDER BY closed_at DESC, id DESC", (head["code"], doc_id)).fetchall():
        before = _own(conn, older)
        if not before:
            continue
        by_product = {r["product_id"]: before[r["id"]] for r in conn.execute(
            "SELECT id, product_id FROM document_lines WHERE document_id = ? ORDER BY line_no", (older,))
            if r["id"] in before}
        return {r["id"]: by_product[r["product_id"]] for r in conn.execute(
            "SELECT id, product_id FROM document_lines WHERE document_id = ?", (doc_id,))
            if r["product_id"] in by_product}
    return {}


def write(conn, doc_id: int, currency: str, by_line_no: dict[int, float | None]) -> None:
    """Replace the prices of a receipt (inside the caller's transaction). by_line_no: line number -> unit cost."""
    if currency not in CURRENCIES:
        raise ValueError("Loại tiền không đúng.")
    for r in conn.execute("SELECT id, line_no FROM document_lines WHERE document_id = ? ORDER BY line_no",
                          (doc_id,)).fetchall():
        cost = clean_cost(by_line_no.get(r["line_no"]))
        rows = [x[0] for x in conn.execute("SELECT id FROM receipt_costs WHERE line_id = ? ORDER BY id", (r["id"],))]
        if rows:  # changed in place: other machines see an edit of the same row
            conn.execute("UPDATE receipt_costs SET currency = ?, unit_cost = ? WHERE id = ?", (currency, cost, rows[-1]))
            for extra in rows[:-1]:
                conn.execute("DELETE FROM receipt_costs WHERE id = ?", (extra,))
        else:
            conn.execute("INSERT INTO receipt_costs(line_id, currency, unit_cost) VALUES(?, ?, ?)",
                         (r["id"], currency, cost))


def latest(conn) -> dict[int, tuple[float, str]]:
    """product id -> (unit cost, currency) of the newest goods-in receipt in force that has one."""
    found: dict[int, tuple[float, str]] = {}
    docs = conn.execute(
        "SELECT id FROM documents WHERE kind = 'receipt' AND status = 'active' AND receipt_source NOT IN ('return', 'online_return') "
        "ORDER BY doc_date DESC, CAST(SUBSTR(code, 3) AS INTEGER) DESC, id DESC").fetchall()
    for (doc_id,) in docs:
        prices = of_receipt(conn, doc_id)
        if not prices:
            continue
        for r in conn.execute("SELECT id, product_id FROM document_lines WHERE document_id = ? ORDER BY line_no DESC",
                              (doc_id,)).fetchall():
            cost, currency = prices.get(r["id"], (None, ""))
            if cost is not None:
                found.setdefault(r["product_id"], (cost, currency))
    return found


@dataclass
class Money:
    """Amounts by currency, never added to each other here."""
    sums: dict = field(default_factory=dict)  # currency -> amount
    priced: int = 0
    unpriced: int = 0

    def add(self, amount: float | None, currency: str) -> None:
        if amount is None:
            self.unpriced += 1
            return
        self.priced += 1
        self.sums[currency] = self.sums.get(currency, 0.0) + amount


def amount(qty: float, cost: float | None) -> float | None:
    return None if cost is None else round(qty * cost, 2)


def receipt_lines(conn, doc_id: int, newest: dict | None = None) -> list[tuple[int, float | None, str, float | None]]:
    """(line id, unit cost, currency, amount) of each line of a receipt, in line order. A goods-in receipt: its own
    prices. A customer's return: the latest price of each product (newest: latest(conn), passed in for a list)."""
    head = conn.execute("SELECT receipt_source FROM documents WHERE id = ?", (doc_id,)).fetchone()
    returned = head is not None and head["receipt_source"] in ("return", "online_return")
    if returned:
        newest = latest(conn) if newest is None else newest
    prices = {} if returned else of_receipt(conn, doc_id)
    out = []
    for r in conn.execute("SELECT id, product_id, qty FROM document_lines WHERE document_id = ? ORDER BY line_no",
                          (doc_id,)).fetchall():
        cost, currency = (newest.get(r["product_id"], (None, "")) if returned else prices.get(r["id"], (None, "")))
        out.append((r["id"], cost, currency, amount(r["qty"], cost)))
    return out


def receipt_total(conn, doc_id: int, newest: dict | None = None) -> Money:
    total = Money()
    for _line, _cost, currency, value in receipt_lines(conn, doc_id, newest):
        total.add(value, currency)
    return total


def stock_total(rows) -> Money:
    """The goods in stock at their latest price. rows: (stock quantity, unit cost or None, currency). A negative stock
    is left out; a product with stock and no price is counted in unpriced."""
    total = Money()
    for qty, cost, currency in rows:
        if qty > 0:
            total.add(amount(qty, cost), currency)
    return total

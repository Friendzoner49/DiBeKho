"""Goods in (hàng về) entered in the app: where the goods come from, the lines, products that are new.

The user fills one window; saving creates the products that are new, the receipt document and its stock
movements in one transaction, then the receipt is written to an Excel file in output/hang-ve/ (to print or keep).
The file's hash is stored on the document, so dropping that file into input/ later does not count it twice.

A receipt can be edited later: the old document is marked 'replaced' (its movements reversed) and a new one,
with the same code, takes its place. Nothing is deleted.
"""

import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from dibekho import db
from dibekho.core import catalog, costs
from dibekho.core.deliveries import file_hash
from dibekho.core.queries import ONLINE_DELIVERY, PLATFORM, SHOP_DELIVERY
from dibekho.core.stock import MAIN, ONLINE, Line, close_document, insert_document, low_stock_default
from dibekho.core.text import clean, unaccent
from dibekho.core.workspace import Workspace

SUPPLIER = "supplier"  # border gate / parent company
RETURN = "return"      # goods a customer sent back
OTHER = "other"        # another supplier, its name typed (user's request 13/11/2026)
# goods sent back from an online order (customer, 23/12/2026): the same receipt, but its own numbers, always into
# Kho sàn, and never off the shop's revenue (queries.RETURNED looks for 'return' only)
ONLINE_RETURN = "online_return"
RETURNS = (RETURN, ONLINE_RETURN)
SOURCES = (SUPPLIER, RETURN, OTHER, ONLINE_RETURN)
PREFIX = "HV"
ONLINE_RETURN_PREFIX = "TL"  # trả lại
NAMED = (SUPPLIER, OTHER)  # sources whose supplier is a typed name (suppliers table)
RECENT = 3                # recent other suppliers offered as one-click buttons
FOLDER = "hang-ve"     # output/hang-ve/
SUGGESTED = 3


@dataclass
class NewProduct:
    name_vi: str
    name_zh: str = ""
    spec: str = ""
    variant: str = ""
    unit: str = ""
    category: str = ""

    def label(self) -> str:
        return " · ".join(x for x in (self.name_vi, self.spec, self.variant) if x)


@dataclass
class ReceiptLineInput:
    qty: float
    product_id: int | None = None
    new: NewProduct | None = None  # a product that is not in the catalog yet, created on save
    note: str = ""
    unit_price: float | None = None  # a customer's return only: what the customer gets back per unit; None = not known,
    #                                  the line then takes nothing off the revenue
    unit_cost: float | None = None  # any other source: the import price per unit (core/costs); None = left blank


@dataclass
class ReceiptInput:
    doc_date: date
    source: str
    supplier_name: str = ""       # source 'supplier' or 'other'
    customer_name: str = ""       # source 'return'
    customer_id: int | None = None
    ref_code: str = ""            # source 'return': the order the goods came back from (optional)
    note: str = ""
    lines: list[ReceiptLineInput] = field(default_factory=list)
    location_id: int = MAIN       # where the goods are put: Kho tổng / Văn phòng
    cost_currency: str | None = None  # of the import prices; None = the writer does not handle them (a staff account,
    #                                   a file): an edited receipt keeps those of the version it replaces

    def filled(self) -> list[ReceiptLineInput]:
        """Lines that will be recorded: a product (or a new one) and a quantity above 0."""
        return [ln for ln in self.lines if (ln.product_id or ln.new) and ln.qty > 0]


# ---- what the window offers ---------------------------------------------------------------------------------

def supplier_names(conn, source: str | None = None, limit: int | None = None) -> list[str]:
    """Suppliers used before, the most recent first. source: only those of receipts from that source ('supplier'
    also takes receipts from before 0.3 without one); limit: the first few (the 3 buttons of 'Nhà cung cấp khác')."""
    if source is None:
        sql = """SELECT s.name FROM suppliers s LEFT JOIN documents d ON d.supplier_id = s.id
                 GROUP BY s.id ORDER BY MAX(COALESCE(d.created_at, s.created_at)) DESC, s.name"""
        args: list = []
    else:
        sql = """SELECT s.name FROM suppliers s JOIN documents d ON d.supplier_id = s.id
                 WHERE d.kind = 'receipt' AND d.status <> 'replaced' AND d.receipt_source IN (?, ?)
                 GROUP BY s.id ORDER BY MAX(d.doc_date) DESC, MAX(d.created_at) DESC, s.name"""
        args = [source, "" if source == SUPPLIER else source]
    if limit:
        sql += " LIMIT ?"
        args.append(limit)
    return [r[0] for r in conn.execute(sql, args)]


def _sold(online: bool) -> str:
    return ONLINE_DELIVERY if online else SHOP_DELIVERY


_OF_ORDER = " AND ? IN (d.code, d.ref_code)"  # an online order is named by the marketplace's number or by ours
# the marketplace of an online document, for queries without the customers join
_MARKET = "COALESCE(NULLIF(d.platform, ''), (SELECT name FROM customers WHERE id = d.customer_id))"


def _whose(customer: int | str) -> tuple[str, list]:
    """(condition, args) for the documents of a customer (id), or of a marketplace (name, however it is typed): its
    orders may be under the companies that bought."""
    if isinstance(customer, str):
        return f"unaccent({_MARKET}) = unaccent(?)", [clean(customer)]
    return "d.customer_id = ?", [customer]


def customer_orders(conn, customer_id: int | str, limit: int = 20, online: bool = False) -> list[str]:
    """The customer's latest orders; online: those of a marketplace, by its own order number when known."""
    who, args = _whose(customer_id)
    return [r[0] for r in conn.execute(
        f"SELECT {"COALESCE(NULLIF(d.ref_code, ''), d.code)" if online else 'd.code'} FROM documents d "
        f"WHERE {_sold(online)} AND d.status = 'active' AND {who} "
        "ORDER BY d.doc_date DESC, d.id DESC LIMIT ?", (*args, limit))]


def suggestions(conn, source: str, supplier_name: str = "", customer_id: int | str | None = None,
                ref_code: str = "", n: int = SUGGESTED) -> list[int]:
    """Products to put on the first rows (the user changes or clears them).
    Return: the products of that order, else of the customer's last orders.
    Supplier: what usually comes from this supplier, then what usually comes in at all, then what is running out,
    then what went out most lately, so the very first receipt still opens with 3 products."""
    if source in RETURNS:
        if not customer_id:
            return []
        who, args = _whose(customer_id)
        sql = ("SELECT l.product_id FROM document_lines l JOIN documents d ON d.id = l.document_id "
               "JOIN products p ON p.id = l.product_id "
               f"WHERE {_sold(source == ONLINE_RETURN)} AND d.status = 'active' AND p.active = 1 AND {who}")
        if ref_code:
            sql += _OF_ORDER
            args.append(ref_code)
        rows = conn.execute(sql + " ORDER BY d.doc_date DESC, d.id DESC, l.line_no", args)
        return _first(rows, n)
    base = ("SELECT l.product_id FROM document_lines l JOIN documents d ON d.id = l.document_id "
            "JOIN products p ON p.id = l.product_id "
            "WHERE d.kind = 'receipt' AND d.status = 'active' AND p.active = 1")
    found: list[int] = []
    default = float(low_stock_default(conn))
    if supplier_name:
        found = _first(conn.execute(
            base + " AND d.supplier_id IN (SELECT id FROM suppliers WHERE unaccent(name) = ?) "
                   "GROUP BY l.product_id ORDER BY COUNT(*) DESC, MAX(d.doc_date) DESC",
            (unaccent(clean(supplier_name)),)), n)
    for sql in (
        base + " GROUP BY l.product_id ORDER BY COUNT(*) DESC, MAX(d.doc_date) DESC",
        # running out: below 0, or below the shared alarm level (stock.is_low); the furthest under it first
        f"""SELECT p.id FROM products p LEFT JOIN stock_movements m ON m.product_id = p.id WHERE p.active = 1
           GROUP BY p.id
           HAVING COALESCE(SUM(m.qty), 0) < {default}
           ORDER BY COALESCE(SUM(m.qty), 0), p.code""",
        # what went out most in the last 90 days
        """SELECT l.product_id FROM document_lines l JOIN documents d ON d.id = l.document_id
           JOIN products p ON p.id = l.product_id
           WHERE d.kind = 'delivery' AND d.status = 'active' AND p.active = 1 AND d.doc_date >= date('now', '-90 days')
           GROUP BY l.product_id ORDER BY SUM(l.qty) DESC""",
    ):
        if len(found) >= n:
            break
        more = _first(conn.execute(sql), n + len(found))
        found += [p for p in more if p not in found][: n - len(found)]
    return found


def _first(rows, n: int) -> list[int]:
    out: list[int] = []
    for r in rows:
        if r[0] not in out:
            out.append(r[0])
        if len(out) == n:
            break
    return out


# ---- goods a customer sent back: their money comes off the revenue --------------------------------------------

def return_price(conn, customer_id: int | str | None, product_id: int | None, ref_code: str = "",
                 on: date | None = None, online: bool = False) -> float | None:
    """What this customer paid for this product: on the order the goods came back from (ref_code) when it has the
    product with a price, else on their latest order up to the day of the return. None = never bought with a price."""
    if not customer_id or not product_id:
        return None
    who, whose = _whose(customer_id)
    base = ("SELECT l.unit_price FROM document_lines l JOIN documents d ON d.id = l.document_id "
            f"WHERE {_sold(online)} AND d.status = 'active' AND {who} AND l.product_id = ? "
            "AND l.unit_price IS NOT NULL")
    order = " ORDER BY d.doc_date DESC, d.id DESC, l.line_no LIMIT 1"
    if clean(ref_code):
        row = conn.execute(base + _OF_ORDER + order, (*whose, product_id, clean(ref_code))).fetchone()
        if row:
            return row[0]
    args: list = [*whose, product_id]
    if on:
        base += " AND d.doc_date <= ?"
        args.append(on.isoformat())
    row = conn.execute(base + order, args).fetchone()
    return row[0] if row else None


def return_currency(conn, customer_id: int | str | None, ref_code: str = "", on: date | None = None,
                    online: bool = False) -> tuple[str, float | None]:
    """(currency, rate) of the money a customer gets back: those of the order the goods came back from (ref_code),
    else of their latest priced order up to the day of the return (where return_price looks). ('', None) when that
    order's currency is not known yet; ('VND', None) when there is no such order."""
    if not customer_id:
        return "VND", None
    who, whose = _whose(customer_id)
    base = (f"SELECT d.currency, d.fx_rate FROM documents d WHERE {_sold(online)} AND d.status = 'active' "
            f"AND {who}")
    order = " ORDER BY d.doc_date DESC, d.id DESC LIMIT 1"
    row = None
    if clean(ref_code):
        row = conn.execute(base + _OF_ORDER + order, (*whose, clean(ref_code))).fetchone()
    if row is None:
        base += " AND EXISTS (SELECT 1 FROM document_lines l WHERE l.document_id = d.id AND l.unit_price IS NOT NULL)"
        args: list = [*whose]
        if on:
            base += " AND d.doc_date <= ?"
            args.append(on.isoformat())
        row = conn.execute(base + order, args).fetchone()
    return (row[0], row[1]) if row else ("VND", None)


def line_amount(qty: float, unit_price: float | None) -> float | None:
    return None if unit_price is None else round(qty * unit_price, 2)


def backfill_return_prices(conn) -> int:
    """Returns saved before they carried a price (0.5.0 and earlier, or entered on an older web page): give each
    line the price return_price finds, once (documents.prices_read marks a return that has been looked at, so a
    price the user later clears is not put back). Returns the number of lines priced."""
    done = 0
    docs = conn.execute("SELECT id, customer_id, ref_code, doc_date FROM documents WHERE kind = 'receipt' "
                        "AND receipt_source = 'return' AND prices_read = 0").fetchall()
    if not docs:
        return 0
    with db.transaction(conn):
        for d in docs:
            for ln in conn.execute("SELECT id, product_id, qty FROM document_lines WHERE document_id = ? "
                                   "AND unit_price IS NULL", (d["id"],)).fetchall():
                price = return_price(conn, d["customer_id"], ln["product_id"], d["ref_code"] or "",
                                     date.fromisoformat(d["doc_date"]))
                if price is not None:
                    conn.execute("UPDATE document_lines SET unit_price = ?, amount = ? WHERE id = ?",
                                 (price, line_amount(ln["qty"], price), ln["id"]))
                    done += 1
            conn.execute("UPDATE documents SET prices_read = 1 WHERE id = ?", (d["id"],))
        db.touch(conn)
    return done


# ---- a whole online order sent back (23/12/2026) ----------------------------------------------------------------
# Nothing is stored: an order whose goods are all in returns naming it moves from 'Đơn bán' to 'Khách trả lại';
# cancel the return and it is back.

def _online_orders(conn) -> tuple[list, dict]:
    """(active online orders, {(marketplace, number): {product: qty returned}})"""
    orders = conn.execute(
        f"SELECT d.id, d.code, d.ref_code, {PLATFORM} AS name, unaccent({PLATFORM}) AS market FROM documents d "
        f"LEFT JOIN customers c ON c.id = d.customer_id WHERE {ONLINE_DELIVERY} AND d.status = 'active'").fetchall()
    back: dict = {}
    for r in conn.execute(
            f"SELECT unaccent({PLATFORM}) AS market, d.ref_code, l.product_id, SUM(l.qty) FROM documents d "
            "JOIN document_lines l ON l.document_id = d.id LEFT JOIN customers c ON c.id = d.customer_id "
            "WHERE d.receipt_source = 'online_return' AND d.status = 'active' GROUP BY 1, 2, 3"):
        back.setdefault((r[0], r[1]), {})[r[2]] = r[3]
    return orders, back


def _names(order, orders) -> list[str]:
    """What a return of this order may call it: our code, and the marketplace's number when no other order has it."""
    shared = sum((o["market"], o["ref_code"]) == (order["market"], order["ref_code"]) for o in orders) > 1
    return [order["code"]] if shared or order["ref_code"] in ("", order["code"]) else [order["ref_code"], order["code"]]


def _left(conn, order, orders, back) -> dict[int, float]:
    """{product: qty of this order not yet returned}"""
    left = {r[0]: r[1] for r in conn.execute(
        "SELECT product_id, SUM(qty) FROM document_lines WHERE document_id = ? GROUP BY product_id", (order["id"],))}
    for name in _names(order, orders):
        for pid, qty in back.get((order["market"], name), {}).items():
            if pid in left:
                left[pid] -= qty
    return {pid: round(q, 6) for pid, q in left.items() if round(q, 6) > 0}


def returned_orders(conn) -> set[int]:
    """Online orders whose goods have all come back."""
    orders, back = _online_orders(conn)
    return {o["id"] for o in orders if back and not _left(conn, o, orders, back)}


def whole_return(conn, doc_id: int, on: date) -> ReceiptInput | None:
    """The receipt that takes back all that is left of an online order, at what was paid for it; None when there is
    nothing left (or it is not an online order in force). One line per product: a receipt takes a product once."""
    orders, back = _online_orders(conn)
    order = next((o for o in orders if o["id"] == doc_id), None)
    left = _left(conn, order, orders, back) if order else {}
    if not left:
        return None
    lines = []
    for r in conn.execute("SELECT product_id, SUM(qty) AS qty, SUM(amount) AS amount, COUNT(*) - COUNT(amount) AS free "
                          "FROM document_lines WHERE document_id = ? GROUP BY product_id ORDER BY MIN(line_no)",
                          (doc_id,)):
        if r["product_id"] in left:
            price = None if r["free"] or r["amount"] is None else round(r["amount"] / r["qty"], 2)
            lines.append(ReceiptLineInput(left[r["product_id"]], r["product_id"], unit_price=price))
    return ReceiptInput(on, ONLINE_RETURN, customer_name=order["name"], ref_code=_names(order, orders)[0],
                        lines=lines, location_id=ONLINE)


# ---- checks before saving -----------------------------------------------------------------------------------

def problems(data: ReceiptInput) -> list[str]:
    """Reasons the receipt cannot be saved as it is (keys of i18n texts, with values)."""
    found = []
    if data.source not in SOURCES:
        found.append(("receipt_form.need_source", {}))
    elif data.source == SUPPLIER and not clean(data.supplier_name):
        found.append(("receipt_form.need_supplier", {}))
    elif data.source == OTHER and not clean(data.supplier_name):
        found.append(("receipt_form.need_supplier_other", {}))
    elif data.source in RETURNS and not (data.customer_id or clean(data.customer_name)):
        found.append(("receipt_form.need_customer" if data.source == RETURN else "online.need_platform", {}))
    lines = data.filled()
    if not lines:
        found.append(("receipt_form.need_lines", {}))
    seen = set()
    for ln in lines:
        if ln.product_id:
            if ln.product_id in seen:
                found.append(("receipt_form.twice", {"id": ln.product_id}))
            seen.add(ln.product_id)
    new_seen = set()
    for ln in lines:
        if ln.new and not clean(ln.new.name_vi):
            found.append(("receipt_form.new_needs_name", {}))
        elif ln.new:  # the same new product typed on two rows would be created twice
            key = tuple(unaccent(clean(x)).replace(" ", "") for x in (ln.new.name_vi, ln.new.spec, ln.new.variant))
            if key in new_seen:
                found.append(("receipt_form.twice", {"product": ln.new.label()}))
            new_seen.add(key)
    return found


_PLACE_WORDS = ("kho", "kho tong", "van phong", "van phong ha noi", "van phong bac ninh", "office", "main warehouse")


def looks_like_place(supplier_name: str) -> bool:
    """A supplier typed as 'kho', 'kho tổng', 'văn phòng'… is usually where the goods are PUT (Nhập vào), or a
    receipt used to correct a wrong stock (a Kiểm kê job): the window asks before saving (tester log 2026-11-07)."""
    n = unaccent(clean(supplier_name))
    return n in _PLACE_WORDS or n.startswith("kho ")


def same_as_existing(conn, data: ReceiptInput) -> list[tuple[ReceiptLineInput, object]]:
    """New products that may already be in the catalog (exact match, or a close fuzzy one): the user should
    pick those instead of creating a duplicate."""
    out = []
    for ln in data.filled():
        if ln.new:
            candidates = catalog.find_possible_duplicates(conn, ln.new.name_vi, ln.new.name_zh, ln.new.spec,
                                                           ln.new.variant)
            if candidates:
                out.append((ln, candidates[0]))
    return out


# ---- saving -------------------------------------------------------------------------------------------------

def next_code(conn, ws: Workspace | None = None, prefix: str = PREFIX) -> str:
    """HV001, HV002… (TL001… for returns of online orders). Files already in output/hang-ve/ count too: after an Undo the database forgets a receipt
    but its file stays, and a new receipt must not get the code of that file."""
    row = conn.execute(
        "SELECT MAX(CAST(SUBSTR(code, 3) AS INTEGER)) FROM documents WHERE kind = 'receipt' AND code GLOB ?", (f"{prefix}[0-9]*",)
    ).fetchone()
    highest = row[0] or 0
    if ws is not None and (ws.output / FOLDER).exists():
        for f in (ws.output / FOLDER).glob(f"HangVe_{prefix}*_*.xlsx"):
            m = re.match(rf"HangVe_{prefix}(\d+)_", f.name)
            if m:
                highest = max(highest, int(m.group(1)))
    return f"{prefix}{highest + 1:03d}"


def _supplier_id(conn, name: str) -> int:
    name = clean(name)
    row = conn.execute("SELECT id FROM suppliers WHERE unaccent(name) = ?", (unaccent(name),)).fetchone()
    if row:
        return row[0]
    return conn.execute("INSERT INTO suppliers(name) VALUES(?)", (name,)).lastrowid


def save(conn, data: ReceiptInput, replaces: int | None = None, ws: Workspace | None = None) -> int:
    """Create the new products and the receipt in one transaction. replaces: the receipt being edited
    (marked 'replaced', the new one keeps its code). Returns the new document id."""
    if problems(data):
        raise ValueError("Phiếu hàng về chưa đủ thông tin.")
    with db.transaction(conn):
        returned, online = data.source in RETURNS, data.source == ONLINE_RETURN
        code = next_code(conn, ws, ONLINE_RETURN_PREFIX if online else PREFIX)
        if replaces:
            old = conn.execute("SELECT code, kind FROM documents WHERE id = ?", (replaces,)).fetchone()
            if old is None or old["kind"] != "receipt":
                raise ValueError("Chỉ sửa được phiếu hàng về.")
            close_document(conn, replaces, "replaced")
            code = old["code"] or code
        supplier_id, customer_id = None, None
        platform, sold = "", None
        if online and clean(data.ref_code):  # the order the goods come back from: its customer, its marketplace
            sold = conn.execute(
                f"SELECT d.customer_id, d.platform FROM documents d WHERE {ONLINE_DELIVERY} AND d.status = 'active' "
                f"AND unaccent({_MARKET}) = unaccent(?) AND ? IN (d.code, d.ref_code) "
                "ORDER BY d.doc_date DESC, d.id DESC LIMIT 1",
                (clean(data.customer_name), clean(data.ref_code))).fetchone()
        if data.source in NAMED:
            supplier_id = _supplier_id(conn, data.supplier_name)
        elif sold:
            customer_id, platform = sold
        else:
            customer_id = data.customer_id or catalog.upsert_customer(conn, data.customer_name)
        lines = []
        for ln in data.filled():
            product_id = ln.product_id
            if ln.new:
                n = ln.new
                product_id = catalog.create_product(conn, n.name_vi, n.name_zh, n.spec, unit=n.unit,
                                                    category=n.category, variant=n.variant)
            price = ln.unit_price if returned and ln.unit_price is not None and ln.unit_price >= 0 else None
            lines.append(Line(product_id, ln.qty, note=clean(ln.note), unit_price=price,
                              amount=line_amount(ln.qty, price)))
        doc_id = insert_document(conn, "receipt", data.doc_date, lines, code=code, code_norm=code,
                                 customer_id=customer_id, note=clean(data.note),
                                 location_id=ONLINE if online else data.location_id)
        if not returned and data.cost_currency:
            typed = [ln.unit_cost for ln in data.filled()]
            if any(c is not None for c in typed) or (replaces and costs.of_receipt(conn, replaces)):
                costs.write(conn, doc_id, data.cost_currency, dict(enumerate(typed, start=1)))
        # prices_read = 1: the prices of this return are the user's (backfill_return_prices leaves it alone)
        conn.execute("UPDATE documents SET receipt_source = ?, supplier_id = ?, ref_code = ?, prices_read = ?, "
                     "platform = ? WHERE id = ?", (data.source, supplier_id,
                                                   clean(data.ref_code) if returned else "",
                                                   1 if returned else 0, platform, doc_id))
        if returned:
            currency, rate = return_currency(conn, clean(data.customer_name) if online else customer_id,
                                             data.ref_code, data.doc_date, online)
            conn.execute("UPDATE documents SET currency = ?, fx_rate = ? WHERE id = ?", (currency, rate, doc_id))
        db.log(conn, "receipt_edited" if replaces else "receipt_entered", f"{code} #{doc_id}")
    return doc_id


def load(conn, doc_id: int) -> ReceiptInput:
    """A saved receipt as the window shows it, to edit."""
    d = conn.execute(
        "SELECT d.*, s.name AS supplier_name, c.name AS customer_name FROM documents d "
        "LEFT JOIN suppliers s ON s.id = d.supplier_id LEFT JOIN customers c ON c.id = d.customer_id WHERE d.id = ?",
        (doc_id,)).fetchone()
    prices = {} if d["receipt_source"] in RETURNS else costs.of_receipt(conn, doc_id)
    lines = [ReceiptLineInput(r["qty"], r["product_id"], note=r["note"], unit_price=r["unit_price"],
                              unit_cost=prices.get(r["id"], (None, ""))[0]) for r in conn.execute(
        "SELECT * FROM document_lines WHERE document_id = ? ORDER BY line_no", (doc_id,))]
    company = d["platform"]  # an online return: the window names the marketplace, save() finds the company again
    return ReceiptInput(date.fromisoformat(d["doc_date"]), d["receipt_source"] or SUPPLIER,
                        supplier_name=d["supplier_name"] or "", customer_name=company or d["customer_name"] or "",
                        customer_id=None if company else d["customer_id"], ref_code=d["ref_code"], note=d["note"], lines=lines,
                        location_id=d["location_id"],
                        cost_currency=next((c for _cost, c in prices.values()), None))


def _write(conn, doc_id: int, path: Path) -> None:
    from dibekho.excel.receipt import write_receipt

    head = conn.execute(
        "SELECT d.*, s.name AS supplier_name, c.name AS customer_name FROM documents d "
        "LEFT JOIN suppliers s ON s.id = d.supplier_id LEFT JOIN customers c ON c.id = d.customer_id WHERE d.id = ?",
        (doc_id,)).fetchone()
    lines = conn.execute(
        "SELECT l.qty, l.note, p.code, p.name_vi, p.name_zh, p.spec, p.unit, p.variant FROM document_lines l "
        "JOIN products p ON p.id = l.product_id WHERE l.document_id = ? ORDER BY l.line_no", (doc_id,)).fetchall()
    path.parent.mkdir(parents=True, exist_ok=True)
    write_receipt(path, head, lines)


def write_file(conn, ws: Workspace, doc_id: int, name: str) -> Path:
    """Write the receipt's Excel file under the given name, without touching the database (a receipt entered on the
    web, cloud 009: every machine that pulls it writes the same file and the shared row stays as it is)."""
    path = ws.output / FOLDER / name
    _write(conn, doc_id, path)
    return path


def export_file(conn, ws: Workspace, doc_id: int) -> Path:
    """Write the receipt to output/hang-ve/ and remember the file on the document."""
    head = conn.execute("SELECT code, doc_date FROM documents WHERE id = ?", (doc_id,)).fetchone()
    folder = ws.output / FOLDER
    base = f"HangVe_{head['code']}_{head['doc_date']}"
    path = folder / f"{base}.xlsx"
    n = 2
    while path.exists():
        path = folder / f"{base}_{n}.xlsx"
        n += 1
    _write(conn, doc_id, path)
    with db.transaction(conn):
        conn.execute("UPDATE documents SET source_file = ?, source_hash = ? WHERE id = ?",
                     (path.name, file_hash(path), doc_id))
    return path


def exported_file(ws: Workspace, name: str) -> Path | None:
    p = ws.output / FOLDER / name
    return p if name and p.exists() else None

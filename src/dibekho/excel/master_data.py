"""'Dữ liệu gốc': the product catalog and the customer list as one Excel workbook.

Written from Settings ('Xuất dữ liệu gốc'), readable by people, and read back on another computer
('Nhập dữ liệu gốc') to get exactly the same products (same codes) and customers.

Layout (fixed, so the file reads back whatever the interface language was):
  sheet 1 = products, sheet 2 = customers; A1 starts with MARKER; header in row 4; data from row 5.
  products : STT | code | name_vi | name_zh | spec | variant | unit | category | created | active
  (files from before 28/10/2026 have a 'min_stock' column between created and active; the per-product
  alarm level was dropped, so it is read past and ignored -- see _read())
  customers: STT | name | phone | contact | address | orders (read-only, recomputed by the app) | MST | email
  (MST and email from 18/11/2026; an older file without them leaves the app's values as they are)
  sheet 3 = stock, like the customer's monthly stock sheet: code | name | category | variant | stock
            (| Kho tổng | Văn phòng | note, from 0.4.0; | Kho tổng | Văn phòng Hà Nội | Văn phòng Bắc Ninh | note
            from 0.6.7: the places are shown only, the import reads the total stock and the note).
            The customer may correct the stock there; importing the file sets the app's stock to it (a stock
            count). The stock sheet is the reference (the user's rule, 14/10/2026): sheet 1 is only used to find
            the product each stock row describes. Each stock row is tied to a row of sheet 1 (product_row):
            1. by code, when the code is unique in sheet 1;
            2. otherwise by what the row says: same name (+ packing + Chinese name), or else same Chinese name
               and packing (the Vietnamese name was edited in one sheet); then the most labels in common
               (category, type/colour, in whichever column the user typed them); row order only breaks ties;
            3. otherwise by position, if that product is still free.
            Rows of the stock sheet with the same name but another category or type/colour are different
            products. The category and type/colour of the stock sheet win: the matched product takes them.
            Files exported before the code column existed (name | category | variant | stock) work the same way.
            Rows not tied by code are shown to the user before the import (ui: StockMatchDialog).
"""

from dataclasses import dataclass
from datetime import date, datetime
from itertools import permutations
from pathlib import Path

import openpyxl
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from dibekho.core.stock import BAC_NINH, MAIN, OFFICE, stock_levels, ONLINE
from dibekho.core.text import clean, match_key, parse_number
from dibekho.i18n import t

MARKER = "DIBEKHO"
HEADER_ROW = 4

_HEAD = Font(bold=True, color="FFFFFF")
_FILL = PatternFill("solid", fgColor="1F4E78")
_THIN = Side(style="thin", color="BFBFBF")
_BOX = Border(left=_THIN, right=_THIN, top=_THIN, bottom=_THIN)


class NotMasterData(ValueError):
    pass


@dataclass
class MasterProduct:
    row: int
    code: str
    name_vi: str
    name_zh: str = ""
    spec: str = ""
    variant: str = ""
    unit: str = ""
    category: str = ""
    created_at: str = ""  # 'YYYY-MM-DD HH:MM:SS' or ''
    active: bool = True


@dataclass
class MasterStock:
    row: int
    code: str
    name: str
    stock: float
    product_row: int | None = None  # the row of sheet 1 it belongs to; None = not found
    category: str = ""
    variant: str = ""
    matched_by: str = ""  # 'code' | 'name' | 'position' | '' (not found)
    note: str | None = None  # the product's stock note; None = a file without that column (keep the app's)


def needs_check(stock: list[MasterStock]) -> bool:
    """True when some stock row is not tied to its product by a unique code."""
    return any(st.matched_by != "code" for st in stock)


def stock_differs(st: MasterStock, p: MasterProduct) -> bool:
    """The stock row names another product: neither the whole name nor the Chinese name + packing fit."""
    text = _stock_key(st.name)
    return not (_fits_whole(text, _product_key(p)) or (
        _chinese_key(p) is not None and _fits_chinese(text, _chinese_key(p))))


def label_change(st: MasterStock, p: MasterProduct) -> tuple[str, str] | None:
    """(product's 'category · type', stock sheet's) when the stock sheet says otherwise; the import applies
    the stock sheet's, since the customer edits only that sheet."""
    old, new = (" · ".join(x for x in pair if x) for pair in ((p.category, p.variant), (st.category, st.variant)))
    return (old or "—", new or "—") if (p.category, p.variant) != (st.category, st.variant) else None


def same_rows(stock: list[MasterStock]) -> dict[int, list[int]]:
    """Rows of the stock sheet that cannot be told apart (same name, category and type/colour): row -> the
    other such rows. Same name with another category or type is another product, not a duplicate."""
    groups: dict[tuple, list[int]] = {}
    for st in stock:
        groups.setdefault((_stock_key(st.name), _labels(st.category, st.variant)), []).append(st.row)
    return {r: [o for o in rows if o != r] for rows in groups.values() if len(rows) > 1 for r in rows}


def _norm(text) -> str:
    """Compared without case, spaces or full-width forms ('（HY98）' = '(hy98)')."""
    return match_key(clean(text), "")[:-1]  # match_key ends with '|' + spec


def _stock_key(name: str) -> str:
    return _norm(name)


def _product_key(p: MasterProduct) -> str:
    return _norm(_name_text(p.name_vi, p.spec, p.name_zh))


def _fits_whole(text: str, key: str) -> bool:
    return text == key


def _chinese_key(p: MasterProduct):
    """Chinese name + packing, for a product whose Vietnamese name was edited in one sheet only."""
    return (_norm(p.name_zh), _norm(p.spec)) if p.name_zh else None


def _fits_chinese(text: str, key) -> bool:
    return text.endswith(key[0]) and key[1] in text  # the stock row ends with the Chinese name


def _labels(*values) -> frozenset:
    """Category and type/colour as a set: users put the same label in either column."""
    return frozenset(_norm(x) for v in values for x in clean(v).split() if x)


@dataclass
class MasterCustomer:
    row: int
    name: str
    phone: str = ""
    contact: str = ""
    address: str = ""
    tax_code: str | None = None  # None: a file from before 18/11/2026 has no such column (the app keeps its own)
    email: str | None = None


# ---- write -------------------------------------------------------------------

def export(path: Path, conn) -> Path:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = t("master.sheet_products")
    products = conn.execute("SELECT * FROM products ORDER BY code").fetchall()
    rows = [[i, p["code"], p["name_vi"], p["name_zh"], p["spec"], p["variant"], p["unit"], p["category"],
             _to_datetime(p["created_at"]), t("btn.yes") if p["active"] else t("btn.no")]
            for i, p in enumerate(products, 1)]
    _sheet(ws, t("master.title_products"),
           [t("master.col_no"), t("col.code"), t("master.col_name_vi"), t("col.name_zh"), t("col.spec"),
            t("col.variant"), t("col.unit"), t("col.category"), t("master.col_created"),
            t("settings.active")],
           rows, [5, 10, 42, 30, 14, 20, 8, 24, 12, 9], date_col=9)

    ws2 = wb.create_sheet(t("master.sheet_customers"))
    customers = conn.execute(
        "SELECT c.*, (SELECT COUNT(*) FROM documents d WHERE d.customer_id = c.id AND d.kind = 'delivery' AND NOT is_online(d.code) "
        "AND d.status = 'active') AS orders FROM customers c ORDER BY c.name"
    ).fetchall()
    rows = [[i, c["name"], c["phone"], c["contact"], c["address"], c["orders"], c["tax_code"], c["email"]]
            for i, c in enumerate(customers, 1)]
    _sheet(ws2, t("master.title_customers"),
           [t("master.col_no"), t("col.customer"), t("col.phone"), t("col.contact"), t("col.address"),
            t("master.col_orders"), t("col.tax_code"), t("col.email")],
           rows, [5, 36, 15, 18, 48, 9, 16, 28])

    ws3 = wb.create_sheet(t("master.sheet_stock"))
    levels = stock_levels(conn)
    placed = stock_levels(conn, by_location=True)
    # by code = the row order of the monthly sheet the catalog was loaded from
    active = conn.execute("SELECT * FROM products WHERE active = 1 ORDER BY code")
    # the columns after Tồn are appended, so files from older versions (5 columns) are still read the same way
    rows = [[p["code"], _stock_name(p), p["category"], p["variant"], levels.get(p["id"], 0),
             placed.get((p["id"], MAIN), 0), placed.get((p["id"], OFFICE), 0), placed.get((p["id"], BAC_NINH), 0),
             placed.get((p["id"], ONLINE), 0), p["stock_note"]] for p in active]
    _sheet(ws3, t("master.title_stock"),
           [t("col.code"), t("col.product"), t("col.category"), t("col.variant"), t("col.stock"), t("loc.main"),
            t("loc.office"), t("loc.office_bn"), t("loc.online"), t("col.stock_note")],
           rows, [10, 52, 26, 22, 12, 12, 14, 14, 14, 40])
    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)
    return path


def _stock_name(p) -> str:
    """Like column A of the monthly sheet: Vietnamese name (with packing) on line 1, Chinese name on line 2."""
    return _name_text(p["name_vi"], p["spec"], p["name_zh"])


def _name_text(name_vi, spec, name_zh) -> str:
    first = name_vi
    if spec and spec.casefold() not in first.casefold():
        first += f" ({spec})"
    return f"{first}\n{name_zh}" if name_zh and name_zh != name_vi else first


def _sheet(ws, title, headers, rows, widths, date_col=None, freeze="C5"):
    ws.append([f"{MARKER} – {title}"])
    ws["A1"].font = Font(bold=True, size=14)
    ws.append([t("master.note", at=datetime.now().strftime("%d/%m/%Y %H:%M"))])
    ws["A2"].font = Font(italic=True, color="595959")
    ws.append([])
    ws.append(headers)
    for c in ws[HEADER_ROW]:
        c.font, c.fill, c.border = _HEAD, _FILL, _BOX
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    for row in rows:
        ws.append(row)
        for c in ws[ws.max_row]:
            c.border = _BOX
            c.alignment = Alignment(vertical="top", wrap_text=True)
        if date_col:
            ws.cell(ws.max_row, date_col).number_format = "dd/mm/yyyy"
    for i, w in enumerate(widths, 1):
        ws.column_dimensions[get_column_letter(i)].width = w
    ws.freeze_panes = freeze
    ws.auto_filter.ref = f"A{HEADER_ROW}:{get_column_letter(len(headers))}{max(ws.max_row, HEADER_ROW)}"


def _to_datetime(text: str):
    try:
        return datetime.fromisoformat(text)
    except (TypeError, ValueError):
        return text


# ---- read --------------------------------------------------------------------

def read(path: Path | str) -> tuple[list[MasterProduct], list[MasterCustomer], list[MasterStock]]:
    try:
        wb = openpyxl.load_workbook(path, data_only=True)
    except Exception as exc:  # not an Excel file, damaged, locked
        raise NotMasterData(str(exc)) from exc
    try:
        return _read(wb)
    finally:
        wb.close()


def _read(wb):
    sheets = wb.worksheets
    if len(sheets) < 2 or not all(str(s["A1"].value or "").startswith(MARKER) for s in sheets[:2]):
        raise NotMasterData(t("master.not_master"))
    products, customers = [], []
    # files exported before 28/10/2026 have an extra 'min_stock' column (dropped) between created and active
    header = [clean(c.value) for c in sheets[0][HEADER_ROW]]
    active_idx = 10 if len([h for h in header if h]) >= 11 else 9
    for r, row in enumerate(sheets[0].iter_rows(min_row=HEADER_ROW + 1, values_only=True), HEADER_ROW + 1):
        row = list(row) + [None] * 11
        name_vi = clean(row[2])
        if not name_vi:
            continue
        products.append(MasterProduct(
            r, clean(row[1]), name_vi, clean(row[3]), clean(row[4]), clean(row[5]), clean(row[6]), clean(row[7]),
            _created(row[8]), _active(row[active_idx]),
        ))
    # MST and Email (from 18/11/2026) come after the order count; an older file has neither column
    has_tax = len([h for h in (clean(c.value) for c in sheets[1][HEADER_ROW]) if h]) >= 8
    for r, row in enumerate(sheets[1].iter_rows(min_row=HEADER_ROW + 1, values_only=True), HEADER_ROW + 1):
        row = list(row) + [None] * 8
        name, phone = clean(row[1]), clean(row[2])
        if name or phone:
            customers.append(MasterCustomer(r, name, phone, clean(row[3]), clean(row[4]),
                                            clean(_whole(row[6])) if has_tax else None,
                                            clean(row[7]) if has_tax else None))
    stock = []
    if len(sheets) > 2 and str(sheets[2]["A1"].value or "").startswith(MARKER):
        stock = _read_stock(sheets[2], products)
    return products, customers, stock


def _read_stock(ws, products: list[MasterProduct]) -> list[MasterStock]:
    """Rows of the stock sheet, each tied to a row of sheet 1 (see the module docstring)."""
    header = [clean(c.value) for c in ws[HEADER_ROW]]
    with_code = len([h for h in header if h]) >= 5
    named = len([h for h in header if h])
    with_note = with_code and named >= 8
    # a Văn phòng Bắc Ninh column before the note from 25/11/2026, a Kho sàn TMĐT one too from 22/12/2026
    note_at = 9 if named >= 10 else 8 if named >= 9 else 7
    lines = []  # (row, code, name, category, variant, stock, note)
    for r, row in enumerate(ws.iter_rows(min_row=HEADER_ROW + 1, values_only=True), HEADER_ROW + 1):
        row = list(row) + [None] * 10
        if not with_code:
            row = [None] + row
        code, name = clean(row[0]), clean(row[1])
        if code or name:
            lines.append((r, code, name, clean(row[2]), clean(row[3]), _stock_value(row[4]),
                          clean(row[note_at]) if with_note else None))

    active = [p for p in products if p.active]
    code_count: dict[str, int] = {}
    for p in products:
        code_count[p.code] = code_count.get(p.code, 0) + 1
    by_code = {p.code: p for p in products if p.code and code_count[p.code] == 1}
    rows = [MasterStock(r, code, name, value, None, category, variant, note=note)
            for r, code, name, category, variant, value, note in lines]
    taken: set[int] = set()

    for st in rows:  # 1. code
        p = by_code.get(st.code) if st.code else None
        if p is not None and p.row not in taken:
            st.product_row, st.matched_by = p.row, "code"
            taken.add(p.row)

    # 2. what the row says: the whole name, then the Chinese name + packing
    position = {p.row: i for i, p in enumerate(active)}
    for product_key, fits in ((_product_key, _fits_whole), (_chinese_key, _fits_chinese)):
        groups: dict = {}  # key -> (stock rows with their index, products)
        for p in active:
            if p.row not in taken and product_key(p) is not None:
                groups.setdefault(product_key(p), ([], []))[1].append(p)
        for i, st in enumerate(rows):
            if st.product_row is None:
                keys = [k for k in groups if fits(_stock_key(st.name), k)]
                if len(keys) == 1:
                    groups[keys[0]][0].append((i, st))
        for stocks, prods in groups.values():
            for st, p in _best_pairs(stocks, prods, position):
                st.product_row, st.matched_by = p.row, "name"
                taken.add(p.row)

    # 3. position, for rows whose name was changed in one sheet only
    if len(rows) == len(active):
        for i, st in enumerate(rows):
            if st.product_row is None and active[i].row not in taken:
                st.product_row, st.matched_by = active[i].row, "position"
                taken.add(active[i].row)
    return [st for st in rows if st.stock is not None]


def _best_pairs(stocks: list[tuple[int, MasterStock]], prods: list[MasterProduct], position: dict[int, int]):
    """Stock rows (with their index in the sheet) and products sharing one name: pair them for the most
    labels in common, then the most rows at the same position. A handful of rows per name, so trying every
    pairing is cheap."""
    if not stocks or not prods:
        return []
    if len(stocks) > 7 or len(prods) > 7:  # never seen; keep the order
        return [(st, p) for (_, st), p in zip(stocks, prods)]

    def score(pairs):
        common = sum(len(_labels(st.category, st.variant) & _labels(p.category, p.variant)) for (_, st), p in pairs)
        same_place = sum(i == position[p.row] for (i, _), p in pairs)
        return common, same_place

    if len(stocks) <= len(prods):
        options = (list(zip(stocks, chosen)) for chosen in permutations(prods, len(stocks)))
    else:
        options = (list(zip(chosen, prods)) for chosen in permutations(stocks, len(prods)))
    return [(st, p) for (_, st), p in max(options, key=score)]


def _stock_value(value) -> float | None:
    if value is None or clean(value) == "":
        return None
    if isinstance(value, (int, float)):
        return float(value)
    try:
        return parse_number(clean(value))
    except ValueError:
        return None


def _whole(value):
    """A tax code typed as a number: 101234567.0 -> 101234567 (not '101234567.0')."""
    return int(value) if isinstance(value, float) and value.is_integer() else value


def _created(value) -> str:
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d %H:%M:%S")
    if isinstance(value, date):
        return value.strftime("%Y-%m-%d 00:00:00")
    text = clean(value)
    try:  # '2026-10-14 09:36:32' typed or kept as text
        return datetime.fromisoformat(text).strftime("%Y-%m-%d %H:%M:%S")
    except ValueError:
        pass
    for fmt in ("%d/%m/%Y", "%d-%m-%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(text[:10], fmt).strftime("%Y-%m-%d 00:00:00")
        except ValueError:
            pass
    return ""


def _active(value) -> bool:
    text = clean(value).casefold()
    return text not in ("không", "khong", "no", "0", "false", "否")  # "No" in any app language

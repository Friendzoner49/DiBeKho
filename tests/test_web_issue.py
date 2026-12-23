"""The Phiếu xuất kho made on the web (14/11/2026) is the app's own file: webapp/xlsx.js run in Node writes it, the
app's reader reads it like the file core/issues.py writes, and the file dropped into the notes folder takes the stock
of each place once. Skipped without Node."""

import dataclasses
import json
import shutil
import subprocess
from datetime import date
from pathlib import Path

import openpyxl
import pytest

from dibekho import db
from dibekho.core import catalog, deliveries, issues
from dibekho.core.issues import IssueInput, IssueLineInput
from dibekho.core.stock import MAIN, OFFICE, stock_count, stock_levels
from dibekho.excel.delivery_note import read_delivery_note
from dibekho.excel.issue_note import IssueHead, write_issue_note

ROOT = Path(__file__).resolve().parent.parent
NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(NODE is None, reason="Node is not installed")


def _node(*args) -> str:
    done = subprocess.run([NODE, str(ROOT / "tests" / "web_issue_cli.js"), *map(str, args)],
                          capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert done.returncode == 0, done.stderr
    return done.stdout


@pytest.fixture
def goods(conn):
    with db.transaction(conn):
        paint = catalog.create_product(conn, "Sơn chống thấm", "防水涂料", "20KG/thùng", "thùng", "Sơn", variant="Xám")
        sand = catalog.create_product(conn, "Keo cố định cát", "", "5KG", "can", "Keo")
        stock_count(conn, date(2026, 11, 1), {(paint, MAIN): 50, (paint, OFFICE): 8, (sand, MAIN): 20})
    return paint, sand


def _input(paint, sand):
    return IssueInput(date(2026, 11, 14), "Công ty A", phone="0900 000 001", contact="Anh B", address="1 Đường X, Hà Nội",
                      lines=[IssueLineInput(paint, qty_main=10, qty_office=3, unit_price=512500.5, note="  giao   sáng "),
                             IssueLineInput(sand, qty_main=2.5, unit_price=None)])


def _web_rows(conn, data, tmp_path):
    """noteRows() of xlsx.js for the same input as the app's note_rows()."""
    products = {str(r["id"]): dict(r) for r in conn.execute("SELECT * FROM products")}
    lines = [{"product_id": str(ln.product_id), "qty_main": ln.qty_main, "qty_office": ln.qty_office,
              "unit_price": ln.unit_price, "note": ln.note} for ln in data.lines]
    src, out = tmp_path / "rows-in.json", tmp_path / "rows-out.json"
    src.write_text(json.dumps({"products": products, "lines": lines}, ensure_ascii=False), encoding="utf-8")
    _node("rows", src, out)
    return json.loads(out.read_text(encoding="utf-8"))


def _web_file(head: dict, rows: list, path: Path) -> Path:
    src = path.with_suffix(".json")
    src.write_text(json.dumps({"head": head, "rows": rows}, ensure_ascii=False), encoding="utf-8")
    _node("file", src, path)
    return path


def test_the_code_is_the_apps():
    codes = ["159", "076", "A12", "PX261114-093015", "76#2", ""]
    assert _node("code") == "W160" == issues.next_code(codes, "W")
    assert issues.next_code(codes) == "A160" and issues.next_code([]) == "A1"


def _plain(row: dict) -> dict:
    row = {k: v for k, v in row.items() if k != "unit"}  # the unit is only for the web window's summary
    row["places"] = [list(p) for p in row["places"]]
    return row


def test_the_rows_are_the_apps(conn, goods, tmp_path):
    paint, sand = goods
    data = _input(paint, sand)
    app = [_plain(dataclasses.asdict(r)) for r in issues.note_rows(conn, data)]
    web = [_plain(r) for r in _web_rows(conn, data, tmp_path)]
    assert web == app
    assert [(r["places"], r["qty"]) for r in web] == [([[MAIN, 10], [OFFICE, 3]], 13), ([[MAIN, 2.5]], 2.5)]


@pytest.mark.parametrize("currency", ["VND", "CNY"])
def test_the_web_file_reads_like_the_apps_file(conn, goods, tmp_path, currency):
    """A yuan note (user, 21/11/2026) too: CNY headers, the ¥ format, the words in NHÂN DÂN TỆ, read back as CNY."""
    paint, sand = goods
    data = _input(paint, sand)
    rows = issues.note_rows(conn, data)
    head = IssueHead("PX261114-093015", data.doc_date, data.customer_name, data.phone, data.contact, data.address,
                     tax_code="0101234567", email="a@example.com", letterhead=["CÔNG TY MẪU 样本公司", "Số 1 Đường Mẫu"],
                     currency=currency)
    app_file = write_issue_note(tmp_path / "app.xlsx", head, rows)
    web_file = _web_file({"code": head.code, "doc_date": "2026-11-14", "customer": head.customer, "phone": head.phone,
                          "contact": head.contact, "address": head.address, "tax_code": head.tax_code,
                          "email": head.email, "letterhead": head.letterhead, "currency": currency},
                         [dataclasses.asdict(r) for r in rows], tmp_path / "web.xlsx")
    app_note, web_note = read_delivery_note(app_file), read_delivery_note(web_file)
    assert web_note == app_note
    assert web_note.currency == currency
    assert (web_note.tax_code, web_note.email) == ("0101234567", "a@example.com")
    assert (web_note.code, web_note.customer_name, web_note.doc_date) == ("PX261114-093015", "Công ty A", date(2026, 11, 14))
    assert [(ln.product_code, ln.places, ln.qty, ln.unit_price) for ln in web_note.lines] == [
        ("SP001", ((MAIN, 10), (OFFICE, 3)), 13, 512500.5), ("SP002", ((MAIN, 2.5),), 2.5, None)]
    assert not web_note.warnings

    # cell by cell (value, font, border, alignment, number format), merged ranges, widths, heights, hidden columns,
    # print setup: the same sheet
    a, w = openpyxl.load_workbook(app_file).active, openpyxl.load_workbook(web_file).active
    assert w.title == a.title == "出库单"

    def cells(ws):
        return {(c.row, c.column): (c.value, c.font.name, c.font.sz, bool(c.font.b), tuple(getattr(getattr(c.border, x), "style", None) for x in ("left", "right", "top", "bottom")),
                                    c.alignment.horizontal, bool(c.alignment.wrap_text), bool(c.alignment.shrink_to_fit), c.number_format)
                for row in ws.iter_rows() for c in row if c.has_style or c.value is not None}

    assert cells(w) == cells(a)
    assert sorted(map(str, w.merged_cells.ranges)) == sorted(map(str, a.merged_cells.ranges))
    dims = lambda ws: {k: (v.width, bool(v.hidden)) for k, v in ws.column_dimensions.items() if v.width}  # noqa: E731
    assert dims(w) == dims(a)
    assert {r: d.height for r, d in w.row_dimensions.items() if d.height} == \
        {r: d.height for r, d in a.row_dimensions.items() if d.height}
    assert (w.page_setup.orientation, w.page_setup.scale, w.page_setup.paperSize) == \
        (a.page_setup.orientation, a.page_setup.scale, int(a.page_setup.paperSize)) == ("landscape", 67, 9)
    assert w.print_area == a.print_area
    assert (w.print_options.horizontalCentered, w.page_margins.bottom) == (a.print_options.horizontalCentered,
                                                                           a.page_margins.bottom) == (True, 0)
    assert w["A1"].value == "CÔNG TY MẪU 样本公司" and w["A4"].value == "出库单 PHIẾU XUẤT KHO"


def test_a_web_file_dropped_in_the_folder_takes_each_place_once(conn, ws, goods, tmp_path):
    paint, sand = goods
    data = _input(paint, sand)
    web = _web_rows(conn, data, tmp_path)
    _web_file({"code": "PX261114-093015", "doc_date": "2026-11-14", "customer": "Công ty A", "phone": "0900 000 001",
               "contact": "", "address": ""}, web, ws.deliveries / "PhieuXuat_PX261114-093015.xlsx")
    deliveries.scan(conn, ws)
    levels = stock_levels(conn, by_location=True)
    assert (levels[(paint, MAIN)], levels[(paint, OFFICE)], levels[(sand, MAIN)]) == (40, 5, 17.5)
    doc = conn.execute("SELECT * FROM documents WHERE kind = 'delivery'").fetchone()
    assert (doc["code"], doc["location_set"], doc["status"]) == ("PX261114-093015", 1, "active")
    amounts = sorted(r[0] for r in conn.execute("SELECT amount FROM document_lines WHERE document_id = ? AND amount IS NOT NULL",
                                                (doc["id"],)))
    assert amounts == [6662506.5]
    assert deliveries.pending_count(conn) == 0 and deliveries.unplaced_count(conn) == 0
    deliveries.scan(conn, ws)  # read again: nothing more is taken
    assert stock_levels(conn, by_location=True) == levels


def test_a_staff_web_file_with_a_new_product_waits_in_pending(conn, ws, goods, tmp_path):
    """A new product typed on the web by staff (customer, 15/11/2026): the row has no code, so the app asks for it in
    Cần xử lý (Tạo mới) and records the rest of the note once that is done."""
    paint, sand = goods
    lines = [{"product_id": None, "new": {"name_vi": "Băng keo mới", "spec": "5cm", "unit": "cuộn"}, "qty_main": 3,
              "qty_office": 0, "unit_price": 10000, "note": ""}]
    src = tmp_path / "rows.json"
    src.write_text(json.dumps({"products": {}, "lines": lines}, ensure_ascii=False), encoding="utf-8")
    out = tmp_path / "rows_out.json"
    _node("rows", src, out)
    rows = json.loads(out.read_text(encoding="utf-8"))
    assert rows[0]["code"] == "" and rows[0]["name_vi"] == "Băng keo mới" and rows[0]["amount"] == 30000
    _web_file({"code": "W90", "doc_date": "2026-11-15", "customer": "Công ty A", "phone": "", "contact": "",
               "address": ""}, rows, ws.deliveries / "PhieuXuat_W90.xlsx")
    deliveries.scan(conn, ws)
    assert deliveries.pending_count(conn) == 1
    assert conn.execute("SELECT COUNT(*) FROM documents WHERE kind = 'delivery'").fetchone()[0] == 0


@pytest.mark.parametrize("currency", ["VND", "CNY"])
def test_a_draft_order_goes_both_ways_between_the_app_and_the_web(conn, ws, goods, tmp_path, currency):
    """Đơn nháp (21/11/2026): the web reads back the app's draft file (readDraft), and the app reads back the web's
    (load_draft), lines, places, prices, customer and currency alike; neither file is ever recorded by the scan."""
    from dibekho.core.receipts import NewProduct

    paint, sand = goods
    data = IssueInput(date(2026, 11, 20), "Công ty A", phone="0900 000 001", contact="Anh B", address="1 Đường X",
                      tax_code="0101234567", email="a@example.com", currency=currency, lines=[
                          IssueLineInput(paint, qty_main=10, qty_office=3, unit_price=6182.98, note="giao sáng"),
                          IssueLineInput(sand, qty_main=2.5, unit_price=None),
                          IssueLineInput(None, qty_office=4, unit_price=9000, new=NewProduct("Băng keo mới", "胶带", "5cm"))])
    path = issues.save_draft(conn, ws, data)
    out = tmp_path / "draft.json"
    _node("draft", path, out)
    web = json.loads(out.read_text(encoding="utf-8"))
    codes = {r["id"]: r["code"] for r in conn.execute("SELECT id, code FROM products")}
    assert {k: web[k] for k in ("code", "doc_date", "customer", "phone", "contact", "address", "tax_code", "email",
                                "currency")} == {
        "code": "N1", "doc_date": "2026-11-20", "customer": "Công ty A", "phone": "0900 000 001", "contact": "Anh B",
        "address": "1 Đường X", "tax_code": "0101234567", "email": "a@example.com", "currency": currency}
    assert [(ln["code"], ln["qty_main"], ln["qty_office"], ln["unit_price"], ln["note"]) for ln in web["lines"]] == [
        (codes[paint], 10, 3, 6182.98, "giao sáng"), (codes[sand], 2.5, 0, None, ""), ("", 0, 4, 9000, "")]
    assert (web["lines"][2]["name_vi"], web["lines"][2]["name_zh"], web["lines"][2]["spec"]) == ("Băng keo mới", "胶带", "5cm")

    # the web's draft of the same order, read by the app
    rows = _web_rows(conn, IssueInput(data.doc_date, data.customer_name, lines=data.lines[:2]), tmp_path)
    rows.append({"code": "", "name_vi": "Băng keo mới", "name_zh": "胶带", "spec": "5cm", "unit": "", "qty": 4,
                 "places": [[2, 4]], "unit_price": 9000, "amount": 36000, "note": ""})
    head = {"code": "WN2611201530", "doc_date": "2026-11-20", "customer": "Công ty A", "phone": "0900 000 001",
            "contact": "Anh B", "address": "1 Đường X", "tax_code": "0101234567", "email": "a@example.com",
            "letterhead": [], "currency": currency, "draft": True}
    web_file = _web_file(head, rows, tmp_path / "PhieuXuat_NHAP_WN2611201530.xlsx")
    code, back = issues.load_draft(conn, web_file)
    assert (code, back.currency, back.customer_name, back.tax_code) == ("WN2611201530", currency, "Công ty A", "0101234567")
    assert [(ln.product_id, ln.qty_main, ln.qty_office, ln.unit_price) for ln in back.lines] == [
        (paint, 10, 3, 6182.98), (sand, 2.5, 0, None), (None, 0, 4, 9000)]
    assert back.lines[2].new.name_vi == "Băng keo mới"


def test_an_online_order_file_from_the_web_reads_in_the_app(conn, goods, tmp_path):
    """22/12/2026: place 4 and the marketplace's order number survive the file; its own SW series."""
    paint, _ = goods
    products = {str(paint): dict(conn.execute("SELECT * FROM products WHERE id = ?", (paint,)).fetchone())}
    src, out = tmp_path / "in.json", tmp_path / "out.json"
    src.write_text(json.dumps({"products": products, "lines": [{"product_id": str(paint), "qty_online": 2,
                                                                "unit_price": 100, "note": ""}]}), encoding="utf-8")
    _node("rows", src, out)
    head = {"code": "SW3", "doc_date": "2026-12-22", "customer": "Shopee", "ref_code": "241222ABC"}
    note = read_delivery_note(_web_file(head, json.loads(out.read_text(encoding="utf-8")), tmp_path / "SW3.xlsx"))
    assert (note.code, note.customer_name, note.ref_code, note.tax_code) == ("SW3", "Shopee", "241222ABC", "")
    assert note.lines[0].places == ((4, 2.0),)
    head |= {"customer": "Công ty Mẫu", "platform": "Shopee", "phone": "0900000000"}
    note = read_delivery_note(_web_file(head, json.loads(out.read_text(encoding="utf-8")), tmp_path / "SW4.xlsx"))
    assert (note.customer_name, note.platform, note.ref_code, note.phone) == ("Công ty Mẫu", "Shopee", "241222ABC", "0900000000")

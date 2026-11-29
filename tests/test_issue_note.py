"""Phiếu xuất kho (14/11/2026): the app writes a stock issue note laid out like the shop's delivery notes and records
it at once; the file read again never counts twice; a product taken from both places is one line whose stock is
taken from each place (the hidden 'Lấy từ kho' column)."""

from datetime import date, datetime

import pytest

from dibekho import db
from dibekho.core import catalog, deliveries, issues, receipts, reset
from dibekho.core.issues import IssueInput, IssueLineInput
from dibekho.core.stock import (MAIN, OFFICE, Line, close_document, insert_document, is_mixed, set_location,
                                stock_count, stock_levels)
from dibekho.excel.delivery_note import read_delivery_note
from tests.conftest import make_note

NOW = datetime(2026, 11, 14, 9, 30, 15)


@pytest.fixture
def goods(conn):
    with db.transaction(conn):
        paint = catalog.create_product(conn, "Sơn chống thấm", "防水涂料", "20KG/thùng", "thùng", "Sơn")
        sand = catalog.create_product(conn, "Keo cố định cát", "固沙剂", "5KG", "can", "Keo")
        stock_count(conn, date(2026, 11, 1), {(paint, MAIN): 50, (paint, OFFICE): 8, (sand, MAIN): 20})
    return paint, sand


def places(conn, pid):
    levels = stock_levels(conn, by_location=True)
    return levels.get((pid, MAIN), 0), levels.get((pid, OFFICE), 0)


def note_for(paint, sand, **kw):
    return IssueInput(date(2026, 11, 14), kw.get("customer", "Công ty A"), phone="0900 000 001",
                      contact="Anh B", address="1 Đường X", lines=[
                          IssueLineInput(paint, qty_main=10, qty_office=3, unit_price=500000, note="giao sáng"),
                          IssueLineInput(sand, qty_main=2, unit_price=120000),
                      ])


def test_saving_takes_each_place_at_once_and_counts_the_revenue(conn, ws, goods):
    paint, sand = goods
    doc_id, path = issues.save(conn, ws, note_for(paint, sand))
    assert places(conn, paint) == (40, 5)
    assert places(conn, sand) == (18, 0)
    doc = conn.execute("SELECT * FROM documents WHERE id = ?", (doc_id,)).fetchone()
    assert (doc["kind"], doc["code"], doc["status"], doc["location_set"]) == ("delivery", "A1",
                                                                              "active", 1)
    assert is_mixed(conn, doc_id)
    amounts = sorted(r[0] for r in conn.execute("SELECT amount FROM document_lines WHERE document_id = ?",
                                                (doc_id,)))
    assert amounts == [240000, 6500000]
    customer = conn.execute("SELECT * FROM customers WHERE id = ?", (doc["customer_id"],)).fetchone()
    assert customer["name"] == "Công ty A"
    assert path.parent == ws.output / issues.FOLDER and path.exists()
    assert deliveries.unplaced_count(conn) == 0
    assert deliveries.pending_count(conn) == 0


def test_the_file_reads_back_with_codes_places_and_prices(conn, ws, goods):
    paint, sand = goods
    _, path = issues.save(conn, ws, note_for(paint, sand))
    note = read_delivery_note(path)
    assert note.code == "A1" and note.doc_date == date(2026, 11, 14)
    assert (note.customer_name, note.phone, note.contact, note.address) == ("Công ty A", "0900 000 001", "Anh B",
                                                                              "1 Đường X")
    got = [(ln.product_code, ln.places, ln.qty, ln.unit_price, ln.amount, ln.note) for ln in note.lines]
    assert got == [("SP001", ((MAIN, 10), (OFFICE, 3)), 13, 500000, 6500000, "giao sáng"),
                   ("SP002", ((MAIN, 2),), 2, 120000, 240000, "")]
    assert note.lines[0].name_zh == "防水涂料" and note.lines[0].name_vi == "Sơn chống thấm"
    assert note.total == 6740000
    assert not note.warnings


def test_scanning_again_or_dropping_the_copy_into_the_folder_never_counts_twice(conn, ws, goods):
    paint, sand = goods
    _, path = issues.save(conn, ws, note_for(paint, sand))
    deliveries.scan(conn, ws)
    (ws.deliveries / "ban-sao.xlsx").write_bytes(path.read_bytes())
    result = deliveries.scan(conn, ws)
    assert result.imported == [] and len(result.copies) == 1  # the user is told, not left wondering
    assert places(conn, paint) == (40, 5)
    assert conn.execute("SELECT COUNT(*) FROM documents WHERE kind = 'delivery'").fetchone()[0] == 1
    assert deliveries.pending_count(conn) == 0


def test_a_file_from_elsewhere_is_recorded_by_product_code_even_if_renamed(conn, ws, goods):
    """The web page writes the same file; the app reads it by code, the product may have been renamed."""
    paint, sand = goods
    from dibekho.excel.issue_note import IssueHead, IssueRow, write_issue_note

    write_issue_note(ws.deliveries / "tu-web.xlsx", IssueHead("PX261114-120000", date(2026, 11, 14), "Khách Mẫu"),
                     [IssueRow("SP002", "Tên cũ của keo", "", "5KG", 4, [(OFFICE, 4)])])
    with db.transaction(conn):
        catalog.update_product(conn, sand, name_vi="Keo cát mới")
    deliveries.scan(conn, ws)
    assert places(conn, sand) == (20, -4)
    assert deliveries.pending_count(conn) == 0 and deliveries.unplaced_count(conn) == 0


def test_cancel_gives_back_each_place(conn, ws, goods):
    paint, sand = goods
    doc_id, _ = issues.save(conn, ws, note_for(paint, sand))
    with db.transaction(conn):
        close_document(conn, doc_id)
    assert places(conn, paint) == (50, 8) and places(conn, sand) == (20, 0)


def test_a_mixed_note_cannot_be_moved_to_one_place_but_a_single_place_one_can(conn, ws, goods):
    paint, sand = goods
    doc_id, _ = issues.save(conn, ws, note_for(paint, sand))
    with pytest.raises(ValueError):
        with db.transaction(conn):
            set_location(conn, doc_id, OFFICE)
    single = IssueInput(date(2026, 11, 14), "Công ty A", lines=[IssueLineInput(sand, qty_main=1)])
    doc2, _ = issues.save(conn, ws, single)
    with db.transaction(conn):
        set_location(conn, doc2, OFFICE)
    assert places(conn, sand) == (18, -1)
    line_place = conn.execute("SELECT location_id FROM document_lines WHERE document_id = ?", (doc2,)).fetchone()[0]
    assert line_place == OFFICE


def test_read_again_keeps_the_places_of_the_file(conn, ws, goods):
    paint, sand = goods
    doc_id, _ = issues.save(conn, ws, note_for(paint, sand))
    deliveries.reread_document(conn, ws, doc_id)
    deliveries.scan(conn, ws)
    assert places(conn, paint) == (40, 5) and places(conn, sand) == (18, 0)
    assert deliveries.unplaced_count(conn) == 0


def test_reset_stock_reads_the_issue_notes_again(conn, ws, goods):
    paint, sand = goods
    issues.save(conn, ws, note_for(paint, sand))
    reset.reset_stock(conn, ws)
    deliveries.scan(conn, ws)
    assert conn.execute("SELECT COUNT(*) FROM documents WHERE kind = 'delivery' AND status = 'active'"
                        ).fetchone()[0] == 1
    assert deliveries.unplaced_count(conn) == 0


def test_problems_and_prices(conn, ws, goods):
    paint, sand = goods
    empty = IssueInput(date(2026, 11, 14), "", lines=[IssueLineInput(paint), IssueLineInput(paint, 1)])
    keys = [k for k, _ in issues.problems(conn, empty)]
    assert keys == ["issue.need_customer"]
    twice = IssueInput(date(2026, 11, 14), "A", lines=[IssueLineInput(paint, 1), IssueLineInput(paint, 2)])
    assert issues.problems(conn, twice) == []  # the same product at two prices (user, 15/11/2026)
    together = IssueInput(date(2026, 11, 14), "A", lines=[IssueLineInput(paint, 30), IssueLineInput(paint, 30)])
    assert issues.short_of(conn, together) == [(paint, MAIN, 60, 50)]  # the lines of one product count together
    assert issues.problems(conn, IssueInput(date(2026, 11, 14), "A")) == [("issue.need_lines", {})]
    short = issues.short_of(conn, IssueInput(date(2026, 11, 14), "A", lines=[IssueLineInput(paint, 60, 9)]))
    assert short == [(paint, MAIN, 60, 50), (paint, OFFICE, 9, 8)]
    assert issues.last_price(conn, "Công ty A", paint) is None
    issues.save(conn, ws, note_for(paint, sand))
    assert issues.last_price(conn, "Công ty A", paint) == 500000
    assert issues.last_price(conn, "Khách khác", paint) == 500000
    # in the other currency: at the rate given, else none
    assert issues.last_price(conn, "Công ty A", paint, "CNY", 4000) == 125
    assert issues.last_price(conn, "Công ty A", paint, "CNY") is None


def test_what_a_receipt_is_worth(conn, goods):
    """The estimate of goods in (the owner, 29/11/2026): the newest priced order of each product, any customer, in
    its own money, dong and yuan never added. A customer return is estimated the same way."""
    paint, sand = goods

    def sold(day, price, product=paint, currency="VND", code="1"):
        with db.transaction(conn):
            doc = insert_document(conn, "delivery", date(2026, 11, day), [Line(product, 1, unit_price=price)],
                                  code=code, code_norm=code)
            conn.execute("UPDATE documents SET currency = ? WHERE id = ?", (currency, doc))
        return doc

    assert receipts.latest_prices(conn) == {}
    sold(10, 500000)
    assert receipts.latest_prices(conn) == {paint: (500000, "VND")}
    yuan = sold(12, 12.5, currency="CNY", code="2")
    sold(11, 400000, code="3")  # entered later, dated earlier: not the latest
    assert receipts.latest_prices(conn)[paint] == (12.5, "CNY")
    sold(13, None, code="4")  # no price on it: skipped
    assert receipts.latest_prices(conn)[paint] == (12.5, "CNY")
    sold(12, 450000, code="5")  # the same day: the one recorded last
    assert receipts.latest_prices(conn)[paint] == (450000, "VND")
    with db.transaction(conn):
        conn.execute("UPDATE documents SET status = 'cancelled' WHERE kind = 'delivery' AND id <> ?", (yuan,))
    assert receipts.latest_prices(conn) == {paint: (12.5, "CNY")}

    sold(14, 120000, product=sand, code="6")
    with db.transaction(conn):
        glue = catalog.create_product(conn, "Keo chưa bán", unit="can")
    lines = [{"product_id": p, "qty": q, "unit_price": None} for p, q in ((paint, 4), (sand, 3), (glue, 9))]
    values = receipts.line_values(lines, receipts.latest_prices(conn))
    assert values == [(12.5, 50.0, "CNY"), (120000, 360000, "VND"), (None, None, "VND")]
    assert receipts.total_value(values) == receipts.Value(vnd=360000, cny=50, priced=2, unpriced=1)

    # a customer return: the latest price too, not the refund saved on it (which is left as it was)
    with db.transaction(conn):
        back = insert_document(conn, "receipt", date(2026, 11, 15), [Line(sand, 2, unit_price=90000, amount=180000)],
                               code="HV900", code_norm="HV900")
        conn.execute("UPDATE documents SET receipt_source = 'return' WHERE id = ?", (back,))
    assert receipts.list_values(conn, [{"id": back}])[back] == receipts.Value(vnd=240000, priced=1)
    assert conn.execute("SELECT unit_price, amount FROM document_lines WHERE document_id = ?",
                        (back,)).fetchone()[:] == (90000, 180000)


def test_a_yuan_note_is_written_and_recorded_in_yuan(conn, ws, goods):
    """currency CNY (user, 21/11/2026): the prices as typed, the file says CNY / ¥ / NHÂN DÂN TỆ, the document is CNY
    with the window's rate; a later dong note gets that price turned at the rate given; editing keeps the currency."""
    import openpyxl

    from dibekho.excel.delivery_note import read_delivery_note
    from dibekho.excel.issue_note import MONEY_CNY

    paint, sand = goods
    data = IssueInput(date(2026, 11, 14), "Công ty A", currency="CNY", fx_rate=3800.0,
                      lines=[IssueLineInput(paint, qty_main=3, unit_price=12.5), IssueLineInput(sand, qty_main=1)])
    doc_id, path = issues.save(conn, ws, data)
    note = read_delivery_note(path)
    assert note.currency == "CNY"
    sheet = openpyxl.load_workbook(path).active
    money = [c for row in sheet.iter_rows() for c in row if isinstance(c.value, (int, float)) and c.number_format == MONEY_CNY]
    assert [c.value for c in money] == [12.5, 37.5, 37.5]  # price, amount, total
    assert "BA MƯƠI BẢY NHÂN DÂN TỆ NĂM MƯƠI XU" in [c.value for row in sheet.iter_rows() for c in row]
    doc = conn.execute("SELECT currency, fx_rate FROM documents WHERE id = ?", (doc_id,)).fetchone()
    assert (doc["currency"], doc["fx_rate"]) == ("CNY", 3800.0)
    assert conn.execute("SELECT unit_price, amount FROM document_lines WHERE document_id = ? AND product_id = ?",
                        (doc_id, paint)).fetchone()[:] == (12.5, 37.5)
    assert issues.last_price(conn, "Công ty A", paint, "VND", 4000) == 50000  # yuan at the rate given
    assert issues.last_price(conn, "Công ty A", paint, "VND") == 47500  # else the note's own rate
    code, loaded = issues.load(conn, doc_id)
    assert (loaded.currency, loaded.fx_rate, loaded.lines[0].unit_price) == ("CNY", 3800.0, 12.5)
    new_id, _ = issues.edit(conn, ws, doc_id, loaded)
    assert conn.execute("SELECT code, currency FROM documents WHERE id = ?", (new_id,)).fetchone()[:] == (code, "CNY")


def test_new_products_are_made_once_and_go_below_zero(conn, ws, goods):
    """★ Mặt hàng mới on a note (customer, 15/11/2026): one product for two rows of it (two prices), no stock warning."""
    from dibekho.core.receipts import NewProduct

    paint, sand = goods
    tape = NewProduct("Băng keo mới", spec="5cm", unit="cuộn")
    data = IssueInput(date(2026, 11, 14), "Công ty A", lines=[
        IssueLineInput(None, qty_main=3, unit_price=10000, new=tape),
        IssueLineInput(None, qty_office=2, unit_price=9000, new=NewProduct("Băng  keo MỚI", spec="5cm", unit="cuộn")),
        IssueLineInput(sand, qty_main=1)])
    assert issues.problems(conn, data) == [] and issues.short_of(conn, data) == []
    assert issues.same_as_existing(conn, data) == []
    doc_id, _ = issues.save(conn, ws, data)
    made = conn.execute("SELECT id FROM products WHERE name_vi LIKE 'Băng keo%'").fetchall()
    assert len(made) == 1
    assert places(conn, made[0][0]) == (-3, -2)
    assert conn.execute("SELECT COUNT(*) FROM document_lines WHERE document_id = ?", (doc_id,)).fetchone()[0] == 3
    assert deliveries.pending_count(conn) == 0
    nameless = IssueInput(date(2026, 11, 14), "A", lines=[IssueLineInput(None, 1, new=NewProduct(" "))])
    assert [k for k, _ in issues.problems(conn, nameless)] == ["receipt_form.new_needs_name"]
    looks = IssueInput(date(2026, 11, 14), "A", lines=[IssueLineInput(None, 1, new=NewProduct("Sơn chống thấm",
                                                                                              spec="20KG/thùng"))])
    assert issues.same_as_existing(conn, looks)[0][1]["id"] == paint


def test_a_note_that_fails_leaves_no_new_product(conn, ws, goods, monkeypatch):
    from dibekho.core.receipts import NewProduct

    paint, sand = goods
    monkeypatch.setattr(issues, "write_issue_note", lambda *a, **k: (_ for _ in ()).throw(OSError("đĩa đầy")))
    data = IssueInput(date(2026, 11, 14), "Công ty A", lines=[IssueLineInput(None, 2, new=NewProduct("Hàng lạ"))])
    with pytest.raises(OSError):
        issues.save(conn, ws, data)
    assert conn.execute("SELECT COUNT(*) FROM products").fetchone()[0] == 2
    assert conn.execute("SELECT COUNT(*) FROM documents WHERE kind = 'delivery'").fetchone()[0] == 0


def test_customer_notes_without_the_new_columns_read_as_before(tmp_path):
    note = read_delivery_note(make_note(tmp_path / "a.xlsx"))
    assert all(ln.product_code == "" and ln.places == () for ln in note.lines)
    assert note.title == "销售单 PHIẾU GIAO HÀNG"
    assert note.letterhead == ["CÔNG TY TNHH VẬT LIỆU CHỐNG THẤM MẪU", "Hà Nội"]


def test_the_note_has_the_grid_of_a_delivery_note(conn, ws, goods):
    """The user: the two notes laid out alike. Seven visible columns, the place and code hidden, not printed."""
    import openpyxl

    paint, sand = goods
    with db.transaction(conn):
        db.set_meta(conn, deliveries.LETTERHEAD_KEY, '["CÔNG TY MẪU", "Số 1 Đường Mẫu"]')
    _, path = issues.save(conn, ws, note_for(paint, sand))
    sheet = openpyxl.load_workbook(path).active
    assert (sheet["A1"].value, sheet["A2"].value, sheet["A4"].value) == ("CÔNG TY MẪU", "Số 1 Đường Mẫu",
                                                                         "出库单 PHIẾU XUẤT KHO")
    assert [sheet.cell(row=9, column=c).value.split("\n")[-1] for c in range(1, 8)] == [
        "STT", "Tên hàng", "QUY CÁCH ", "Số lượng", "VND", "VND", "Ghi chú"]
    assert sheet.column_dimensions["H"].hidden and sheet.column_dimensions["I"].hidden
    assert sheet.print_area == "'出库单'!$A$1:$G$13"
    assert sheet["B12"].value == "SÁU TRIỆU BẢY TRĂM BỐN MƯƠI NGHÌN VIỆT NAM ĐỒNG"
    assert sheet["F12"].value == 6740000 and sheet["D12"].value.endswith("15")
    merged = set(map(str, sheet.merged_cells.ranges))
    assert {"A5:B7", "C5:E5", "F5:G5", "C7:E7", "F7:G7", "A8:E8", "B12:C12", "A13:C13"} <= merged


def test_empty_phone_and_contact_keep_their_label_and_read_as_empty(tmp_path):
    from dibekho.excel.issue_note import IssueHead, IssueRow, write_issue_note

    path = write_issue_note(tmp_path / "x.xlsx", IssueHead("PX1", date(2026, 11, 14), "Khách Mẫu"),
                            [IssueRow("SP001", "Sơn", "", "", 1, [(MAIN, 1)])])
    note = read_delivery_note(path)
    assert (note.customer_name, note.phone, note.contact, note.address) == ("Khách Mẫu", "", "", "")
    assert note.title == "出库单 PHIẾU XUẤT KHO" and note.letterhead == []


def test_an_edited_quantity_drops_the_split_and_the_app_asks_where(conn, ws, goods):
    """Edited in Excel (13 -> 12): the hidden split no longer adds up; the new version asks for the place."""
    import openpyxl

    paint, sand = goods
    doc_id, _ = issues.save(conn, ws, note_for(paint, sand))
    scanned = next(ws.deliveries_done.glob("PhieuXuat_*.xlsx"))
    wb = openpyxl.load_workbook(scanned)
    wb.active["D10"] = 12
    wb.save(scanned)
    deliveries.scan(conn, ws)
    row = conn.execute("SELECT hash FROM scanned_files WHERE status = 'changed'").fetchone()
    deliveries.replace_changed(conn, ws, row["hash"])
    new = conn.execute("SELECT * FROM documents WHERE kind = 'delivery' AND status = 'active'").fetchone()
    assert new["id"] != doc_id and new["location_set"] == 0
    assert places(conn, paint) == (38, 8)


def test_vnd_words():
    from dibekho.excel.issue_note import vnd_words

    assert vnd_words(2376000) == "HAI TRIỆU BA TRĂM BẢY MƯƠI SÁU NGHÌN VIỆT NAM ĐỒNG"
    assert vnd_words(1005000) == "MỘT TRIỆU KHÔNG TRĂM LINH NĂM NGHÌN VIỆT NAM ĐỒNG"
    assert vnd_words(21015) == "HAI MƯƠI MỐT NGHÌN KHÔNG TRĂM MƯỜI LĂM VIỆT NAM ĐỒNG"
    assert vnd_words(2000000000) == "HAI TỶ VIỆT NAM ĐỒNG"
    assert vnd_words(0) == "KHÔNG VIỆT NAM ĐỒNG"


def test_the_company_lines_set_by_the_shop_stay_and_an_edited_note_takes_them(conn, ws, goods):
    """User, 27/11/2026: 'tỉnh' became 'thành phố' in the address; set in Cài đặt, it must not come back from the
    next delivery note, and saving an old note again prints it."""
    import openpyxl

    deliveries.set_letterhead(conn, "样本公司 \n CÔNG TY MẪU", "  Số 1, tỉnh Mẫu ")
    assert deliveries.letterhead(conn) == ["样本公司\nCÔNG TY MẪU", "Số 1, tỉnh Mẫu"]
    doc_id, _ = issues.save(conn, ws, note_for(*goods))
    deliveries.set_letterhead(conn, "样本公司\nCÔNG TY MẪU", "Số 1, thành phố Mẫu")
    _, data = issues.load(conn, doc_id)
    _, path = issues.edit(conn, ws, doc_id, data)
    cells = [str(c) for row in openpyxl.load_workbook(path).active.iter_rows(values_only=True) for c in row if c]
    assert "Số 1, thành phố Mẫu" in cells and "Số 1, tỉnh Mẫu" not in cells
    deliveries.set_letterhead(conn, "", "")
    assert deliveries.letterhead(conn) == []


def test_the_letterhead_comes_from_the_shops_notes_never_from_an_issue_note(conn, ws, goods):
    paint, sand = goods
    note = read_delivery_note(make_note(ws.deliveries / "phieu.xlsx"))
    with db.transaction(conn):
        deliveries.map_line(conn, note.lines[0].key, paint)
    deliveries.scan(conn, ws)
    assert deliveries.letterhead(conn) == ["CÔNG TY TNHH VẬT LIỆU CHỐNG THẤM MẪU", "Hà Nội"]
    with db.transaction(conn):
        db.set_meta(conn, deliveries.LETTERHEAD_KEY, '["CÔNG TY MẪU"]')
    issues.save(conn, ws, note_for(paint, sand))  # read back, but an issue note never sets it
    assert deliveries.letterhead(conn) == ["CÔNG TY MẪU"]


def test_a_row_retyped_to_another_product_is_read_by_its_new_name(conn, ws, goods):
    """The hidden code belongs to the row as written: retyped in Excel, the row is the product its name says."""
    import openpyxl

    paint, sand = goods
    issues.save(conn, ws, note_for(paint, sand))
    sand_key = read_delivery_note(next(ws.deliveries_done.glob("PhieuXuat_*.xlsx"))).lines[1].key
    with db.transaction(conn):
        deliveries.map_line(conn, sand_key, sand)
    scanned = next(ws.deliveries_done.glob("PhieuXuat_*.xlsx"))
    wb = openpyxl.load_workbook(scanned)
    wb.active["B10"], wb.active["C10"] = wb.active["B11"].value, wb.active["C11"].value  # row 1 now says: the sand
    wb.save(scanned)
    note = read_delivery_note(scanned)
    assert note.lines[0].product_code == "" and note.lines[0].places == ()
    assert note.lines[1].product_code == "SP002"  # untouched rows keep theirs
    deliveries.scan(conn, ws)
    row = conn.execute("SELECT hash FROM scanned_files WHERE status = 'changed'").fetchone()
    deliveries.replace_changed(conn, ws, row["hash"])
    new = conn.execute("SELECT id FROM documents WHERE kind = 'delivery' AND status = 'active'").fetchone()["id"]
    products = [r[0] for r in conn.execute("SELECT product_id FROM document_lines WHERE document_id = ? ORDER BY line_no",
                                           (new,))]
    assert products == [sand, sand]


def test_a_copy_dropped_in_the_folder_goes_to_da_xu_ly_too(conn, ws, goods):
    paint, sand = goods
    _, path = issues.save(conn, ws, note_for(paint, sand))
    (ws.deliveries / "ban-sao.xlsx").write_bytes(path.read_bytes())
    result = deliveries.scan(conn, ws)
    assert len(result.copies) == 1
    assert not (ws.deliveries / "ban-sao.xlsx").exists() and (ws.deliveries_done / "ban-sao.xlsx").exists()
    assert conn.execute("SELECT COUNT(*) FROM documents WHERE kind = 'delivery'").fetchone()[0] == 1


def test_the_order_window_shows_both_places_of_a_split_line(ws):
    import os

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    from dibekho import i18n
    from dibekho.core.workspace import Config
    from dibekho.ui.common import AppContext
    from dibekho.ui.details import DocumentDialog

    QApplication.instance() or QApplication([])
    i18n.set_language("vi")
    ctx = AppContext(Config(workspace=str(ws.root), language="vi", device_id="x", device_name="t"), ws)
    try:
        with db.transaction(ctx.conn):
            paint = catalog.create_product(ctx.conn, "Sơn chống thấm", "防水涂料", "20KG/thùng", "thùng", "Sơn")
            sand = catalog.create_product(ctx.conn, "Keo cố định cát", "固沙剂", "5KG", "can", "Keo")
        doc_id, _ = issues.save(ctx.conn, ws, note_for(paint, sand))
        d = DocumentDialog(ctx, doc_id)
        headers = [d.table.horizontalHeaderItem(c).text() for c in range(d.table.columnCount())]
        place = headers.index(i18n.t("col.place"))
        assert d.table.item(0, place).text() == "Kho tổng 10 · Văn phòng Hà Nội 3"
        assert d.table.item(1, place).text() == "Kho tổng"
        d.close()
    finally:
        ctx.close()


def test_deleting_an_issue_note_frees_its_number_and_leaves_no_trace(conn, ws, goods):
    """User, 14/11/2026: the shop counts its revenue by these numbers; a wrong note deleted gives its number back."""
    paint, sand = goods
    issues.save(conn, ws, note_for(paint, sand))
    doc2, path2 = issues.save(conn, ws, IssueInput(date(2026, 11, 14), "Công ty A",
                                                   lines=[IssueLineInput(sand, qty_main=1)]))
    assert issues.new_code(conn) == "A3"
    with db.transaction(conn):
        moved = issues.delete(conn, ws, doc2)
    assert moved == 2 and not path2.exists() and (ws.output / issues.FOLDER / issues.DELETED / path2.name).exists()
    assert issues.new_code(conn) == "A2"
    assert places(conn, sand) == (18, 0)  # only A1's 2 remain taken
    assert conn.execute("SELECT COUNT(*) FROM documents WHERE id = ?", (doc2,)).fetchone()[0] == 0
    deliveries.scan(conn, ws)  # its file is gone from the folder: nothing comes back
    assert conn.execute("SELECT COUNT(*) FROM documents WHERE kind = 'delivery'").fetchone()[0] == 1
    assert deliveries.pending_count(conn) == 0
    doc3, _ = issues.save(conn, ws, IssueInput(date(2026, 11, 14), "Công ty A", lines=[IssueLineInput(sand, 1)]))
    assert conn.execute("SELECT code FROM documents WHERE id = ?", (doc3,)).fetchone()[0] == "A2"
    with pytest.raises(ValueError):
        with db.transaction(conn):
            issues.delete(conn, ws, conn.execute("SELECT id FROM documents WHERE kind = 'stock_count'").fetchone()[0])


def test_a_web_issue_file_dropped_in_the_folder_links_to_the_note_already_recorded(conn, ws, goods):
    """The owner's note saved on the web (cloud 015) comes down by the sync, without a file: its file put into the
    folder later links to it and takes nothing more."""
    from dibekho.core.stock import Line, insert_document
    from dibekho.excel.issue_note import IssueHead, IssueRow, write_issue_note

    paint, sand = goods
    with db.transaction(conn):
        doc = insert_document(conn, "delivery", date(2026, 11, 14), [Line(sand, 4, line_no=9)], code="W5",
                              code_norm="W5", customer_id=catalog.upsert_customer(conn, "Khách Mẫu"))
    before = places(conn, sand)
    write_issue_note(ws.deliveries / "PhieuXuat_W5.xlsx", IssueHead("W5", date(2026, 11, 14), "Khách Mẫu"),
                     [IssueRow("SP002", "Keo cố định cát", "固沙剂", "5KG", 4, [(MAIN, 4)])])
    result = deliveries.scan(conn, ws)
    assert result.imported == [] and places(conn, sand) == before
    assert tuple(conn.execute("SELECT document_id, status FROM scanned_files").fetchone()) == (doc, "imported")
    assert deliveries.pending_count(conn) == 0


def test_the_note_follows_the_template_of_18_11(tmp_path):
    """The user's template (MST / email row): fonts, widths, heights, the line under the address, the print setup."""
    import openpyxl

    from dibekho.excel.issue_note import IssueHead, IssueRow, write_issue_note

    path = write_issue_note(tmp_path / "x.xlsx", IssueHead("A1", date(2026, 6, 22), "Công ty A", tax_code="0101"),
                            [IssueRow("SP001", "Sơn", "", "", 1, [(MAIN, 1)])])
    ws = openpyxl.load_workbook(path).active
    assert ws["A5"].value == "客户名称 ( Tên khách hàng ):  Công ty A"
    assert {a: ws[a].font.name for a in ("A5", "F5", "F6", "F7", "A11", "D11", "C5", "C6", "C7", "A8")} == {
        "A5": "宋体", "F5": "宋体", "F6": "宋体", "F7": "宋体", "A11": "宋体", "D11": "宋体",
        "C5": "Times New Roman", "C6": "Times New Roman", "C7": "Times New Roman", "A8": "Times New Roman"}
    assert [ws.column_dimensions[c].width for c in "ABCDEFG"] == [17.0, 62.6640625, 38.33203125, 13.0, 34.6640625,
                                                                 25.0, 25.83203125]
    assert [ws.row_dimensions[r].height for r in range(1, 13)] == [61.0, 41.0, 9.0, 40.0, 54.0, 54.0, 44.25, 32.0,
                                                                  54.0, 152.0, 83.0, 43.75]
    assert all(ws.cell(8, c).border.bottom.style == "thin" for c in range(1, 8))
    assert ws.print_options.horizontalCentered and ws.page_margins.bottom == 0


# ---- editing a note already issued (customer, 19/11/2026) ----------------------------------------------------------

def test_editing_keeps_the_code_changes_quantities_and_prices_and_recounts_the_stock(conn, ws, goods):
    paint, sand = goods
    doc, path = issues.save(conn, ws, note_for(paint, sand))  # A1: paint 10 + 3, sand 2
    issues.save(conn, ws, IssueInput(date(2026, 11, 14), "Công ty A", lines=[IssueLineInput(sand, qty_main=1)]))  # A2
    code, data = issues.load(conn, doc)
    assert code == "A1" and data.customer_name == "Công ty A" and data.phone == "0900 000 001"
    by = {ln.product_id: ln for ln in data.lines}
    assert (by[paint].qty_main, by[paint].qty_office, by[paint].unit_price, by[paint].note) == (10, 3, 500000, "giao sáng")
    assert (by[sand].qty_main, by[sand].qty_office) == (2, 0)

    by[paint].qty_main, by[paint].qty_office, by[paint].unit_price = 4, 0, 450000
    data.lines = [by[paint]]  # the sand line is dropped
    new_doc, new_path = issues.edit(conn, ws, doc, data)
    assert places(conn, paint) == (46, 8) and places(conn, sand) == (19, 0)  # only A2's 1 sand is taken
    rows = conn.execute("SELECT code, status FROM documents WHERE kind = 'delivery' ORDER BY id").fetchall()
    assert [tuple(r) for r in rows] == [("A2", "active"), ("A1", "active")]  # no hole, no extra version
    assert [tuple(r) for r in conn.execute("SELECT qty, unit_price, amount FROM document_lines WHERE document_id = ?",
                                           (new_doc,))] == [(4, 450000, 1800000)]
    assert new_path.exists() and new_path.name == "PhieuXuat_A1.xlsx"
    assert (ws.deliveries_done / "PhieuXuat_A1.xlsx").exists()
    assert len(list((ws.output / issues.FOLDER / issues.EDITED).glob("*.xlsx"))) == 2  # the old pair is kept apart
    assert issues.new_code(conn) == "A3"
    deliveries.scan(conn, ws)  # nothing comes back from the old files
    assert places(conn, paint) == (46, 8) and deliveries.pending_count(conn) == 0
    reset.reset_stock(conn, ws)
    deliveries.scan(conn, ws)  # read again from the files: the same result
    assert [tuple(r) for r in conn.execute("SELECT qty, unit_price FROM document_lines l JOIN documents d "
                                           "ON d.id = l.document_id WHERE d.code = 'A1'")] == [(4, 450000)]


def test_a_note_edited_twice_and_then_deleted_leaves_nothing(conn, ws, goods):
    paint, sand = goods
    doc, _ = issues.save(conn, ws, note_for(paint, sand))
    for qty in (5, 6):
        _, data = issues.load(conn, doc)
        data.lines[0].qty_main = qty
        doc, _ = issues.edit(conn, ws, doc, data)
    assert places(conn, paint)[0] == 50 - 6
    with db.transaction(conn):
        issues.delete(conn, ws, doc)
    assert places(conn, paint) == (50, 8) and places(conn, sand) == (20, 0)
    assert conn.execute("SELECT COUNT(*) FROM documents WHERE kind = 'delivery'").fetchone()[0] == 0


def test_a_failed_edit_leaves_the_old_note_and_its_files_as_they_were(conn, ws, goods, monkeypatch):
    paint, sand = goods
    doc, path = issues.save(conn, ws, note_for(paint, sand))
    _, data = issues.load(conn, doc)
    data.lines[0].qty_main = 1
    monkeypatch.setattr(issues, "write_issue_note", lambda *a, **k: (_ for _ in ()).throw(OSError("disk full")))
    with pytest.raises(OSError):
        issues.edit(conn, ws, doc, data)
    assert places(conn, paint) == (40, 5)
    assert conn.execute("SELECT status FROM documents WHERE id = ?", (doc,)).fetchone()[0] == "active"
    assert path.exists() and (ws.deliveries_done / path.name).exists()
    deliveries.scan(conn, ws)
    assert places(conn, paint) == (40, 5)


def test_only_notes_of_this_system_can_be_edited(conn, ws, goods):
    paint, sand = goods
    doc, _ = issues.save(conn, ws, note_for(paint, sand))
    assert issues.can_edit(conn.execute("SELECT * FROM documents WHERE id = ?", (doc,)).fetchone())
    with db.transaction(conn):
        close_document(conn, doc, "cancelled")
    assert not issues.can_edit(conn.execute("SELECT * FROM documents WHERE id = ?", (doc,)).fetchone())
    with pytest.raises(ValueError):
        issues.load(conn, doc)
    stock = conn.execute("SELECT id FROM documents WHERE kind = 'stock_count'").fetchone()[0]
    with pytest.raises(ValueError):
        issues.edit(conn, ws, stock, note_for(paint, sand))


def test_a_web_note_without_a_file_is_edited_from_its_lines(conn, ws, goods):
    from dibekho.core.stock import Line, insert_document

    paint, sand = goods
    with db.transaction(conn):
        doc = insert_document(conn, "delivery", date(2026, 11, 14), [Line(sand, 4, line_no=1, unit_price=100000,
                                                                          amount=400000)],
                              code="W5", code_norm="W5", customer_id=catalog.upsert_customer(conn, "Khách Mẫu"))
    code, data = issues.load(conn, doc)
    assert code == "W5" and (data.lines[0].qty_main, data.lines[0].unit_price) == (4, 100000)
    data.lines[0].qty_main = 6
    new_doc, path = issues.edit(conn, ws, doc, data)
    assert places(conn, sand) == (14, 0) and path.name == "PhieuXuat_W5.xlsx"
    assert conn.execute("SELECT code FROM documents WHERE id = ?", (new_doc,)).fetchone()[0] == "W5"


def test_short_of_counts_the_goods_of_the_note_being_replaced_as_free(conn, ws, goods):
    paint, sand = goods
    doc, _ = issues.save(conn, ws, note_for(paint, sand))  # takes 10 of 50 main
    _, data = issues.load(conn, doc)
    data.lines[0].qty_main = 50
    assert issues.short_of(conn, data)  # stock now: 40
    assert issues.short_of(conn, data, issues.load(conn, doc)[1]) == []

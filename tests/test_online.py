"""Online marketplace orders (22/12/2026): the parts the Windows app shares with the Mac app so far (the fourth place,
the note's cells, the master-data column)."""

from datetime import date

import openpyxl
import pytest

from dibekho import db
from dibekho.core import advice, catalog, deliveries, issues, queries, receipts, stats
from dibekho.core.issues import IssueInput, IssueLineInput
from dibekho.core.receipts import ONLINE_RETURN, ReceiptInput, ReceiptLineInput
from dibekho.core.stock import MAIN, ONLINE, set_location, stock_count, stock_levels
from dibekho.core.text import is_online
from dibekho.excel import master_data
from dibekho.excel.delivery_note import read_delivery_note
from dibekho.excel.issue_note import IssueHead, IssueRow, write_issue_note


def test_which_codes_are_online_orders():
    for code in ("S1", "s12", "SW3", "sw3", " S7 "):
        assert is_online(code), code
    for code in ("", None, "A1", "W2", "160", "S", "SW", "S12-A", "S 12", "S5#2", "SP008"):
        assert not is_online(code), code


def test_the_fourth_place(tmp_path):
    conn = db.connect(tmp_path / "kho.sqlite")
    assert conn.execute("SELECT code FROM locations WHERE id = 4").fetchone()[0] == "online"
    conn.close()


@pytest.mark.parametrize("ref", ["241222ABCXYZ", ""])
def test_the_note_keeps_the_marketplace_order_number(tmp_path, ref):
    head = IssueHead("S3", date(2026, 12, 22), "Shopee", ref_code=ref)
    rows = [IssueRow("SP001", "Keo mẫu", "", "1KG", 2, places=[(4, 2)], unit_price=1000, amount=2000)]
    note = read_delivery_note(write_issue_note(tmp_path / "S3.xlsx", head, rows))
    assert (note.code, note.customer_name, note.ref_code, note.tax_code) == ("S3", "Shopee", ref, "")
    assert note.lines[0].places == ((4, 2.0),)


def test_a_shop_note_keeps_its_tax_code(tmp_path):
    head = IssueHead("A3", date(2026, 12, 22), "Khách Mẫu", tax_code="0100000000")
    path = write_issue_note(tmp_path / "A3.xlsx", head, [IssueRow("SP001", "Keo mẫu", "", "1KG", 2)])
    note = read_delivery_note(path)
    assert (note.tax_code, note.ref_code) == ("0100000000", "")


@pytest.mark.parametrize("extra", [0, 1, 2])  # today's file; before Kho sàn; before Văn phòng Bắc Ninh
def test_the_stock_note_column_of_older_master_files(tmp_path, extra):
    conn = db.connect(tmp_path / "kho.sqlite")
    conn.execute("INSERT INTO products(code, name_vi, stock_note) VALUES('SP001', 'Keo mẫu', 'móp thùng')")
    path = master_data.export(tmp_path / "goc.xlsx", conn)
    conn.close()
    wb = openpyxl.load_workbook(path)
    ws = wb.worksheets[2]
    for _ in range(extra):
        ws.delete_cols(ws.max_column - 1)  # the place column just before the note
    wb.save(path)
    assert master_data.read(path)[2][0].note == "móp thùng"


DAY = date(2026, 12, 22)


@pytest.fixture
def paint(conn):
    with db.transaction(conn):
        pid = catalog.create_product(conn, "Sơn mẫu", "", "20KG", "thùng", "Sơn")
        stock_count(conn, date(2026, 12, 1), {(pid, MAIN): 50, (pid, ONLINE): 20})
    return pid


def online_order(pid, qty=3, price=200000, ref="241222ABC"):
    return IssueInput(DAY, "Shopee", lines=[IssueLineInput(pid, qty_online=qty, unit_price=price)], online=True,
                      ref_code=ref)


def shop_order(pid, qty=5, price=500000):
    return IssueInput(DAY, "Công ty A", lines=[IssueLineInput(pid, qty_main=qty, unit_price=price)])


def at(conn, pid):
    levels = stock_levels(conn, by_location=True)
    return levels.get((pid, MAIN), 0), levels.get((pid, ONLINE), 0)


def test_an_online_order_is_apart_from_the_shop_in_money_and_numbers(conn, ws, paint):
    issues.save(conn, ws, shop_order(paint))
    doc_id, path = issues.save(conn, ws, online_order(paint))
    assert at(conn, paint) == (45, 17)
    head = conn.execute("SELECT code, ref_code, location_id, location_set FROM documents WHERE id = ?",
                        (doc_id,)).fetchone()
    assert tuple(head) == ("S1", "241222ABC", ONLINE, 1)
    assert issues.new_code(conn) == "A2" and issues.new_code(conn, online=True) == "S2"
    money = stats.money(conn, DAY, DAY)
    assert (money.orders, money.total) == (1, 2500000)
    assert [d["code"] for d in queries.documents(conn, online=False)] == ["A1"]
    assert [d["code"] for d in queries.documents(conn, online=True, text="241222abc")] == ["S1"]
    shopee = next(c for c in queries.customers(conn) if c["name"] == "Shopee")
    assert (shopee["order_count"], shopee["revenue"]) == (0, None)
    assert queries.customer_money(conn, shopee["id"])["orders"] == 0
    row = next(r for r in stats.summary(conn, DAY, DAY) if r.product_id == paint)
    assert (row.opening, row.qty_in, row.qty_out, row.closing) == (70, 0, 8, 62)
    detail = {m["code"]: (m["qty"], m["amount"]) for m in stats.detail_lines(conn, DAY, DAY)}
    assert detail["S1"] == (-3, None) and detail["A1"] == (-5, 2500000)
    assert issues.last_price(conn, "", paint) == 500000
    assert issues.last_price(conn, "", paint, online=True) == 200000
    assert issues.platforms(conn) == ["Shopee", "TikTok Shop", "Lazada"]
    assert receipts.customer_orders(conn, shopee["id"]) == []


def test_online_sales_still_count_for_what_to_order(conn, ws, paint):
    issues.save(conn, ws, online_order(paint, qty=19))
    with db.transaction(conn):
        stock_count(conn, DAY, {(paint, MAIN): 0})  # only the sales online say it runs out
    assert [t.product_id for t in advice.to_order(conn, today=DAY)] == [paint]


def test_the_two_kinds_of_order_never_take_from_each_others_place(conn, ws, paint):
    mixed = online_order(paint)
    mixed.lines[0].qty_main = 1
    assert ("online.wrong_place", {}) in issues.problems(conn, mixed)
    assert ("online.wrong_place", {}) in issues.problems(conn, IssueInput(
        DAY, "A", lines=[IssueLineInput(paint, qty_online=1)]))
    online_id, _ = issues.save(conn, ws, online_order(paint))
    shop_id, _ = issues.save(conn, ws, shop_order(paint))
    for doc_id, place in ((online_id, MAIN), (shop_id, ONLINE)):
        with pytest.raises(ValueError), db.transaction(conn):
            set_location(conn, doc_id, place)


def test_editing_deleting_and_reading_an_online_order_again(conn, ws, paint):
    doc_id, path = issues.save(conn, ws, online_order(paint))
    code, data = issues.load(conn, doc_id)
    assert (code, data.online, data.ref_code, data.lines[0].qty_online) == ("S1", True, "241222ABC", 3)
    data.lines[0].qty_online = 4
    doc_id, path = issues.edit(conn, ws, doc_id, data)
    assert at(conn, paint) == (50, 16)
    with db.transaction(conn):
        issues.delete(conn, ws, doc_id)
    assert at(conn, paint) == (50, 20)


def test_a_file_without_the_place_column_still_goes_to_the_online_warehouse(conn, ws, paint):
    head = IssueHead("SW7", DAY, "Shopee", ref_code="X1")
    code = conn.execute("SELECT code FROM products WHERE id = ?", (paint,)).fetchone()[0]
    write_issue_note(ws.deliveries / "sw7.xlsx", head, [IssueRow(code, "Sơn mẫu", "", "20KG", 2)])
    deliveries.scan(conn, ws)
    assert at(conn, paint) == (50, 18)
    row = conn.execute("SELECT location_id, location_set, ref_code FROM documents WHERE code = 'SW7'"
                        ).fetchone()
    assert tuple(row) == (ONLINE, 1, "X1")


def test_the_windows_screens(conn, ws, paint, monkeypatch):
    from PySide6.QtWidgets import QApplication

    from dibekho import i18n
    from dibekho.core.workspace import Config
    from dibekho.ui import issue_form as form_mod
    from dibekho.ui.common import AppContext
    from dibekho.ui.details import DocumentDialog
    from dibekho.ui.orders_page import OrdersPage

    app = QApplication.instance() or QApplication([])  # noqa: F841
    i18n.set_language("vi")
    ctx = AppContext(Config(str(ws.root), "vi", "test", "test"), ws)
    ctx.conn.close()
    ctx.conn = conn
    monkeypatch.setattr(form_mod, "ask", lambda *a, **k: True)
    monkeypatch.setattr(form_mod, "open_path", lambda *a: None)

    form = form_mod.IssueForm(ctx, online=True)
    assert form.table.isColumnHidden(form_mod.QTY_MAIN) and not form.table.isColumnHidden(form_mod.QTY_ONLINE)
    form.customer.setEditText("Shopee")
    form.ref_code.setText("R-1")
    form._set_existing(form.rows[0], paint)
    form.rows[0].qty_online.setValue(2)
    form.save()
    assert form.saved_doc and at(conn, paint) == (50, 18)

    page = OrdersPage(ctx, online=True)
    page.refresh()
    assert page.table.rowCount() == 1 and page.table.item(0, 3).text() == "R-1"
    shop = OrdersPage(ctx, fixed_kind="delivery")
    shop.refresh()
    assert shop.table.rowCount() == 0

    edit = form_mod.IssueForm(ctx, edit_doc=form.saved_doc)
    assert edit.online and edit.ref_code.text() == "R-1" and edit.rows[0].qty_online.value() == 2
    assert not hasattr(DocumentDialog(ctx, form.saved_doc), "location")


def test_cancel_reset_and_package_keep_online_orders_right(tmp_path, ws, conn, paint):
    from dibekho.core import reset
    from dibekho.core.stock import close_document

    doc_id, _ = issues.save(conn, ws, online_order(paint))
    with db.transaction(conn):
        close_document(conn, doc_id)  # Huỷ phiếu
    assert at(conn, paint) == (50, 20)

    issues.save(conn, ws, online_order(paint, ref="R-2"))
    reset.reset_stock(conn, ws)  # Đặt lại tồn kho: the notes are read again from their files
    deliveries.scan(conn, ws)
    head = "SELECT code, ref_code, location_id, location_set FROM documents WHERE status = 'active' AND code = 'S2'"
    assert tuple(conn.execute(head).fetchone()) == ("S2", "R-2", ONLINE, 1)


def test_a_data_package_keeps_the_online_warehouse(tmp_path):
    from dibekho.core import transfer
    from tests.test_chaos import two_machines

    ws_a, ws_b, conn_a, cfg = two_machines(tmp_path)
    with db.transaction(conn_a):
        pid = catalog.create_product(conn_a, "Sơn mẫu", "", "20KG", "thùng", "Sơn")
        stock_count(conn_a, DAY, {(pid, ONLINE): 20})
    issues.save(conn_a, ws_a, online_order(pid))
    package = transfer.export_package(conn_a, ws_a, cfg)
    db.connect(ws_b.db_path).close()
    manifest = transfer.import_package(ws_b, package)
    conn_b = db.connect(ws_b.db_path)
    transfer.after_import(conn_b, manifest)
    assert stock_levels(conn_b, by_location=True) == stock_levels(conn_a, by_location=True)
    assert conn_b.execute("SELECT ref_code FROM documents WHERE code = 'S1'").fetchone()[0] == "241222ABC"


# ---- goods sent back from an online order (23/12/2026)

def online_return(pid, qty=2, price=200000, ref="241222ABC", **more):
    return ReceiptInput(DAY, ONLINE_RETURN, customer_name="Shopee", ref_code=ref,
                        lines=[ReceiptLineInput(qty, pid, unit_price=price)], **more)


def test_an_online_return_is_apart_from_the_shop_and_from_goods_in(conn, ws, paint):
    issues.save(conn, ws, shop_order(paint))
    issues.save(conn, ws, online_order(paint))
    doc_id = receipts.save(conn, online_return(paint), ws=ws)
    assert at(conn, paint) == (45, 19)  # into Kho sàn, whatever the input says
    head = conn.execute("SELECT code, ref_code, receipt_source, location_id FROM documents WHERE id = ?", (doc_id,)).fetchone()
    assert tuple(head) == ("TL001", "241222ABC", ONLINE_RETURN, ONLINE)
    assert receipts.next_code(conn, ws) == "HV001"  # the numbers of Hàng về are not used up
    money = stats.money(conn, DAY, DAY)
    assert (money.orders, money.returned, money.total) == (1, 0, 2500000)
    shopee = next(c for c in queries.customers(conn) if c["name"] == "Shopee")
    assert (shopee["order_count"], shopee["revenue"]) == (0, None)
    assert queries.documents(conn, "receipt", online=False) == []
    assert [d["code"] for d in queries.documents(conn, "receipt", online=True, text="241222abc")] == ["TL001"]
    assert [d["code"] for d in queries.documents(conn, online=True)] == ["S1"]
    row = next(r for r in stats.summary(conn, DAY, DAY) if r.product_id == paint)
    assert (row.opening, row.qty_in, row.qty_out, row.closing) == (70, 2, 8, 64)
    detail = {m["code"]: (m["qty"], m["unit_price"], m["amount"]) for m in stats.detail_lines(conn, DAY, DAY)}
    assert detail["TL001"] == (2, None, None)
    path = receipts.export_file(conn, ws, doc_id)
    cells = [c.value for r in openpyxl.load_workbook(path).active.iter_rows() for c in r]
    assert "Shopee" in cells and "241222ABC" in cells


def test_what_the_window_offers_for_an_online_return(conn, ws, paint):
    issues.save(conn, ws, shop_order(paint))
    issues.save(conn, ws, online_order(paint))
    shopee = conn.execute("SELECT id FROM customers WHERE name = 'Shopee'").fetchone()[0]
    assert receipts.customer_orders(conn, shopee, online=True) == ["241222ABC"]
    for ref in ("241222ABC", "S1", ""):
        assert receipts.return_price(conn, shopee, paint, ref, online=True) == 200000
        assert receipts.suggestions(conn, ONLINE_RETURN, customer_id=shopee, ref_code=ref) == [paint]
    assert receipts.return_price(conn, shopee, paint) is None  # an ordinary return never looks at online orders
    empty = online_return(paint)
    empty.customer_name = ""
    assert receipts.problems(empty) == [("online.need_platform", {})]


def test_editing_and_cancelling_an_online_return(conn, ws, paint):
    from dibekho.core.stock import close_document

    old = receipts.save(conn, online_return(paint), ws=ws)
    data = receipts.load(conn, old)
    assert (data.source, data.customer_name, data.lines[0].unit_price) == (ONLINE_RETURN, "Shopee", 200000)
    data.lines[0].qty = 5
    new = receipts.save(conn, data, replaces=old, ws=ws)
    assert at(conn, paint) == (50, 25)
    assert conn.execute("SELECT code FROM documents WHERE id = ?", (new,)).fetchone()[0] == "TL001"
    assert receipts.next_code(conn, ws, "TL") == "TL002"
    with db.transaction(conn):
        close_document(conn, new)
    assert at(conn, paint) == (50, 20)


def test_online_returns_lower_what_to_order(conn, ws, paint):
    issues.save(conn, ws, online_order(paint, qty=19))
    receipts.save(conn, online_return(paint, qty=19), ws=ws)
    with db.transaction(conn):
        stock_count(conn, DAY, {(paint, MAIN): 0, (paint, ONLINE): 0})
    assert advice.to_order(conn, today=DAY) == []


def test_the_windows_screens_of_an_online_return(conn, ws, paint, monkeypatch):
    from PySide6.QtWidgets import QApplication

    from dibekho import i18n
    from dibekho.core.workspace import Config
    from dibekho.ui import receipt_form as form_mod
    from dibekho.ui.common import AppContext
    from dibekho.ui.details import DocumentDialog
    from dibekho.ui.orders_page import OrdersPage
    from dibekho.ui.receipt_page import ReceiptPage

    app = QApplication.instance() or QApplication([])  # noqa: F841
    i18n.set_language("vi")
    ctx = AppContext(Config(str(ws.root), "vi", "test", "test"), ws)
    ctx.conn.close()
    ctx.conn = conn
    monkeypatch.setattr(form_mod, "ask", lambda *a, **k: True)
    monkeypatch.setattr(form_mod, "info", lambda *a, **k: None)
    monkeypatch.setattr(form_mod, "open_path", lambda *a: None)
    issues.save(conn, ws, online_order(paint))

    form = form_mod.ReceiptForm(ctx, online=True)
    assert form.location.isHidden() and form.src_supplier.isHidden() and not form.customer.isHidden()
    form.customer.setEditText("shopee")  # typed, not picked
    assert form.rows[0].product_id == paint and form.rows[0].price.value() == 200000
    form.order.setCurrentText("241222ABC")
    form.rows[0].qty.setValue(1)
    form.reject()  # closed half typed: kept for the next return, never offered in Hàng về
    assert ctx.receipt_draft is None and ctx.online_return_draft is not None
    form = form_mod.ReceiptForm(ctx, draft=ctx.online_return_draft[0], online=True)
    assert form.rows[0].qty.value() == 1 and form.order.currentText() == "241222ABC"
    assert "Kho sàn TMĐT" in form._confirm_text(form.data())
    form.save()
    assert form.saved_doc and ctx.online_return_draft is None and at(conn, paint) == (50, 18)

    page = OrdersPage(ctx, online=True)
    page.refresh()
    assert [page.table.item(r, 1).text() for r in range(page.table.rowCount())] == ["S1"]
    page.view.setCurrentIndex(1)
    assert [page.table.item(r, 1).text() for r in range(page.table.rowCount())] == ["TL001"]
    assert "1 phiếu trả lại" in page.count.text() and "200.000" in page.count.text()
    goods_in = ReceiptPage(ctx, lambda: None)
    goods_in.refresh()
    assert goods_in.table.rowCount() == 0

    assert form_mod.ReceiptForm(ctx, doc_id=form.saved_doc).online
    DocumentDialog(ctx, form.saved_doc)

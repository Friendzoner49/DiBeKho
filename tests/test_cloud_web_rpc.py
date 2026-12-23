"""The owner's writes from the web (cloud/supabase/009_web_rpc.sql) against the app's own core, side by side.

Each test: machine S holds the shop's data in cloud mode; TWIN is a copy of it that stays local. The same operation
runs through the core function on TWIN and through the web function on the cloud; S then pulls with the normal
two-way sync. S and TWIN must end with the same documents, lines, movements, products, customers and stock.
Runs on PGlite (tests/pg); skipped when it is not installed."""

import json
import sqlite3
from datetime import date

import pytest

from dibekho import db
from dibekho.core import catalog, deliveries, receipts, stock
from dibekho.core.cloud import replica, twoway
from tests.pgdb import WEB_FILES, FakeCloud, PgError, Session, needs_pg

pytestmark = needs_pg
OWNER = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
STAFF = "cccccccc-cccc-4ccc-8ccc-cccccccccccc"
FILES = WEB_FILES
TABLES = ("meta", "document_skipped_lines", "stock_movements", "document_lines", "documents", "ignored_lines",
          "product_aliases", "products", "customers", "suppliers")


@pytest.fixture(scope="module")
def pg():
    s = Session(FILES)
    s.add_account(OWNER)
    s.add_account(STAFF, "editor")
    yield s
    s.close()


@pytest.fixture
def cloud(pg):
    for t in TABLES:
        pg.query(f"delete from public.{t}")
    return FakeCloud(pg)


def _seed(conn):
    with db.transaction(conn):
        a = catalog.create_product(conn, "Keo A", spec="15kg/Thùng", category="Keo")
        b = catalog.create_product(conn, "Màng B", spec="3mm", unit="cuộn", category="Màng")
        catalog.create_product(conn, "Màng B", spec="3mm", unit="cuộn")  # a duplicate, merged in a test
        catalog.upsert_customer(conn, "Công ty A", phone="0900 000 001")
        catalog.upsert_customer(conn, "Cty A (cũ)", phone="0900 000 002")
        catalog.upsert_customer(conn, "Khách Mẫu", phone="0900 000 003")
        stock.insert_document(conn, "delivery", date(2026, 11, 3), [stock.Line(a, 4), stock.Line(b, 2)], code="76",
                              code_norm="76", customer_id=1, source_hash="h76", location_set=False)
    receipts.save(conn, receipts.ReceiptInput(date(2026, 11, 1), receipts.SUPPLIER, supplier_name="Cửa khẩu Đông",
                                              lines=[receipts.ReceiptLineInput(50, a), receipts.ReceiptLineInput(20, b)]))
    with db.transaction(conn):
        stock.transfer(conn, date(2026, 11, 2), stock.MAIN, stock.OFFICE, [stock.Line(a, 5)])


@pytest.fixture
def shop(tmp_path, cloud):
    """(S in cloud mode, TWIN local copy, call(fn, **args) -> the web function's answer)."""
    s = db.connect(tmp_path / "s.sqlite")
    replica.set_enabled(s, True)
    _seed(s)
    replica.queue_all(s)
    assert twoway.sync_round(s, cloud, OWNER, "S").pushed > 0
    twin = sqlite3.connect(str(tmp_path / "twin.sqlite"))
    s.backup(twin)
    twin.close()
    twin = db.connect(tmp_path / "twin.sqlite")
    replica.set_enabled(twin, False)

    def call(fn, account=OWNER, **args):
        params, parts = [], []
        for i, (key, (value, cast)) in enumerate(args.items(), start=1):
            params.append(json.dumps(value) if cast == "jsonb" else value)
            parts.append(f"{key} => ${i}::{cast}")
        return cloud.session.query(f"select public.{fn}({', '.join(parts)}) as r", params, sub=account)[0]["r"]

    yield s, twin, call, cloud


def _uid(s, table, local_id):
    return replica.uid_for(s, table, local_id, create=False)


def _pid(conn, code):
    return conn.execute("SELECT id FROM products WHERE code = ?", (code,)).fetchone()[0]


def _doc(conn, kind, code):
    return conn.execute("SELECT id FROM documents WHERE kind = ? AND code = ? AND status = 'active'",
                        (kind, code)).fetchone()[0]


def _pull(s, cloud):
    r = twoway.sync_round(s, cloud, OWNER, "S")
    assert all(not m.conflicts for m in r.merged)
    return r


def _picture(conn) -> dict:
    """Everything that matters, by codes and names (ids differ between the two machines)."""
    q = lambda sql: sorted(tuple(r) for r in conn.execute(sql))  # noqa: E731
    doc = ("d.kind, d.code, d.code_norm, d.status, d.doc_date, d.note, d.location_id, d.to_location_id, d.location_set,"
           " d.receipt_source, d.ref_code, COALESCE(c.name, ''), COALESCE(s.name, ''), d.closed_at IS NULL")
    return {
        "documents": q(f"SELECT {doc} FROM documents d LEFT JOIN customers c ON c.id = d.customer_id "
                       "LEFT JOIN suppliers s ON s.id = d.supplier_id"),
        "lines": q("SELECT d.kind, d.code, d.status, l.line_no, p.code, l.qty, l.note, l.location_id FROM document_lines l "
                   "JOIN documents d ON d.id = l.document_id JOIN products p ON p.id = l.product_id"),
        "movements": q("SELECT d.kind, d.code, d.status, p.code, m.qty, m.kind, m.occurred_on, m.location_id "
                       "FROM stock_movements m JOIN documents d ON d.id = m.document_id "
                       "JOIN products p ON p.id = m.product_id"),
        "products": q("SELECT code, name_vi, name_zh, spec, unit, category, variant, stock_note, active, min_stock "
                      "FROM products"),
        "customers": q("SELECT name, phone FROM customers"),
        "suppliers": q("SELECT name FROM suppliers"),
        "meta": q("SELECT key, value FROM meta WHERE key IN ('freed_codes', 'product_code_max')"),
        "stock": sorted(stock.stock_levels(conn, by_location=True).items()),
    }


def _same(s, twin, cloud):
    _pull(s, cloud)
    a, b = _picture(s), _picture(twin)
    # product ids differ: compare stock by code
    for pic, conn in ((a, s), (b, twin)):
        codes = {r[0]: r[1] for r in conn.execute("SELECT id, code FROM products")}
        pic["stock"] = sorted(((codes[p], loc), q) for (p, loc), q in pic["stock"] if q)
    for key in a:
        assert a[key] == b[key], key


def _lines(s, *rows):
    return [{"product_id": _uid(s, "products", _pid(s, code)), "qty": qty, "note": note} for code, qty, note in rows]


# ---------------------------------------------------------------- documents

def test_goods_in_from_a_supplier_typed_differently_reuses_the_supplier(shop):
    s, twin, call, cloud = shop
    receipts.save(twin, receipts.ReceiptInput(date(2026, 11, 5), receipts.SUPPLIER, supplier_name="  CỬA KHẨU  đông ",
                                              note="lô  2", location_id=stock.OFFICE,
                                              lines=[receipts.ReceiptLineInput(12, _pid(twin, "SP001"), note="góc  kho"),
                                                     receipts.ReceiptLineInput(3.5, _pid(twin, "SP002"))]))
    out = call("web_receipt", p=({"doc_date": "2026-11-05", "source": "supplier", "supplier_name": "  CỬA KHẨU  đông ",
                                  "note": "lô  2", "location_id": 2,
                                  "lines": _lines(s, ("SP001", 12, "góc  kho"), ("SP002", 3.5, ""))}, "jsonb"))
    assert out["code"] == "HV002"
    _same(s, twin, cloud)


def test_goods_returned_by_a_customer(shop):
    s, twin, call, cloud = shop
    cust = twin.execute("SELECT id FROM customers WHERE name = 'Khách Mẫu'").fetchone()[0]
    receipts.save(twin, receipts.ReceiptInput(date(2026, 11, 6), receipts.RETURN, customer_id=cust, ref_code="76",
                                              lines=[receipts.ReceiptLineInput(3, _pid(twin, "SP001"), unit_price=12500.5),
                                                     receipts.ReceiptLineInput(1, _pid(twin, "SP002"))]))
    lines = _lines(s, ("SP001", 3, ""), ("SP002", 1, ""))
    lines[0]["unit_price"] = 12500.5  # what the customer gets back per unit; the second line has none
    lines[1]["unit_price"] = None
    call("web_receipt", p=({"doc_date": "2026-11-06", "source": "return", "ref_code": "76",
                            "customer_id": _uid(s, "customers", s.execute(
                                "SELECT id FROM customers WHERE name = 'Khách Mẫu'").fetchone()[0]),
                            "lines": lines}, "jsonb"))
    _same(s, twin, cloud)
    got = s.execute("SELECT l.unit_price, l.amount, d.prices_read FROM document_lines l JOIN documents d "
                    "ON d.id = l.document_id WHERE d.receipt_source = 'return' ORDER BY l.line_no").fetchall()
    assert [tuple(r) for r in got] == [(12500.5, 37501.5, 1), (None, None, 1)]
    # a price on a supplier's receipt is ignored, like receipts.save
    lines = _lines(s, ("SP001", 2, ""))
    lines[0]["unit_price"] = 999
    call("web_receipt", p=({"doc_date": "2026-11-07", "source": "supplier", "supplier_name": "Cửa khẩu Đông",
                            "lines": lines}, "jsonb"))
    twoway.sync_round(s, cloud, OWNER, "S")
    assert s.execute("SELECT COUNT(*) FROM document_lines l JOIN documents d ON d.id = l.document_id WHERE "
                     "d.receipt_source = 'supplier' AND l.unit_price IS NOT NULL").fetchone()[0] == 0


def test_editing_a_receipt_keeps_its_code(shop):
    s, twin, call, cloud = shop
    receipts.save(twin, receipts.ReceiptInput(date(2026, 11, 1), receipts.SUPPLIER, supplier_name="Cửa khẩu Đông",
                                              lines=[receipts.ReceiptLineInput(45, _pid(twin, "SP001"))]),
                  replaces=_doc(twin, "receipt", "HV001"))
    out = call("web_receipt", p=({"doc_date": "2026-11-01", "source": "supplier", "supplier_name": "Cửa khẩu Đông",
                                  "lines": _lines(s, ("SP001", 45, ""))}, "jsonb"),
               p_replaces=(_uid(s, "documents", _doc(s, "receipt", "HV001")), "uuid"))
    assert out["code"] == "HV001"
    _same(s, twin, cloud)


def test_a_receipt_made_on_the_web_gets_its_excel_file_on_the_machine(shop, tmp_path):
    s, twin, call, cloud = shop
    from dibekho.core.workspace import Workspace

    ws = Workspace(tmp_path / "ws")
    call("web_receipt", p=({"doc_date": "2026-11-07", "source": "supplier", "supplier_name": "Công ty mẹ",
                            "lines": _lines(s, ("SP002", 8, ""))}, "jsonb"))
    r = _pull(s, cloud)
    for m in r.merged:
        twoway.export_renamed(s, ws, m)
    assert (ws.output / receipts.FOLDER / "HangVe_HV002_2026-11-07.xlsx").exists()
    assert twoway.queued_count(s) == 0  # writing the file changed nothing to send back


def test_a_receipt_with_new_products_creates_them_like_the_app(shop):
    s, twin, call, cloud = shop
    NP = receipts.NewProduct
    receipts.save(twin, receipts.ReceiptInput(date(2026, 11, 8), receipts.SUPPLIER, supplier_name="Công ty mẹ",
                                              lines=[receipts.ReceiptLineInput(10, new=NP("Sơn  lót", "底漆", "18L/Thùng",
                                                                                          category="Sơn")),
                                                     receipts.ReceiptLineInput(4, _pid(twin, "SP001")),
                                                     receipts.ReceiptLineInput(2, new=NP("Keo A", spec="15kg/Thùng",
                                                                                         variant="Đỏ", unit="xô"))]))
    out = call("web_receipt", p=({"doc_date": "2026-11-08", "source": "supplier", "supplier_name": "Công ty mẹ",
                                  "lines": [{"new": {"name_vi": "Sơn  lót", "name_zh": "底漆", "spec": "18L/Thùng",
                                                     "category": "Sơn"}, "qty": 10, "note": ""},
                                            *_lines(s, ("SP001", 4, "")),
                                            {"new": {"name_vi": "Keo A", "spec": "15kg/Thùng", "variant": "Đỏ",
                                                     "unit": "xô"}, "qty": 2, "note": ""}]}, "jsonb"))
    assert out["code"] == "HV002"
    _same(s, twin, cloud)
    assert {r[0] for r in s.execute("SELECT code FROM products")} >= {"SP004", "SP005"}


def test_a_receipt_that_fails_leaves_no_new_product(shop, pg):
    s, twin, call, cloud = shop
    before = pg.query("select count(*) as n from public.products")[0]["n"]
    for lines in ([{"new": {"name_vi": "Hàng X"}, "qty": 1}, {"new": {"name_vi": "hàng  x"}, "qty": 2}],
                  [{"new": {"name_vi": "Hàng X"}, "qty": 1}, {"product_id": None, "qty": 1}],
                  [{"new": {"name_vi": "Hàng X"}, "qty": 0}],
                  [{"new": {"name_vi": "  "}, "qty": 1}]):
        with pytest.raises(PgError):
            call("web_receipt", p=({"doc_date": "2026-11-08", "source": "supplier", "supplier_name": "Công ty mẹ",
                                    "lines": lines}, "jsonb"))
    assert pg.query("select count(*) as n from public.products")[0]["n"] == before
    # the code a failed receipt would have used is still the next one
    assert call("web_product_add", p=({"name_vi": "Hàng X"}, "jsonb"))["code"] == "SP004"


def test_the_web_can_tell_the_new_receipt_function_is_there(shop):
    s, twin, call, cloud = shop
    assert cloud.session.query("select public.web_api_version() as v", sub=OWNER)[0]["v"] >= 10


def test_transfer_and_editing_it(shop):
    s, twin, call, cloud = shop
    with db.transaction(twin):
        stock.transfer(twin, date(2026, 11, 8), stock.OFFICE, stock.MAIN, [stock.Line(_pid(twin, "SP001"), 2, note="trả")],
                       note="về kho")
    with db.transaction(twin):
        stock.transfer(twin, date(2026, 11, 2), stock.MAIN, stock.OFFICE, [stock.Line(_pid(twin, "SP001"), 6)],
                       replaces=_doc(twin, "transfer", "CH001"))
    out = call("web_transfer", p=({"date": "2026-11-08", "from": 2, "to": 1, "note": "về kho",
                                   "lines": _lines(s, ("SP001", 2, "trả"))}, "jsonb"))
    assert out["code"] == "CH002"
    call("web_transfer", p=({"date": "2026-11-02", "from": 1, "to": 2, "lines": _lines(s, ("SP001", 6, ""))}, "jsonb"),
         p_replaces=(_uid(s, "documents", _doc(s, "transfer", "CH001")), "uuid"))
    _same(s, twin, cloud)


def test_trial_use(shop):
    s, twin, call, cloud = shop
    with db.transaction(twin):
        stock.record_trial_use(twin, date(2026, 11, 9), stock.OFFICE, [stock.Line(_pid(twin, "SP001"), 1)], note="mẫu")
    assert call("web_trial", p=({"date": "2026-11-09", "location": 2, "note": "mẫu",
                                 "lines": _lines(s, ("SP001", 1, ""))}, "jsonb"))["code"] == "DT001"
    _same(s, twin, cloud)


def test_cancelling_and_choosing_where_a_note_was_taken_from(shop):
    s, twin, call, cloud = shop
    with db.transaction(twin):
        stock.set_location(twin, _doc(twin, "delivery", "76"), stock.OFFICE)
        stock.close_document(twin, _doc(twin, "transfer", "CH001"), "cancelled")
    call("web_set_location", p_doc=(_uid(s, "documents", _doc(s, "delivery", "76")), "uuid"), p_location=(2, "integer"))
    call("web_cancel", p_doc=(_uid(s, "documents", _doc(s, "transfer", "CH001")), "uuid"))
    _same(s, twin, cloud)
    with pytest.raises(PgError, match="đã huỷ"):
        call("web_cancel", p_doc=(_uid(s, "documents", s.execute(
            "SELECT id FROM documents WHERE code = 'CH001'").fetchone()[0]), "uuid"))


def test_stock_count_of_one_place_and_of_the_total(shop):
    s, twin, call, cloud = shop
    a, b = _pid(twin, "SP001"), _pid(twin, "SP002")
    with db.transaction(twin):
        stock.stock_count(twin, date(2026, 11, 10), {(a, stock.MAIN): 40, (b, stock.OFFICE): 0}, note="cuối tháng")
    with db.transaction(twin):
        stock.stock_count(twin, date(2026, 11, 10), {b: 17})
    us = lambda code: _uid(s, "products", _pid(s, code))  # noqa: E731
    call("web_stock_count", p=({"count_date": "2026-11-10", "note": "cuối tháng", "lines": [
        {"product_id": us("SP001"), "location_id": 1, "qty": 40},
        {"product_id": us("SP002"), "location_id": 2, "qty": 0}]}, "jsonb"))
    call("web_stock_count", p=({"count_date": "2026-11-10", "lines": [
        {"product_id": us("SP002"), "location_id": None, "qty": 17}]}, "jsonb"))
    _same(s, twin, cloud)


# ---------------------------------------------------------------- products and customers

def test_add_edit_and_merge_products_and_reuse_the_freed_code(shop):
    s, twin, call, cloud = shop
    with db.transaction(twin):
        catalog.create_product(twin, "Sơn chống thấm", spec="20kg/Thùng", category="Sơn", variant="xám")
        catalog.update_product(twin, _pid(twin, "SP002"), stock_note="hạn 2027", active=0)
        catalog.merge_products(twin, _pid(twin, "SP003"), _pid(twin, "SP002"))
        catalog.create_product(twin, "Bột trét")  # takes the code freed by the merge
    out = call("web_product_add", p=({"name_vi": "Sơn chống thấm", "spec": "20kg/Thùng", "category": "Sơn",
                                      "variant": "xám"}, "jsonb"))
    assert out["code"] == "SP004"
    call("web_product_edit", p_id=(_uid(s, "products", _pid(s, "SP002")), "uuid"),
         p=({"stock_note": "hạn 2027", "active": False}, "jsonb"))
    assert call("web_product_merge", p_a=(_uid(s, "products", _pid(s, "SP003")), "uuid"),
                p_b=(_uid(s, "products", _pid(s, "SP002")), "uuid"))["dropped"] == "SP003"
    assert call("web_product_add", p=({"name_vi": "Bột trét"}, "jsonb"))["code"] == "SP003"
    _same(s, twin, cloud)


def test_adding_the_same_product_twice_asks_first(shop):
    s, twin, call, cloud = shop
    with pytest.raises(PgError, match="SP001"):
        call("web_product_add", p=({"name_vi": "KEO a", "spec": "15KG/thùng"}, "jsonb"))
    assert call("web_product_add", p=({"name_vi": "KEO a", "spec": "15KG/thùng", "allow_duplicate": True},
                                      "jsonb"))["code"] == "SP004"


def test_merge_customers(shop):
    s, twin, call, cloud = shop
    ids = lambda conn: [r[0] for r in conn.execute(  # noqa: E731
        "SELECT id FROM customers WHERE name IN ('Công ty A', 'Cty A (cũ)') ORDER BY id")]
    with db.transaction(twin):
        catalog.merge_customers(twin, ids(twin), "Công ty A")
    call("web_customer_merge", p_ids=([_uid(s, "customers", i) for i in ids(s)], "uuid[]"), p_name=("Công ty A", "text"))
    _same(s, twin, cloud)


def test_unit_guess_matches_the_app():
    s = Session(["cloud/supabase/001_init.sql", "cloud/supabase/007_core.sql", "cloud/supabase/008_sync_rpc.sql",
                 "cloud/supabase/009_web_rpc.sql"])
    try:
        for spec in ("10KG/Thùng", "1m*20m/ cuộn", "Gói", "20 kg / Xô", "", "3mm"):
            got = s.query("select public.dbk_guess_unit($1) as u", [spec])[0]["u"]
            assert got == catalog.guess_unit(spec), spec
        for text in ("Đông Hà  Nội", "CỬA KHẨU", "Màng PPE ơ ư"):
            got = s.query("select public.dbk_unaccent($1) as u", [text])[0]["u"]
            from dibekho.core.text import clean, unaccent

            assert got == unaccent(text), text
            assert s.query("select public.dbk_clean($1) as u", [text])[0]["u"] == clean(text)
    finally:
        s.close()


# ---------------------------------------------------------------- who may write

def test_only_the_owner_writes_and_only_once_the_data_is_shared(shop, pg):
    s, twin, call, cloud = shop
    with pytest.raises(PgError, match="chủ"):
        call("web_trial", account=STAFF, p=({"date": "2026-11-09", "location": 1,
                                             "lines": _lines(s, ("SP001", 1, ""))}, "jsonb"))
    with pytest.raises(PgError):
        pg.query("select public.web_cancel(gen_random_uuid())")  # no account at all (not even a role)
    with pytest.raises(PgError):  # helpers are not callable from outside
        pg.query("select public.dbk_set_meta('x', 'y')", sub=OWNER)
    for t in TABLES:
        pg.query(f"delete from public.{t}")
    with pytest.raises(PgError, match="chưa được bật"):
        call("web_product_add", p=({"name_vi": "X"}, "jsonb"))


def test_times_follow_the_shops_clock(shop, pg):
    s, twin, call, cloud = shop
    assert db.get_meta(s, twoway.CLOCK_KEY) == str(twoway.clock_offset())
    call("web_trial", p=({"date": "2026-11-09", "location": 1, "lines": _lines(s, ("SP001", 1, ""))}, "jsonb"))
    _pull(s, cloud)
    made = s.execute("SELECT created_at FROM documents WHERE kind = 'trial'").fetchone()[0]
    here = s.execute("SELECT datetime('now', 'localtime')").fetchone()[0]
    from datetime import datetime

    gap = abs((datetime.fromisoformat(here) - datetime.fromisoformat(made)).total_seconds())
    assert gap < 120, (made, here)


def test_a_receipt_edited_on_the_web_gets_a_new_file_and_the_old_one_stays(shop, tmp_path):
    s, twin, call, cloud = shop
    from dibekho.core.workspace import Workspace

    ws = Workspace(tmp_path / "ws")
    old = receipts.export_file(s, ws, _doc(s, "receipt", "HV001"))  # the file the app made when it was saved
    _pull(s, cloud)  # the file name travels like any change
    before = old.read_bytes()
    call("web_receipt", p=({"doc_date": "2026-11-01", "source": "supplier", "supplier_name": "Cửa khẩu Đông",
                            "lines": _lines(s, ("SP001", 45, ""))}, "jsonb"),
         p_replaces=(_uid(s, "documents", _doc(s, "receipt", "HV001")), "uuid"))
    for m in _pull(s, cloud).merged:
        twoway.export_renamed(s, ws, m)
    new = ws.output / receipts.FOLDER / "HangVe_HV001_2026-11-01_2.xlsx"
    assert new.exists() and old.read_bytes() == before
    assert s.execute("SELECT source_file FROM documents WHERE code = 'HV001' AND status = 'active'").fetchone()[0] == new.name


def test_the_owner_s_stock_issue_note_on_the_web_takes_the_stock_at_once(shop):
    """cloud 015 (user, 14/11/2026): W + the next order number, the customer found by phone, one line per product with
    its price, the stock taken from each place; the staff cannot."""
    s, _, call, cloud = shop
    a, b = _pid(s, "SP001"), _pid(s, "SP002")
    before = stock.stock_levels(s, by_location=True)
    p = {"doc_date": "2026-11-14", "customer": "Cty khác tên", "phone": "+84 900 000 001", "contact": "Anh B",
         "address": "", "tax_code": "0101234567", "email": "a@example.com", "lines": [
             {"product_id": _uid(s, "products", a), "qty_main": 3, "qty_office": 2, "unit_price": 100000, "note": "sáng"},
             {"product_id": _uid(s, "products", b), "qty_main": 0, "qty_office": 1, "unit_price": None, "note": ""}]}
    with pytest.raises(PgError, match="chủ"):
        call("web_issue", account=STAFF, p=(p, "jsonb"))
    made = call("web_issue", p=(p, "jsonb"))
    assert made["code"] == "W77"  # the seed's last order is 76
    assert call("web_issue", p=({**p, "lines": p["lines"][1:]}, "jsonb"))["code"] == "W78"
    _pull(s, cloud)
    doc = s.execute("SELECT d.*, c.name AS customer FROM documents d JOIN customers c ON c.id = d.customer_id "
                    "WHERE d.code = 'W77'").fetchone()
    assert (doc["kind"], doc["status"], doc["location_set"], doc["customer"], doc["note_total"]) == (
        "delivery", "active", 1, "Công ty A", 500000)
    lines = s.execute("SELECT line_no, qty, unit_price, amount, location_id, note FROM document_lines "
                      "WHERE document_id = ? ORDER BY line_no", (doc["id"],)).fetchall()
    # cloud 020: an existing customer gets the MST and e-mail where empty
    assert tuple(s.execute("SELECT tax_code, email FROM customers WHERE id = ?", (doc["customer_id"],)).fetchone()) == (
        "0101234567", "a@example.com")
    assert [tuple(r) for r in lines] == [(10, 5, 100000, 500000, None, "sáng"), (11, 1, None, None, 2, "")]
    after = stock.stock_levels(s, by_location=True)
    assert before[(a, stock.MAIN)] - after[(a, stock.MAIN)] == 3
    assert before.get((a, stock.OFFICE), 0) - after[(a, stock.OFFICE)] == 2
    assert before.get((b, stock.OFFICE), 0) - after[(b, stock.OFFICE)] == 2  # W77 and W78 took one each
    from dibekho.core import issues
    assert issues.new_code(s) == "A79"  # the app goes on after the web's numbers


def test_the_owner_s_web_issue_note_may_carry_a_new_product(shop):
    """cloud 019 (customer, 15/11/2026): a product not in the catalog is made with the note, once for two lines of it
    (another price); its stock goes below zero; the answer gives each line's product so the file carries its code."""
    s, _, call, cloud = shop
    a = _pid(s, "SP001")
    new = {"name_vi": "Băng keo mới", "spec": "5cm", "unit": "cuộn"}
    p = {"doc_date": "2026-11-15", "customer": "Khách Mẫu", "phone": "", "contact": "", "address": "", "lines": [
        {"new": new, "qty_main": 3, "qty_office": 0, "unit_price": 10000, "note": ""},
        {"product_id": _uid(s, "products", a), "qty_main": 0, "qty_office": 0, "unit_price": None, "note": ""},
        {"new": {**new, "name_vi": "Băng  keo MỚI"}, "qty_main": 0, "qty_office": 2, "unit_price": 9000, "note": ""}]}
    made = call("web_issue", p=(p, "jsonb"))
    ids = made["product_ids"]
    assert ids[1] is None and ids[0] == ids[2]
    with pytest.raises(PgError, match="phải có tên"):
        call("web_issue", p=({**p, "lines": [{"new": {"name_vi": " "}, "qty_main": 1}]}, "jsonb"))
    _pull(s, cloud)
    made_p = s.execute("SELECT * FROM products WHERE name_vi = 'Băng keo mới'").fetchall()
    assert len(made_p) == 1 and made_p[0]["unit"] == "cuộn"
    levels = stock.stock_levels(s, by_location=True)
    assert (levels[(made_p[0]["id"], stock.MAIN)], levels[(made_p[0]["id"], stock.OFFICE)]) == (-3, -2)
    assert s.execute("SELECT COUNT(*) FROM products WHERE name_vi LIKE 'Băng%'").fetchone()[0] == 1  # the failed note made none


def test_the_owner_corrects_a_web_issue_note_keeping_its_code_and_recounting_the_stock(shop):
    """cloud 021 (customer, 19/11/2026): the note is deleted like the app's issues.delete and recorded again with the
    same code in one go; the staff cannot, and a shop note (a plain number) cannot be corrected."""
    s, _, call, cloud = shop
    a = _pid(s, "SP001")
    p = {"doc_date": "2026-11-14", "customer": "Công ty A", "phone": "", "contact": "", "address": "", "tax_code": "",
         "email": "", "lines": [{"product_id": _uid(s, "products", a), "qty_main": 3, "qty_office": 2,
                                 "unit_price": 100000, "note": ""}]}
    first = call("web_issue", p=(p, "jsonb"))
    call("web_issue", p=({**p, "lines": [{**p["lines"][0], "qty_main": 1, "qty_office": 0}]}, "jsonb"))  # W78
    _pull(s, cloud)
    before = stock.stock_levels(s, by_location=True)
    edit = {**p, "replaces": first["id"], "lines": [{**p["lines"][0], "qty_main": 4, "qty_office": 0, "unit_price": 90000}]}
    with pytest.raises(PgError, match="chủ"):
        call("web_issue_edit", account=STAFF, p=(edit, "jsonb"))
    made = call("web_issue_edit", p=(edit, "jsonb"))
    assert made["code"] == first["code"] == "W77"
    with pytest.raises(PgError, match="còn hiệu lực"):
        call("web_issue_edit", p=({**edit, "replaces": first["id"]}, "jsonb"))  # that note is gone now
    _pull(s, cloud)
    rows = s.execute("SELECT code, status, note_total FROM documents WHERE code IN ('W77', 'W78') ORDER BY code").fetchall()
    assert [tuple(r) for r in rows] == [("W77", "active", 360000), ("W78", "active", 100000)]
    after = stock.stock_levels(s, by_location=True)
    assert after[(a, stock.MAIN)] - before[(a, stock.MAIN)] == -1  # 3 given back, 4 taken
    assert after.get((a, stock.OFFICE), 0) - before.get((a, stock.OFFICE), 0) == 2  # the 2 from the office came back
    from dibekho.core import issues
    assert issues.new_code(s) == "A79"
    with pytest.raises(PgError, match="còn hiệu lực"):
        call("web_issue_edit", p=({**edit, "replaces": _uid(s, "documents", _doc(s, "delivery", "76"))}, "jsonb"))


def test_a_yuan_note_made_on_the_web_is_recorded_in_yuan(shop):
    """cloud 022 (user, 21/11/2026): web_issue_money keeps the yuan prices and marks the note CNY with the window's
    rate; web_issue_edit keeps the currency it is given; the staff cannot; web_api_version says 22."""
    s, _, call, cloud = shop
    a = _pid(s, "SP001")
    assert call("web_api_version") >= 22
    p = {"doc_date": "2026-11-21", "customer": "Công ty A", "phone": "", "contact": "", "address": "", "tax_code": "",
         "email": "", "currency": "CNY", "fx_rate": 3800, "lines": [
             {"product_id": _uid(s, "products", a), "qty_main": 2, "qty_office": 0, "unit_price": 12.5, "note": ""}]}
    with pytest.raises(PgError, match="chủ"):
        call("web_issue_money", account=STAFF, p=(p, "jsonb"))
    made = call("web_issue_money", p=(p, "jsonb"))
    _pull(s, cloud)
    doc = s.execute("SELECT * FROM documents WHERE code = ?", (made["code"],)).fetchone()
    assert (doc["currency"], doc["fx_rate"], doc["note_total"]) == ("CNY", 3800, 25)
    assert s.execute("SELECT unit_price, amount FROM document_lines WHERE document_id = ?", (doc["id"],)).fetchone()[:] == (12.5, 25)
    edit = {**p, "replaces": made["id"], "lines": [{**p["lines"][0], "unit_price": 13}]}
    again = call("web_issue_edit", p=(edit, "jsonb"))
    assert again["code"] == made["code"]
    _pull(s, cloud)
    doc = s.execute("SELECT * FROM documents WHERE code = ? AND status = 'active'", (made["code"],)).fetchone()
    assert (doc["currency"], doc["fx_rate"], doc["note_total"]) == ("CNY", 3800, 26)
    dong = call("web_issue_edit", p=({**edit, "replaces": again["id"], "currency": "VND"}, "jsonb"))
    _pull(s, cloud)
    assert s.execute("SELECT currency, fx_rate FROM documents WHERE code = ? AND status = 'active'",
                     (dong["code"],)).fetchone()[:] == ("VND", None)


def test_bac_ninh_on_the_web(shop):
    """cloud 023 (user, 25/11/2026): place 3 = Văn phòng Bắc Ninh is taken by every web write, like the app;
    web_issue takes qty_bn; a note from Bắc Ninh only is at Bắc Ninh; web_api_version says 23."""
    s, twin, call, cloud = shop
    assert call("web_api_version") >= 23
    a = _pid(twin, "SP001")
    with db.transaction(twin):
        stock.transfer(twin, date(2026, 11, 25), stock.MAIN, stock.BAC_NINH, [stock.Line(a, 4)])
        stock.stock_count(twin, date(2026, 11, 25), {(a, stock.BAC_NINH): 3})
    call("web_transfer", p=({"date": "2026-11-25", "from": 1, "to": 3, "lines": _lines(s, ("SP001", 4, ""))}, "jsonb"))
    call("web_stock_count", p=({"count_date": "2026-11-25", "lines": [
        {"product_id": _uid(s, "products", _pid(s, "SP001")), "location_id": 3, "qty": 3}]}, "jsonb"))
    _same(s, twin, cloud)
    pa = _uid(s, "products", _pid(s, "SP001"))
    before = stock.stock_levels(s, by_location=True)
    p = {"doc_date": "2026-11-25", "customer": "Công ty A", "phone": "", "contact": "", "address": "", "tax_code": "",
         "email": "", "lines": [{"product_id": pa, "qty_main": 1, "qty_office": 0, "qty_bn": 2, "unit_price": 10, "note": ""}]}
    mixed = call("web_issue", p=(p, "jsonb"))
    only_bn = call("web_issue", p=({**p, "lines": [{**p["lines"][0], "qty_main": 0, "qty_bn": 1}]}, "jsonb"))
    _pull(s, cloud)
    sa = _pid(s, "SP001")
    after = stock.stock_levels(s, by_location=True)
    assert before[(sa, stock.MAIN)] - after[(sa, stock.MAIN)] == 1
    assert before[(sa, stock.BAC_NINH)] - after[(sa, stock.BAC_NINH)] == 3
    doc = lambda code: s.execute("SELECT * FROM documents WHERE code = ?", (code,)).fetchone()  # noqa: E731
    assert doc(mixed["code"])["location_id"] == stock.MAIN and doc(only_bn["code"])["location_id"] == stock.BAC_NINH
    line = s.execute("SELECT location_id, qty FROM document_lines WHERE document_id = ?", (doc(only_bn["code"])["id"],))
    assert tuple(line.fetchone()) == (stock.BAC_NINH, 1)
    from dibekho.core import issues
    _, back = issues.load(s, doc(mixed["code"])["id"])
    assert [(ln.qty_main, ln.qty_office, ln.qty_bn) for ln in back.lines] == [(1, 0, 2)]
    call("web_set_location", p_doc=(_uid(s, "documents", doc(only_bn["code"])["id"]), "uuid"), p_location=(2, "integer"))
    call("web_set_location", p_doc=(_uid(s, "documents", doc(only_bn["code"])["id"]), "uuid"), p_location=(3, "integer"))
    with pytest.raises(PgError, match="không hợp lệ"):
        call("web_trial", p=({"date": "2026-11-25", "location": 5, "lines": _lines(s, ("SP001", 1, ""))}, "jsonb"))


def test_the_web_changes_the_company_lines_as_the_app_does(shop):
    """cloud 024 (user, 27/11/2026): the owner changes the lines on top of a Phiếu xuất kho on the web; the app reads
    them as its own after the next pull. Both empty: forgotten."""
    s, twin, call, cloud = shop
    call("web_letterhead_set", p_name=("样本公司 \n\n CÔNG TY  MẪU", "text"), p_address=(" Số 1, thành phố Mẫu ", "text"))
    deliveries.set_letterhead(twin, "样本公司 \n\n CÔNG TY  MẪU", " Số 1, thành phố Mẫu ")
    _pull(s, cloud)
    assert deliveries.letterhead(s) == deliveries.letterhead(twin) == ["样本公司\nCÔNG TY MẪU", "Số 1, thành phố Mẫu"]
    call("web_letterhead_set", p_name=("", "text"), p_address=(" ", "text"))
    _pull(s, cloud)
    assert deliveries.letterhead(s) == []


def test_an_online_order_made_on_the_web_takes_kho_san_only(shop):
    """cloud 026 (22/12/2026): its own SW series, the goods from place 4, no crossing between shop and online."""
    s, _, call, cloud = shop
    a = _pid(s, "SP001")
    shop_line = {"product_id": _uid(s, "products", a), "qty_main": 1, "unit_price": 100, "note": ""}
    online_line = {"product_id": _uid(s, "products", a), "qty_online": 2, "unit_price": 100, "note": ""}
    head = {"doc_date": "2026-12-22", "customer": "Shopee", "phone": "", "contact": "", "address": ""}
    p = {**head, "online": True, "ref_code": "  241222ABC ", "lines": [online_line]}
    before = stock.stock_levels(s, by_location=True)
    made = call("web_issue", p=(p, "jsonb"))
    assert made["code"] == "SW1"
    with pytest.raises(PgError, match="Kho sàn"):
        call("web_issue", p=({**p, "lines": [shop_line]}, "jsonb"))
    with pytest.raises(PgError, match="Kho sàn"):
        call("web_issue", p=({**head, "lines": [online_line]}, "jsonb"))
    assert call("web_issue", p=({**head, "lines": [shop_line]}, "jsonb"))["code"] == "W77"  # the shop's series untouched
    with pytest.raises(PgError, match="Không đổi được đơn online"):
        call("web_issue_edit", p=({**head, "lines": [shop_line], "replaces": made["id"]}, "jsonb"))
    again = call("web_issue_edit", p=({**p, "replaces": made["id"]}, "jsonb"))
    assert again["code"] == "SW1"
    with pytest.raises(PgError, match="Kho sàn"):
        call("web_set_location", p_doc=(again["id"], "uuid"), p_location=(1, "integer"))
    _pull(s, cloud)
    doc = s.execute("SELECT location_id, ref_code FROM documents WHERE code = 'SW1' AND status = 'active'").fetchone()
    assert tuple(doc) == (4, "241222ABC")
    assert before.get((a, 4), 0) - stock.stock_levels(s, by_location=True)[(a, 4)] == 2
    # 027: the company that bought is the customer, the marketplace stands beside it; details need a company
    named = {**p, "customer": "Công ty Mẫu", "platform": "Shopee", "phone": "0900000000"}
    assert call("web_issue", p=(named, "jsonb"))["code"] == "SW2"
    with pytest.raises(PgError, match="tên công ty"):
        call("web_issue", p=({**p, "phone": "0900000000"}, "jsonb"))
    _pull(s, cloud)
    doc = s.execute("SELECT c.name, c.phone, d.platform FROM documents d JOIN customers c ON c.id = d.customer_id "
                    "WHERE d.code = 'SW2'").fetchone()
    assert tuple(doc) == ("Công ty Mẫu", "0900000000", "Shopee")

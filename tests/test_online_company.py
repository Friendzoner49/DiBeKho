"""Online orders with the company that bought, and a whole order sent back (customer, 23/12/2026)."""

from datetime import date

import pytest

from dibekho import db
from dibekho.core import catalog, issues, queries, receipts
from dibekho.core.issues import IssueInput, IssueLineInput
from dibekho.core.receipts import ONLINE_RETURN, ReceiptInput, ReceiptLineInput
from dibekho.core.stock import MAIN, ONLINE, close_document, stock_count, stock_levels

DAY = date(2026, 12, 22)


@pytest.fixture
def paint(conn):
    with db.transaction(conn):
        pid = catalog.create_product(conn, "Sơn mẫu", "", "20KG", "thùng", "Sơn")
        stock_count(conn, date(2026, 12, 1), {(pid, MAIN): 50, (pid, ONLINE): 20})
    return pid


def order(pid, ref="REF-1", company="Công ty Mẫu", price=200000, **more):
    return IssueInput(DAY, company or "Shopee", platform="Shopee" if company else "", online=True, ref_code=ref,
                      lines=[IssueLineInput(pid, qty_online=2, unit_price=price),
                             IssueLineInput(pid, qty_online=1, unit_price=price - 30000)], **more)


def head(conn, doc_id):
    return queries.document(conn, doc_id)[0]


def in_online(conn, pid):
    return stock_levels(conn, by_location=True).get((pid, ONLINE), 0)


def test_the_company_is_the_customer_and_the_marketplace_stands_beside(conn, ws, paint):
    doc_id, _ = issues.save(conn, ws, order(paint, phone="0900000000", contact="Người Mẫu"))
    d = head(conn, doc_id)
    assert (d["customer_name"], d["platform"], d["phone"], d["contact"]) == (
        "Công ty Mẫu", "Shopee", "0900000000", "Người Mẫu")
    data = issues.load(conn, doc_id)[1]
    assert (data.customer_name, data.platform) == ("Công ty Mẫu", "Shopee")
    doc_id, _ = issues.edit(conn, ws, doc_id, data)  # the file round-trips both
    assert head(conn, doc_id)["platform"] == "Shopee"
    assert "Công ty Mẫu" not in issues.platforms(conn)
    assert [r["id"] for r in queries.documents(conn, online=True, text="shopee")] == [doc_id]
    assert issues.last_price(conn, "Shopee", paint, online=True) == 200000


def test_contact_details_need_a_company(conn, paint):
    bad = order(paint, company="", phone="0900000000")
    assert ("online.need_company", {}) in issues.problems(conn, bad)


@pytest.mark.parametrize("company", ["Công ty Mẫu", ""])
def test_a_whole_order_sent_back(conn, ws, paint, company):
    doc_id, _ = issues.save(conn, ws, order(paint, company=company))
    data = receipts.whole_return(conn, doc_id, DAY)
    assert (data.customer_name, data.ref_code, data.source) == ("Shopee", "REF-1", ONLINE_RETURN)
    assert [(ln.product_id, ln.qty, ln.unit_price) for ln in data.lines] == [(paint, 3, 190000)]
    back = receipts.save(conn, data, ws=ws)
    assert in_online(conn, paint) == 20
    d = head(conn, back)
    assert d["customer_name"] == (company or "Shopee") and d["platform"] == ("Shopee" if company else "")
    assert receipts.returned_orders(conn) == {doc_id}
    assert receipts.whole_return(conn, doc_id, DAY) is None
    assert receipts.load(conn, back).customer_name == "Shopee"
    again = receipts.save(conn, receipts.load(conn, back), replaces=back, ws=ws)  # an edit keeps the company
    assert head(conn, again)["customer_name"] == (company or "Shopee")
    with db.transaction(conn):
        close_document(conn, again, "cancelled")
    assert receipts.returned_orders(conn) == set()  # back under 'Đơn bán'


def test_a_part_already_back_is_not_taken_twice(conn, ws, paint):
    doc_id, _ = issues.save(conn, ws, order(paint))
    receipts.save(conn, ReceiptInput(DAY, ONLINE_RETURN, customer_name="Shopee", ref_code="REF-1",
                                     lines=[ReceiptLineInput(1, paint)]), ws=ws)
    assert receipts.returned_orders(conn) == set()
    assert [ln.qty for ln in receipts.whole_return(conn, doc_id, DAY).lines] == [2]


def test_two_orders_under_one_marketplace_number_stay_apart(conn, ws, paint):
    first, _ = issues.save(conn, ws, order(paint))
    second, _ = issues.save(conn, ws, order(paint))
    data = receipts.whole_return(conn, second, DAY)
    assert data.ref_code == head(conn, second)["code"]
    receipts.save(conn, data, ws=ws)
    assert receipts.returned_orders(conn) == {second}


@pytest.mark.parametrize("typed", ["Shopee", "shopee"])  # also when no customer row is named after the marketplace
def test_every_order_under_a_company_and_the_marketplace_typed_any_way(conn, ws, paint, typed):
    sent = order(paint)
    sent.platform = typed
    doc_id, _ = issues.save(conn, ws, sent)
    assert conn.execute("SELECT COUNT(*) FROM customers").fetchone()[0] == 1  # the company only
    assert receipts.customer_orders(conn, "SHOPEE", online=True) == ["REF-1"]
    assert receipts.return_price(conn, "Shopee", paint, "REF-1", online=True) == 200000
    assert receipts.suggestions(conn, ONLINE_RETURN, customer_id="Shopee") == [paint]
    part = ReceiptInput(DAY, ONLINE_RETURN, customer_name="Shopee", ref_code="REF-1",
                        lines=[ReceiptLineInput(1, paint)])
    assert head(conn, receipts.save(conn, part, ws=ws))["platform"] == typed
    receipts.save(conn, receipts.whole_return(conn, doc_id, DAY), ws=ws)
    assert receipts.returned_orders(conn) == {doc_id}

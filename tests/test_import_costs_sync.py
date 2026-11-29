"""Import prices on shared data (cloud/supabase/025): the owner's machines get them, a staff account never does."""

from datetime import date

import pytest

from dibekho import db
from dibekho.core import costs, receipts
from dibekho.core.cloud import approval, twoway
from tests.pgdb import PgError, needs_pg
from tests.test_staff_push import OWNER, STAFF, VIEWER, _pid, _shop, cloud, pg  # noqa: F401

pytestmark = needs_pg


def _priced(conn, day, qty, cost, currency="CNY", replaces=None):
    p = _pid(conn, "SP001")
    data = receipts.ReceiptInput(date(2026, 11, day), receipts.SUPPLIER, supplier_name="Cua khau",
                                 cost_currency=currency, lines=[receipts.ReceiptLineInput(qty, p, unit_cost=cost)])
    return receipts.save(conn, data, replaces=replaces)


def _latest(conn):
    return costs.latest(conn).get(_pid(conn, "SP001"))


def test_a_staff_account_never_receives_prices_but_does_not_fall_behind(tmp_path, cloud):  # noqa: F811
    a, b = _shop(tmp_path, cloud)
    _priced(a, 2, 5, 12.5)
    twoway.sync_round(a, cloud, OWNER, "A")
    pulled = cloud.rpc("sync_pull", {"p_after": 0}, STAFF)
    assert pulled["tables"]["receipt_costs"] == [] and pulled["costs"] is False
    assert pulled["max_rev"] == cloud.rpc("sync_pull", {"p_after": 0}, OWNER)["max_rev"]
    assert cloud.session.query("select count(*) as n from public.receipt_costs", sub=OWNER)[0]["n"] == 1

    approval.staff_round(b, cloud, STAFF, "B")
    assert b.execute("SELECT COUNT(*) FROM receipt_costs").fetchone()[0] == 0 and _latest(b) is None

    # the staff machine edits that receipt; a price-only write by the owner in between does not make it stale
    doc = b.execute("SELECT id FROM documents WHERE code = 'HV002' AND status = 'active'").fetchone()[0]
    receipts.save(b, receipts.ReceiptInput(date(2026, 11, 2), receipts.SUPPLIER, supplier_name="Cua khau",
                                           lines=[receipts.ReceiptLineInput(9, _pid(b, "SP001"))]), replaces=doc)
    approval.staff_round(b, cloud, STAFF, "B")
    assert approval.state(b)["status"] == "pending"
    request = approval.pending(cloud, OWNER)[0]
    assert approval.decide(cloud, OWNER, request["id"], True)["ok"]
    twoway.sync_round(a, cloud, OWNER, "A")
    assert _latest(a) == (12.5, "CNY")  # kept: those of the version it replaced
    a.close()
    b.close()


def test_prices_in_a_staff_batch_are_dropped(cloud):  # noqa: F811
    cloud.rpc("push_request_send", {"p_device": "B", "p_base": 0, "p_summary": [],
                                    "p_batch": {"receipt_costs": [{"id": "x"}]}}, STAFF)
    assert cloud.session.query("select batch from public.push_requests")[0]["batch"] == {}


def test_a_machine_that_missed_prices_catches_up(tmp_path, cloud):  # noqa: F811
    a, b = _shop(tmp_path, cloud)
    b.close()
    other = db.connect(tmp_path / "c.sqlite")
    twoway.start_from_cloud(other)
    twoway.sync_round(other, cloud, OWNER, "C")
    _priced(a, 2, 5, 3, "USD")
    twoway.sync_round(a, cloud, OWNER, "A")
    # as an app from before 014: it moved its cursor past the price without storing it
    pulled = twoway.fetch(cloud, OWNER, twoway.cursor(other))
    pulled["tables"].pop("receipt_costs")
    pulled.pop("costs")
    twoway.merge(other, pulled)
    db.set_meta(other, twoway.COSTS_KEY, "")
    assert _latest(other) is None
    twoway.sync_round(other, cloud, OWNER, "C")
    assert _latest(other) == (3, "USD") and not twoway.costs_behind(other)
    assert not twoway.conflicts(other)
    a.close()
    other.close()


def test_the_web_changes_prices_only_and_only_for_the_owner(tmp_path, cloud):  # noqa: F811
    a, b = _shop(tmp_path, cloud)
    b.close()
    _priced(a, 2, 5, 12.5)
    twoway.sync_round(a, cloud, OWNER, "A")
    doc = cloud.session.query("select id from public.documents where code = 'HV002'")[0]["id"]
    line = cloud.session.query("select id from public.document_lines where document_id = $1", [doc])[0]["id"]
    p = {"document_id": doc, "currency": "USD", "lines": [{"line_id": line, "unit_cost": 2}]}
    for sub in (STAFF, VIEWER):
        with pytest.raises(PgError, match="not allowed"):
            cloud.rpc("web_receipt_costs", {"p": p}, sub)
    stock_before = cloud.session.query("select count(*) as n, sum(qty) as q from public.stock_movements")[0]
    assert cloud.rpc("web_receipt_costs", {"p": p}, OWNER) == {"ok": True}
    assert cloud.session.query("select count(*) as n, sum(qty) as q from public.stock_movements")[0] == stock_before
    twoway.sync_round(a, cloud, OWNER, "A")
    assert _latest(a) == (2, "USD") and a.execute("SELECT COUNT(*) FROM receipt_costs").fetchone()[0] == 1
    with pytest.raises(PgError, match="âm"):
        cloud.rpc("web_receipt_costs", {"p": {**p, "lines": [{"line_id": line, "unit_cost": -1}]}}, OWNER)
    a.close()

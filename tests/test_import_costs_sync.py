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


def test_a_line_deleted_by_an_app_without_prices_takes_its_price_along(tmp_path, cloud):  # noqa: F811
    """An older app (restore / delete all on shared data) deletes lines and knows nothing of receipt_costs: a price
    left behind would stop every machine that pulls it."""
    a, b = _shop(tmp_path, cloud)
    b.close()
    _priced(a, 2, 5, 3)
    twoway.sync_round(a, cloud, OWNER, "A")
    pulled = cloud.rpc("sync_pull", {"p_after": 0}, OWNER)
    line = pulled["tables"]["receipt_costs"][0]["line_id"]
    assert cloud.rpc("sync_push", {"p_device": "old", "p_expected": pulled["max_rev"],
                                   "p_batch": {"document_lines": [{"id": line, "deleted": True}]}}, OWNER)["ok"]
    new = db.connect(tmp_path / "c.sqlite")
    twoway.start_from_cloud(new)
    twoway.sync_round(new, cloud, OWNER, "C")
    assert new.execute("SELECT COUNT(*) FROM receipt_costs").fetchone()[0] == 0
    twoway.sync_round(a, cloud, OWNER, "A")
    assert a.execute("SELECT COUNT(*) FROM receipt_costs").fetchone()[0] == 0
    a.close()
    new.close()


def test_an_older_app_writing_the_same_lines_again_keeps_the_prices(tmp_path, cloud):  # noqa: F811
    """Its restore marks every line deleted and writes them again in one push."""
    a, b = _shop(tmp_path, cloud)
    b.close()
    _priced(a, 2, 5, 3)
    twoway.sync_round(a, cloud, OWNER, "A")
    pulled = cloud.rpc("sync_pull", {"p_after": 0}, OWNER)
    lines = [{k: v for k, v in r.items() if k != "rev"} for r in pulled["tables"]["document_lines"]]
    batch = {"document_lines": [{"id": r["id"], "deleted": True} for r in lines] + lines}
    assert cloud.rpc("sync_push", {"p_device": "old", "p_expected": pulled["max_rev"], "p_batch": batch}, OWNER)["ok"]
    live = "select count(*) as n from public.receipt_costs where not deleted"
    assert cloud.session.query(live)[0]["n"] == 1
    a.close()


def test_staff_and_viewers_cannot_read_the_price_table_directly(tmp_path, cloud):  # noqa: F811
    a, b = _shop(tmp_path, cloud)
    b.close()
    _priced(a, 2, 5, 3)
    twoway.sync_round(a, cloud, OWNER, "A")
    cloud.session.query("grant select on public.receipt_costs to authenticated")  # Supabase's default grant
    count = "select count(*) as n from public.receipt_costs"
    try:
        cloud.session.query("set role authenticated")
        assert cloud.session.query(count, sub=OWNER)[0]["n"] == 1
        assert cloud.session.query(count, sub=STAFF)[0]["n"] == 0
        assert cloud.session.query(count, sub=VIEWER)[0]["n"] == 0
    finally:
        cloud.session.query("reset role")
    a.close()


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


class _Before025:
    """The cloud without SQL 025: no 'costs' in what it answers, and a table it does not know is ignored."""

    def __init__(self, real):
        self.real = real

    def rpc(self, name, args, token):
        if name == "sync_push":
            args = {**args, "p_batch": {k: v for k, v in args["p_batch"].items() if k != "receipt_costs"}}
        answer = self.real.rpc(name, args, token)
        if name == "sync_pull":
            answer.pop("costs", None)
        return answer


def test_prices_wait_for_a_cloud_that_can_hold_them(tmp_path, cloud):  # noqa: F811
    a, b = _shop(tmp_path, cloud)
    b.close()
    _priced(a, 2, 5, 3)
    twoway.sync_round(a, _Before025(cloud), OWNER, "A")
    assert _latest(a) == (3, "CNY")
    twoway.sync_round(a, cloud, OWNER, "A")  # SQL 025 has run
    assert cloud.session.query("select count(*) as n from public.receipt_costs", sub=OWNER)[0]["n"] == 1
    a.close()

"""The web's import prices and values (webapp/costs.js, run under node) are the app's (core/costs.py, core/fx.py)."""

import json
import shutil
import subprocess
from datetime import date, datetime
from pathlib import Path

import pytest

from dibekho import db
from dibekho.core import catalog, costs, fx, receipts
from dibekho.core.cloud import replica
from dibekho.core.receipts import RETURN, SUPPLIER, ReceiptInput, ReceiptLineInput

ROOT = Path(__file__).resolve().parent.parent
NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(NODE is None, reason="node is not installed")

RUNNER = """
const fs = require("fs");
const C = require(process.argv[2]);
const data = JSON.parse(fs.readFileSync(process.argv[3], "utf8"));
const ix = C.index(data), newest = C.latest(ix);
const receipts = {};
for (const d of data.documents) if (d.kind === "receipt" && d.status === "active")
  receipts[d.code] = C.receiptLines(ix, d, newest).map((v) => [v.cost, v.currency, v.amount]);
const latest = {};
for (const [id, p] of newest) latest[id] = [p.cost, p.currency];
const sums = { VND: 100000, CNY: 10, USD: 2 };
const texts = ["VND", "CNY", "USD"].map((v) => C.text(sums, v, data.rate, "vi-VN"));
texts.push(C.text(sums, "VND", { vnd_per_cny: 3500 }, "vi-VN"), C.text({ USD: 12.5 }, "USD", null, "vi-VN"), C.text({}, "VND", null));
const typed = ["", "12", "12,5", "12.5", "25.000", "1,2,3", "-1", ".5"].map((s) => { const v = C.parsePrice(s); return Number.isNaN(v) ? "bad" : v; });
process.stdout.write(JSON.stringify({ receipts, latest, texts, typed }));
"""


def test_web_costs_match_the_app(conn, tmp_path):
    with db.transaction(conn):
        a, b, c = (catalog.create_product(conn, f"Keo {x}", unit="thung") for x in "ABC")

    def goods_in(day, lines, currency="VND", replaces=None, source=SUPPLIER):
        return receipts.save(conn, ReceiptInput(date(2026, 11, day), source, supplier_name="Cua khau",
                                                customer_name="Khach A", cost_currency=currency,
                                                lines=[ReceiptLineInput(q, p, unit_cost=v) for p, q, v in lines]),
                             replaces=replaces)

    first = goods_in(1, [(a, 10, 3), (b, 2, 4.5)], "USD")
    goods_in(1, [(b, 5, None), (a, 6, None)], None, replaces=first)  # a staff edit: the prices are inherited
    old = goods_in(3, [(a, 1, 100000)])
    goods_in(3, [(a, 1, 12.5), (c, 2, None)], "CNY")
    goods_in(3, [(a, 1, 90000)], replaces=old)  # the same day: the higher number still wins
    goods_in(9, [(a, 2, None), (c, 1, None)], None, source=RETURN)

    rows = replica.snapshot(conn)
    rate = fx.Rate(3500.0, datetime(2026, 11, 29), datetime(2026, 11, 29), usd_per_cny=0.14)
    data = {"documents": rows["documents"], "lines": rows["document_lines"], "costs": rows["receipt_costs"],
            "rate": {"vnd_per_cny": 3500.0, "usd_per_cny": 0.14}}
    (tmp_path / "in.json").write_text(json.dumps(data), encoding="utf-8")
    (tmp_path / "run.js").write_text(RUNNER, encoding="utf-8")
    done = subprocess.run([NODE, str(tmp_path / "run.js"), str(ROOT / "webapp" / "costs.js"), str(tmp_path / "in.json")],
                          capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert done.returncode == 0, done.stderr
    web = json.loads(done.stdout)

    docs = conn.execute("SELECT id, code FROM documents WHERE kind = 'receipt' AND status = 'active'").fetchall()
    assert set(web["receipts"]) == {d["code"] for d in docs}
    for d in docs:
        app = [[cost, cur, value] for _line, cost, cur, value in costs.receipt_lines(conn, d["id"])]
        assert web["receipts"][d["code"]] == app, d["code"]
    uid = {i: replica.uid_for(conn, "products", i, create=False) for i in (a, b, c)}
    assert web["latest"] == {uid[p]: list(v) for p, v in costs.latest(conn).items()}
    assert web["latest"][uid[a]] == [12.5, "CNY"] and web["latest"][uid[b]] == [4.5, "USD"]
    sums = {"VND": 100000, "CNY": 10, "USD": 2}
    assert web["texts"] == [fx.cost_text(sums, v, rate) for v in costs.CURRENCIES] + [
        fx.cost_text(sums, "VND", fx.Rate(3500.0, rate.updated, rate.fetched)), fx.cost_text({"USD": 12.5}, "USD", None),
        fx.cost_text({}, "VND", None)]
    assert web["typed"] == [None, 12, 12.5, 12.5, "bad", "bad", "bad", 0.5]

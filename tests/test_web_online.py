"""Online marketplace orders on the web (22/12/2026): their goods leave stock, their money is not the shop's."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(NODE is None, reason="node is not installed")

RUNNER = """
const S = require(process.argv[1]);
const doc = (id, code) => ({ id, code, kind: "delivery", status: "active", doc_date: "2026-12-01", customer_id: "c", fee_amount: 5 });
const data = { products: [{ id: "p", active: true }], customers: [], documents: [doc("a", "A1"), doc("s", "S1"), doc("w", "SW2"),
  { ...doc("t", "TL001"), kind: "receipt", receipt_source: "online_return" }],
  lines: ["a", "s", "w", "t"].map((d) => ({ document_id: d, product_id: "p", amount: 100 })),
  movements: ["a", "s", "w"].map((d) => ({ document_id: d, product_id: "p", qty: -1, kind: "delivery_out", occurred_on: "2026-12-01" })) };
const [row] = S.summary(data, "2026-12-01", "2026-12-31", {}, "none");
const m = S.money(data, "2026-12-01", "2026-12-31", {});
console.log(JSON.stringify({ out: row.qty_out, revenue: row.revenue, orders: m.orders, goods: m.goods, fees: m.fees, returned: m.returned,
  codes: ["S1", " sw3 ", "A1", "S12-A", "S5#2", "SP008"].map(S.isOnline) }));
"""


def test_online_orders_count_as_goods_out_but_not_as_revenue():
    stats = Path(__file__).resolve().parent.parent / "webapp" / "stats.js"
    done = subprocess.run([NODE, "-e", RUNNER, str(stats)], capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout) == {"out": 3, "revenue": 100, "orders": 1, "goods": 100, "fees": 5, "returned": 0,
                                       "codes": [True, True, False, False, False, False]}

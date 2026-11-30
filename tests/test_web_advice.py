"""The web's goods offered first, goods to order soon (webapp/advice.js) and what an edit changes (webapp/changes.js),
run under node, are the app's (core/advice.py, core/changes.py, ui/common.changes_text)."""

import json
import shutil
import subprocess
from datetime import date, timedelta
from pathlib import Path

import pytest

from dibekho import db
from dibekho.core import advice, catalog
from dibekho.core.changes import Item, compare
from dibekho.core.cloud import replica
from dibekho.core.stock import Line, close_document, insert_document, record_trial_use, stock_count
from dibekho.i18n import t
from dibekho.ui.common import changes_text

WEB = Path(__file__).resolve().parent.parent / "webapp"
NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(NODE is None, reason="node is not installed")
TODAY = date(2026, 11, 30)


def _node(tmp_path, script, data):
    (tmp_path / "in.json").write_text(json.dumps(data), encoding="utf-8")
    (tmp_path / "run.js").write_text("const input = JSON.parse(require('fs').readFileSync(process.argv[3], 'utf8'));"
                                     "const web = (name) => require(process.argv[2] + '/' + name);"
                                     f"process.stdout.write(JSON.stringify((() => {{ {script} }})()));", encoding="utf-8")
    done = subprocess.run([NODE, str(tmp_path / "run.js"), str(WEB), str(tmp_path / "in.json")],
                          capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def test_web_advice_matches_the_app(conn, tmp_path):
    def sell(pid, qty, days_ago, customer=None):
        code = str(1 + conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0])
        return insert_document(conn, "delivery", TODAY - timedelta(days=days_ago), [Line(pid, qty)], code=code,
                               code_norm=code, customer_id=customer)

    with db.transaction(conn):
        goods = [catalog.create_product(conn, f"Keo {i}", unit="thung") for i in range(14)]
        me = catalog.upsert_customer(conn, "Khach Mau", phone="0900 000 001")
        stock_count(conn, TODAY - timedelta(days=200), {p: 40 + 10 * i for i, p in enumerate(goods)})
        for i, p in enumerate(goods):
            for n in range(1 + i % 4):
                sell(p, 7.5 + i, 3 * n + i, me if i % 5 == 0 else None)
        sell(goods[1], 1, 150)        # sold for a long time: its speed is over 90 days
        sell(goods[2], 60, 89)        # the first of the 90 days
        sell(goods[3], 500, 90)       # 91 days with today: outside
        sell(goods[4], 500, -1)       # dated tomorrow
        sell(goods[5], 45, 1, me)     # below zero
        close_document(conn, sell(goods[6], 500, 1))
        back = insert_document(conn, "receipt", TODAY, [Line(goods[7], 3.5)])
        conn.execute("UPDATE documents SET receipt_source = 'return' WHERE id = ?", (back,))
        insert_document(conn, "receipt", TODAY, [Line(goods[8], 5)])
        record_trial_use(conn, TODAY, 1, [Line(goods[9], 4)])
        conn.execute("UPDATE products SET active = 0 WHERE id = ?", (goods[10],))
    rows = replica.snapshot(conn)
    uid = {p: replica.uid_for(conn, "products", p, create=False) for p in goods}
    model = {"products": rows["products"], "customers": rows["customers"], "documents": rows["documents"],
             "lines": rows["document_lines"], "movements": rows["stock_movements"]}
    web = _node(tmp_path, "const A = web('advice.js'); return { tips: A.toOrder(input, '2026-11-30'),"
                          " all: A.frequent(input, '', '2026-11-30'), mine: A.frequent(input, 'Khach Mau', '2026-11-30'),"
                          " other: A.frequent(input, 'Khong co', '2026-11-30') };", model)
    for name, key in (("", "all"), ("Khach Mau", "mine"), ("Khong co", "other")):
        assert web[key] == [uid[p] for p in advice.frequent(conn, name, TODAY)], name
    assert web["mine"] != web["all"] and len(web["all"]) == advice.FREQUENT
    tips = advice.to_order(conn, TODAY)
    assert len(tips) > 5 and any(x.days_left == 0 for x in tips)
    assert [(x["product_id"], x["days_left"], x["quantity"]) for x in web["tips"]] == [
        (uid[x.product_id], x.days_left, x.quantity) for x in tips]
    assert [x["sold"] for x in web["tips"]] == pytest.approx([x.sold for x in tips])
    assert [x["stock"] for x in web["tips"]] == pytest.approx([x.stock for x in tips])


def _line(key, qty, price=""):
    return Item(key, f"Keo {key}", [("SL", qty), ("Gia", price)])


OLD = [_line(1, "2", "100"), _line(1, "5", "90"), _line(2, "5")]
CASES = [
    ([("Ngay", "01/11")], [("Ngay", "01/11")], OLD, OLD),
    ([("Ngay", "01/11"), ("Ghi chu", "")], [("Ngay", "02/11"), ("Ghi chu", "gap")], OLD, [_line(1, "3", "100"), _line(3, "1")]),
    ([], [], OLD, [_line(1, "5", "90"), _line(2, "5")]),
    ([], [], OLD, [_line(1, "5", "90"), _line(1, "3", "")]),
    ([], [], OLD, list(reversed(OLD))),
    ([("Ghi chu", "cu")], [("Ghi chu", "")], [], [_line(4, "")]),
]


def test_web_changes_match_the_app(tmp_path):
    data = [[old, new, [vars(x) for x in a], [vars(x) for x in b]] for old, new, a, b in CASES]
    web = _node(tmp_path, "const C = web('changes.js'), W = web('i18n.js').WEB_TEXT.vi;"
                          " const tr = (k, v = {}) => W[k].replace(/\\{(\\w+)\\}/g, (_m, n) => v[n]);"
                          " return input.map((c) => { const found = C.compare(...c); return [found, C.text(found, tr)]; });", data)
    for case, (found, text) in zip(CASES, web):
        app = compare(*case)
        assert [(c["kind"], c["name"], [tuple(f) for f in c["fields"]]) for c in found] == [
            (c.kind, c.name, c.fields) for c in app]
        assert text == changes_text(app)  # the same words too
    assert t("changes.after")  # named by the page as well

"""The web's estimate of a goods-in receipt (webapp/stats.js, run under node) gives the app's numbers
(core/receipts.py: latest_prices, line_values, total_value)."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from dibekho.core import queries, receipts
from dibekho.core.cloud import replica
from tests.test_web_stats import _build

ROOT = Path(__file__).resolve().parent.parent
NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(NODE is None, reason="node is not installed")

RUNNER = """
const fs = require("fs");
const S = require(process.argv[2]);
const data = JSON.parse(fs.readFileSync(process.argv[3], "utf8"));
const latest = S.latestPrices(data);
const out = {};
for (const d of data.documents) if (d.kind === "receipt") {
  const lines = data.lines.filter((l) => l.document_id === d.id).sort((a, b) => a.line_no - b.line_no);
  out[d.code] = S.receiptValue(S.receiptLines(d, lines, latest));
}
process.stdout.write(JSON.stringify(out));
"""


def test_web_receipt_values_match_the_app(conn, tmp_path):
    _build(conn)
    rows = replica.snapshot(conn)
    data = {"documents": rows["documents"], "lines": rows["document_lines"]}
    (tmp_path / "in.json").write_text(json.dumps(data), encoding="utf-8")
    (tmp_path / "run.js").write_text(RUNNER, encoding="utf-8")
    done = subprocess.run([NODE, str(tmp_path / "run.js"), str(ROOT / "webapp" / "stats.js"), str(tmp_path / "in.json")],
                          capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert done.returncode == 0, done.stderr
    web = json.loads(done.stdout)

    docs = queries.documents(conn, "receipt", include_closed=True)
    app = receipts.list_values(conn, docs)
    assert {d["code"] for d in docs} == set(web)
    for d in docs:
        v = app[d["id"]]
        assert web[d["code"]] == pytest.approx({"vnd": v.vnd, "cny": v.cny, "priced": v.priced,
                                                "unpriced": v.unpriced}), d["code"]
    assert any(v.cny for v in app.values()) and any(v.vnd for v in app.values())
    assert any(v.unpriced for v in app.values())

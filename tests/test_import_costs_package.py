"""Import prices in a .dibekho package: carried by a new one; a package from before them (schema 13) still imports."""

from datetime import date

from dibekho import db
from dibekho.core import catalog, costs, receipts, stock, transfer
from dibekho.core.workspace import Config, Workspace
from dibekho.db import sync_schema


def _open(tmp_path, name):
    ws = Workspace(tmp_path / name)
    ws.ensure()
    return ws, db.connect(ws.db_path)


def _send(conn, ws, tmp_path):
    package = transfer.export_package(conn, ws, Config(workspace=str(ws.root), device_id="a1", device_name="MayA"))
    conn.close()
    other = Workspace(tmp_path / "B")
    other.ensure()
    db.connect(other.db_path).close()
    manifest = transfer.import_package(other, package)
    return manifest, db.connect(other.db_path)


def test_a_package_keeps_the_import_prices(tmp_path):
    ws, conn = _open(tmp_path, "A")
    with db.transaction(conn):
        product = catalog.create_product(conn, "Hàng thử")
    receipts.save(conn, receipts.ReceiptInput(date(2026, 11, 2), receipts.SUPPLIER, supplier_name="Cửa khẩu",
                                              cost_currency="USD",
                                              lines=[receipts.ReceiptLineInput(5, product, unit_cost=2.5)]))
    _manifest, got = _send(conn, ws, tmp_path)
    assert costs.latest(got) == {product: (2.5, "USD")}
    got.close()


def test_a_package_from_before_import_prices_imports(tmp_path, monkeypatch):
    every = db._migration_files()
    with monkeypatch.context() as old:
        old.setattr(db, "_migration_files", lambda: [m for m in every if m[0] <= 13])
        old.setattr(sync_schema, "ensure_triggers", lambda conn: None)  # today's list names the table of 014
        ws, conn = _open(tmp_path, "A")
        with db.transaction(conn):
            product = catalog.create_product(conn, "Hàng thử")
        stock.stock_count(conn, date(2026, 11, 1), {product: 8})
        assert not conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'receipt_costs'").fetchone()
        package = transfer.export_package(conn, ws, Config(workspace=str(ws.root), device_id="a1", device_name="MayA"))
        conn.close()
    other = Workspace(tmp_path / "B")
    other.ensure()
    db.connect(other.db_path).close()
    manifest = transfer.import_package(other, package)
    got = db.connect(other.db_path)
    assert manifest.schema_version == 13 and transfer.is_older(manifest)
    assert got.execute("PRAGMA user_version").fetchone()[0] == db.schema_version()
    assert stock.stock_levels(got) == {product: 8} and costs.latest(got) == {}
    got.close()

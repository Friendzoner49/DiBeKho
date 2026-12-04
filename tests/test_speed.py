"""What keeps the app quick with many notes: checked by how the work is done, never by a clock."""

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from dibekho import i18n  # noqa: E402
from dibekho.core import deliveries  # noqa: E402
from dibekho.core.text import unaccent  # noqa: E402
from dibekho.core.workspace import Config  # noqa: E402
from tests.conftest import make_note  # noqa: E402


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def _record_notes(conn, ws, count):
    for n in range(count):
        make_note(ws.deliveries / f"{n}.xlsx", code=str(200 + n))
    deliveries.scan(conn, ws)
    for u in deliveries.unknown_lines(conn, ws):
        deliveries.create_product_for_line(conn, u)
    return deliveries.scan(conn, ws)


def _writes_on_their_own(conn, action):
    """The changes to scanned_files made outside a transaction: each one waits for the disk."""
    alone = []

    def trace(sql):
        if sql.lstrip().upper().startswith("UPDATE SCANNED_FILES") and not conn.in_transaction:
            alone.append(sql)

    conn.set_trace_callback(trace)
    try:
        action()
    finally:
        conn.set_trace_callback(None)
    return alone


def test_a_scan_with_nothing_new_writes_the_known_notes_together(conn, ws):
    """400 known notes meant 400 waits for the disk (3.9 s) at every scan, also when Kiểm kê opens."""
    assert len(_record_notes(conn, ws, 4).imported) == 4
    conn.execute("UPDATE scanned_files SET last_seen = '2000-01-01 00:00:00'")
    assert _writes_on_their_own(conn, lambda: deliveries.scan(conn, ws)) == []
    rows = conn.execute("SELECT status, last_seen FROM scanned_files").fetchall()
    assert len(rows) == 4 and all(r["status"] == "imported" and r["last_seen"] > "2001" for r in rows)


def test_moved_notes_are_written_together_and_found_where_they_went(conn, ws):
    _record_notes(conn, ws, 3)
    deliveries.move_all_out(ws)
    deliveries.scan(conn, ws)  # back into da-xu-ly/
    paths = [r["rel_path"] for r in conn.execute("SELECT rel_path FROM scanned_files")]
    assert len(paths) == 3 and all(p.startswith("da-xu-ly/") and (ws.deliveries / p).exists() for p in paths)


def test_unaccent_keeps_equal_numbers_apart():
    assert [unaccent(v) for v in (1, 1.0, True, "Đá Trắng", None)] == ["1", "1.0", "true", "da trang", ""]


def test_the_forget_buttons_are_made_when_an_order_is_opened(app, ws, monkeypatch):
    """One button per learned line of every closed order made Cài đặt slow to open."""
    from dibekho.ui.common import AppContext
    from dibekho.ui.settings_page import SettingsPage

    i18n.set_language("vi")
    ctx = AppContext(Config(workspace=str(ws.root), language="vi", device_id="x", device_name="t"), ws)
    _record_notes(ctx.conn, ws, 3)
    page = SettingsPage(ctx, lambda: None)
    page.show()
    page.tabs.setCurrentIndex(1)
    app.processEvents()
    tree = page.learned

    def button(order):
        return tree.itemWidget(tree.topLevelItem(order).child(0), 3)

    assert tree.topLevelItemCount() == 3 and all(tree.topLevelItem(i).isFirstColumnSpanned() for i in range(3))
    assert [button(i) for i in range(3)] == [None] * 3
    tree.topLevelItem(0).setExpanded(True)
    assert button(0) is not None and button(1) is None
    tree.setCurrentItem(tree.topLevelItem(1))
    QTest.keyClick(tree, Qt.Key_Asterisk)  # opens it another way
    app.processEvents()
    assert tree.topLevelItem(1).isExpanded() and button(1) is not None

    page.refresh()  # an open order stays open, with its buttons
    assert tree.topLevelItem(0).isExpanded() and button(0) is not None and button(2) is None
    asked = []
    monkeypatch.setattr(page, "forget", lambda line, doc_id: asked.append((line.label, doc_id)))
    button(0).click()
    # the order the line is listed under goes along: only that order is read again (customer, 04/12/2026)
    assert asked == [(tree.topLevelItem(0).child(0).text(0), tree.topLevelItem(0).data(0, Qt.UserRole) or None)]
    page.close()
    ctx.close()

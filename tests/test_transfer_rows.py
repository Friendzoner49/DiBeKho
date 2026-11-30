"""Chuyển hàng with one line per product, picked with the search window as on Phiếu xuất kho (customer, 30/11/2026)."""

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from dibekho import i18n
from dibekho.core.stock import MAIN, OFFICE, stock_levels
from tests.test_tester_log import _ctx, _same_name_products


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def _dialog(ws, monkeypatch, picks):
    import dibekho.ui.count_page as cp
    import dibekho.ui.pending_page as pp

    i18n.set_language("vi")
    ctx = _ctx(ws)
    ids = _same_name_products(ctx.conn)
    said = {"error": [], "info": [], "ask": []}
    monkeypatch.setattr(cp, "error", lambda parent, text: said["error"].append(text))
    monkeypatch.setattr(cp, "info", lambda parent, text: said["info"].append(text))
    monkeypatch.setattr(cp, "ask", lambda parent, text, *a, **k: said["ask"].append(text) or True)
    chosen = iter([ids[i] for i in picks])
    monkeypatch.setattr(pp.ProductPicker, "choose", lambda self: next(chosen))
    return cp.TransferDialog(ctx), ctx, ids, said


def _transfers(conn):
    return conn.execute("SELECT COUNT(*) FROM documents WHERE kind = 'transfer'").fetchone()[0]


def test_rows_are_picked_with_the_search_window_and_saved(app, ws, monkeypatch):
    dlg, ctx, ids, said = _dialog(ws, monkeypatch, [0, 1])
    assert len(dlg.rows) == 3 and dlg.rows[0].have.text() == ""
    dlg.rows[0].button.click()
    dlg.rows[1].button.click()
    assert dlg.rows[0].have.text() != ""
    dlg.rows[0].qty.setValue(2)
    dlg.rows[1].qty.setValue(1.5)
    assert dlg.rows[0].have.styleSheet()  # more than Kho tổng has (nothing yet): red
    dlg.save()
    levels = stock_levels(ctx.conn, by_location=True)
    assert (levels[(ids[0], MAIN)], levels[(ids[0], OFFICE)]) == (-2, 2)
    assert (levels[(ids[1], MAIN)], levels[(ids[1], OFFICE)]) == (-1.5, 1.5)
    assert not said["error"] and _transfers(ctx.conn) == 1
    ctx.close()


def test_the_same_product_is_not_put_on_two_rows(app, ws, monkeypatch):
    dlg, ctx, ids, said = _dialog(ws, monkeypatch, [0, 0])
    dlg.rows[0].button.click()
    dlg.rows[1].button.click()
    assert len(said["info"]) == 1 and dlg.rows[1].product_id is None
    ctx.close()


def test_a_half_filled_row_is_said_not_dropped(app, ws, monkeypatch):
    dlg, ctx, ids, said = _dialog(ws, monkeypatch, [0, 1])
    dlg.save()
    dlg.rows[0].button.click()
    dlg.rows[1].button.click()
    dlg.rows[0].qty.setValue(2)
    dlg.save()  # the second product has no quantity
    dlg.rows[1].remove.click()
    dlg.rows[1].qty.setValue(3)  # a quantity with no product
    dlg.save()
    assert len(said["error"]) == 3 and not said["ask"] and _transfers(ctx.conn) == 0
    ctx.close()


def test_a_typed_quantity_counts_and_enter_never_saves(app, ws, monkeypatch):
    dlg, ctx, ids, said = _dialog(ws, monkeypatch, [0])
    dlg.show()
    dlg.rows[0].button.click()
    app.processEvents()
    dlg.rows[0].qty.setFocus()
    dlg.rows[0].qty.selectAll()
    QTest.keyClicks(dlg.rows[0].qty, "5")
    for _ in range(2):
        QTest.keyClick(dlg.focusWidget() or dlg, Qt.Key_Return)
        app.processEvents()
    assert said["ask"] == [] and dlg.isVisible()
    assert dlg._typed() == {ids[0]: 5}
    dlg.close()
    ctx.close()

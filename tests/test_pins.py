""""Ghim cột" on Tồn kho and Kiểm kê (customer, 30/11/2026), driven with real clicks."""

from datetime import date

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLineEdit

from dibekho import db, i18n
from dibekho.core import catalog
from dibekho.core.stock import MAIN, stock_count
from dibekho.core.workspace import Config
from tests.test_locations import window


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def _page(app, ws, number):
    i18n.set_language("vi")
    ctx, win = window(ws)
    with db.transaction(ctx.conn):
        ids = [catalog.create_product(ctx.conn, f"Sơn chống thấm số {i:02d}", f"防水涂料 {i:02d}", "20KG")
               for i in range(60)]
        stock_count(ctx.conn, date(2026, 10, 1), {(p, MAIN): 5 for p in ids})
    win.show()
    win.nav.setCurrentRow(number)
    app.processEvents()
    ctx.notify()
    app.processEvents()
    page = win.stack.widget(number)
    page.table.setColumnWidth(page.table.columnCount() - 1, 4000)  # whatever the screen, the table scrolls far
    app.processEvents()
    return ctx, win, page


def _scroll_right(app, page, value=None):
    page.table.updateGeometries()  # the scroll range follows the widths at once
    app.processEvents()
    bar = page.table.horizontalScrollBar()
    bar.setValue(bar.maximum() if value is None else value)
    app.processEvents()
    return bar.value()


def _click(app, pane, column, row=2):
    index = pane.model().index(row, column)
    QTest.mouseClick(pane.viewport(), Qt.LeftButton, pos=pane.visualRect(index).center())
    app.processEvents()


def test_a_click_on_a_pinned_name_does_not_scroll_the_table_back(app, ws):
    from dibekho.ui import stock_page as sp

    ctx, win, page = _page(app, ws, 0)
    page.pin_boxes["name"].setChecked(True)
    at = _scroll_right(app, page, 2000)
    assert page.pins[sp.NAME].isVisible()
    _click(app, page.pins[sp.NAME], sp.NAME)
    assert page.table.horizontalScrollBar().value() == at
    assert page.table.currentRow() == 2
    win.close()


def test_kiem_ke_pins_names_and_keeps_what_was_counted(app, ws):
    import dibekho.ui.count_page as cp

    ctx, win, page = _page(app, ws, 4)
    r = 2
    page.table.setCurrentCell(r, cp.COUNT_COL)  # AllEditTriggers: opens the editor
    QTest.keyClicks(page.table.viewport().findChild(QLineEdit), "7")
    assert set(page.pin_boxes) == {"name", "zh"}  # no Mã column any more (04/12/2026)
    page.pin_boxes["name"].setChecked(True)
    page.pin_boxes["zh"].setChecked(True)
    assert Config.load().pinned_count == "name,zh" and Config.load().pinned_columns == ""
    at = _scroll_right(app, page)
    code, zh = page.pins[cp.NAME_COL], page.pins[cp.ZH_COL]
    assert code.isVisible() and zh.isVisible() and zh.x() == code.x() + code.width()  # Mặt hàng 1st, Tên Trung 2nd
    _click(app, zh, cp.ZH_COL, r + 1)
    assert page.table.horizontalScrollBar().value() == at
    assert page.table.item(r, cp.COUNT_COL).text() == "7"
    assert not code.viewport().findChildren(QLineEdit) and not zh.viewport().findChildren(QLineEdit)
    assert list(page._counted().values()) == [7]
    _scroll_right(app, page, 0)
    page.table.setCurrentCell(r + 2, cp.COUNT_COL)  # typing in a cell opens no second editor on a pinned pane
    app.processEvents()
    assert not code.viewport().findChildren(QLineEdit) and not zh.viewport().findChildren(QLineEdit)
    win.close()

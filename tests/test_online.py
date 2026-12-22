"""Online marketplace orders (22/12/2026): the parts the Windows app shares with the Mac app so far (the fourth place,
the note's cells, the master-data column)."""

from datetime import date

import openpyxl
import pytest

from dibekho import db
from dibekho.core.text import is_online
from dibekho.excel import master_data
from dibekho.excel.delivery_note import read_delivery_note
from dibekho.excel.issue_note import IssueHead, IssueRow, write_issue_note


def test_which_codes_are_online_orders():
    for code in ("S1", "s12", "SW3", "sw3", " S7 "):
        assert is_online(code), code
    for code in ("", None, "A1", "W2", "160", "S", "SW", "S12-A", "S 12", "S5#2", "SP008"):
        assert not is_online(code), code


def test_the_fourth_place(tmp_path):
    conn = db.connect(tmp_path / "kho.sqlite")
    assert conn.execute("SELECT code FROM locations WHERE id = 4").fetchone()[0] == "online"
    conn.close()


@pytest.mark.parametrize("ref", ["241222ABCXYZ", ""])
def test_the_note_keeps_the_marketplace_order_number(tmp_path, ref):
    head = IssueHead("S3", date(2026, 12, 22), "Shopee", ref_code=ref)
    rows = [IssueRow("SP001", "Keo mẫu", "", "1KG", 2, places=[(4, 2)], unit_price=1000, amount=2000)]
    note = read_delivery_note(write_issue_note(tmp_path / "S3.xlsx", head, rows))
    assert (note.code, note.customer_name, note.ref_code, note.tax_code) == ("S3", "Shopee", ref, "")
    assert note.lines[0].places == ((4, 2.0),)


def test_a_shop_note_keeps_its_tax_code(tmp_path):
    head = IssueHead("A3", date(2026, 12, 22), "Khách Mẫu", tax_code="0100000000")
    path = write_issue_note(tmp_path / "A3.xlsx", head, [IssueRow("SP001", "Keo mẫu", "", "1KG", 2)])
    note = read_delivery_note(path)
    assert (note.tax_code, note.ref_code) == ("0100000000", "")


@pytest.mark.parametrize("extra", [0, 1, 2])  # today's file; before Kho sàn; before Văn phòng Bắc Ninh
def test_the_stock_note_column_of_older_master_files(tmp_path, extra):
    conn = db.connect(tmp_path / "kho.sqlite")
    conn.execute("INSERT INTO products(code, name_vi, stock_note) VALUES('SP001', 'Keo mẫu', 'móp thùng')")
    path = master_data.export(tmp_path / "goc.xlsx", conn)
    conn.close()
    wb = openpyxl.load_workbook(path)
    ws = wb.worksheets[2]
    for _ in range(extra):
        ws.delete_cols(ws.max_column - 1)  # the place column just before the note
    wb.save(path)
    assert master_data.read(path)[2][0].note == "móp thùng"

"""New delivery notes are read by themselves, never too soon (core/watch.py)."""

import shutil

import pytest

from dibekho.core import deliveries, watch
from tests.conftest import make_note


def test_a_new_note_is_read_once_it_stands_still(conn, ws):
    w = watch.NoteWatch()
    w.scanning(ws)
    assert not w.due(conn, ws, now=0)
    path = make_note(ws.deliveries / "thang-10" / "a.xlsx")  # sub-folders too
    assert not w.due(conn, ws, now=10)
    assert not w.due(conn, ws, now=10 + watch.QUIET - 1)
    make_note(path, customer="Công ty Dài Hơn Nhiều")  # still being written
    assert not w.due(conn, ws, now=10 + watch.QUIET)
    assert w.due(conn, ws, now=10 + 2 * watch.QUIET)
    w.scanning(ws)
    deliveries.scan(conn, ws)
    assert not w.due(conn, ws, now=1000)  # the note waiting in the folder starts no scan again


@pytest.mark.parametrize("lock", ["~$a.xlsx", ".~a.xlsx", ".~lock.a.xlsx#"])
def test_a_note_open_in_excel_waits(conn, ws, lock):
    w = watch.NoteWatch()
    w.scanning(ws)
    make_note(ws.deliveries / "a.xlsx")
    (ws.deliveries / lock).write_bytes(b"x")
    assert not w.due(conn, ws, now=0)
    assert not w.due(conn, ws, now=500)
    (ws.deliveries / lock).unlink()
    assert w.due(conn, ws, now=501)


def test_another_note_being_written_holds_the_scan(conn, ws):
    w = watch.NoteWatch()
    w.scanning(ws)
    make_note(ws.deliveries / "a.xlsx")
    assert not w.due(conn, ws, now=0)
    make_note(ws.deliveries / "b.xlsx", code="102")
    assert not w.due(conn, ws, now=watch.QUIET + 1)
    assert w.due(conn, ws, now=2 * watch.QUIET + 1)


def test_a_copy_of_a_known_note_and_the_moved_files_start_nothing(conn, ws):
    path = make_note(ws.deliveries / "a.xlsx")
    deliveries.scan(conn, ws)
    h = conn.execute("SELECT hash FROM scanned_files").fetchone()[0]
    w = watch.NoteWatch()
    w.scanning(ws)
    copy = ws.deliveries / "mau-moi.xlsx"
    source = path if path.exists() else next(ws.deliveries_done.rglob("*.xlsx"))
    shutil.copy2(source, copy)
    assert deliveries.file_hash(copy) == h
    assert not w.due(conn, ws, now=0)
    assert not w.due(conn, ws, now=500)
    make_note(copy, code="102")  # the copy is now another note
    assert not w.due(conn, ws, now=501)
    assert w.due(conn, ws, now=501 + watch.QUIET)
    make_note(ws.deliveries_done / "cu.xlsx", code="90")  # da-xu-ly/ is not looked at
    assert all("da-xu-ly" not in str(p) for p in watch.snapshot(ws))


def test_a_folder_that_is_gone_is_no_reason_to_scan(conn, ws):
    w = watch.NoteWatch()
    make_note(ws.deliveries / "a.xlsx")
    w.scanning(ws)
    shutil.rmtree(ws.deliveries)
    assert not w.due(conn, ws, now=0)
    assert not w.due(conn, ws, now=500)

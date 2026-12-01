"""What keeps the app quick with many notes: checked by how the work is done, never by a clock."""

from dibekho.core import deliveries
from tests.conftest import make_note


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

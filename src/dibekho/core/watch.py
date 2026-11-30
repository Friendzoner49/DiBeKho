"""Reading new delivery notes by itself (user, 30/11/2026): when a note is dropped into phieu-giao-hang/, the app scans
without 'Quét lại phiếu'. Only looked at here; the window decides when a scan is safe (ui/main_window._watch_tick).

A scan records a note and moves its file, so it must not come too soon:
- a file is ready once it has not changed for QUIET seconds (being copied, saved, downloaded);
- never while it is open in Excel, WPS or LibreOffice (their lock file stands beside it): the user may be writing it;
- a copy of a note already known (made to write the next one from) starts nothing.
Looked at by polling: sub-folders count too, and the app's own moves into da-xu-ly/ are left out."""

from time import monotonic

from dibekho.core import deliveries

QUIET = 30  # s without a change before a new file is read
PERIOD = 15  # s between two looks


def snapshot(ws) -> dict:
    """{path: (size, time of the last change)} of the notes outside da-xu-ly/; what cannot be read now is left out."""
    found = {}
    try:
        files = deliveries.delivery_files(ws) + deliveries.old_excel_files(ws)  # .xls: the scan says it cannot be read
    except OSError:
        return found
    for path in files:
        if deliveries._in_done(path.relative_to(ws.deliveries).as_posix()):
            continue
        try:
            st = path.stat()
        except OSError:
            continue
        found[path] = (st.st_size, st.st_mtime_ns)
    return found


def is_open(path) -> bool:
    """Excel ('~$name.xlsx'), WPS ('.~name.xlsx') or LibreOffice has the file open."""
    return any(path.with_name(lock).exists()
               for lock in (f"~${path.name}", f".~{path.name}", f".~lock.{path.name}#"))


class NoteWatch:
    def __init__(self):
        self._scanned: dict = {}  # as the folder was when the last scan began
        self._since: dict = {}  # path -> (what it was, when first seen like that)

    def scanning(self, ws) -> None:
        """Call just before every scan: what is there now needs no scan of its own."""
        self._scanned = snapshot(ws)

    def due(self, conn, ws, now: float | None = None) -> bool:
        """Is there a new note, and is every new file ready to be read?"""
        now = monotonic() if now is None else now
        files = snapshot(ws)
        self._since = {p: self._since[p] if p in self._since and self._since[p][0] == sig else (sig, now)
                       for p, sig in files.items()}
        new = [p for p, sig in files.items() if self._scanned.get(p) != sig]
        if not new or any(now - self._since[p][1] < QUIET or is_open(p) for p in new):
            return False
        unknown = False
        for p in new:
            try:
                h = deliveries.file_hash(p)
            except OSError:
                return False  # locked or not downloaded yet: later
            if conn.execute("SELECT 1 FROM scanned_files WHERE hash = ?", (h,)).fetchone():
                self._scanned[p] = files[p]  # a copy: not looked at again until it changes
            else:
                unknown = True
        return unknown

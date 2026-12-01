"""The files of the delivery notes: in phieu-giao-hang/ (and da-xu-ly/), and their stored copies. No database here."""

import hashlib
import shutil
import stat
import tempfile
from pathlib import Path

from dibekho.core.text import nfc
from dibekho.core.workspace import PROCESSED, Workspace


def file_hash(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def _note_files(ws: Workspace, suffix: str) -> list[Path]:
    # '~$x.xlsx' = Excel lock file, '._x' = macOS metadata file
    return sorted(p for p in ws.deliveries.rglob("*") if p.suffix.lower() == suffix
                  and not p.name.startswith(("~$", ".")) and p.is_file())


def delivery_files(ws: Workspace) -> list[Path]:
    return _note_files(ws, ".xlsx")


def old_excel_files(ws: Workspace) -> list[Path]:
    """Notes saved in the Excel 97-2003 format: not readable, but the user must be told, not left wondering
    why the order never came in."""
    return _note_files(ws, ".xls")


def note_path(ws: Workspace, rel: str) -> Path:
    """The file for a stored rel_path. rel_path is kept in NFC, but a name written in NFD (files that went
    through a Mac or a chat app) is a different name for Windows: then look the file up among the notes."""
    path = ws.deliveries / rel
    if path.exists():
        return path
    for candidate in delivery_files(ws):
        if nfc(candidate.relative_to(ws.deliveries).as_posix()) == rel:
            return candidate
    return path


def _in_done(rel: str) -> bool:
    return rel.split("/", 1)[0].lower() == PROCESSED


def _free_name(target: Path) -> Path:
    n = 2
    candidate = target
    while candidate.exists():
        candidate = target.with_name(f"{target.stem} ({n}){target.suffix}")
        n += 1
    return candidate


def _remove_empty_folders(folder: Path, ws: Workspace) -> None:
    """Sub-folders emptied by a move (never phieu-giao-hang/ or da-xu-ly/ themselves)."""
    while folder not in (ws.deliveries, ws.deliveries_done) and ws.deliveries in folder.parents:
        try:
            folder.rmdir()  # only succeeds when empty
        except OSError:
            return
        folder = folder.parent


def move_all_out(ws: Workspace) -> int:
    """Put every file of phieu-giao-hang/da-xu-ly/ back into phieu-giao-hang/ (reset: read everything again)."""
    moved = 0
    if not ws.deliveries_done.exists():
        return 0
    for path in sorted(p for p in ws.deliveries_done.rglob("*") if p.is_file()):
        target = _free_name(ws.deliveries / path.relative_to(ws.deliveries_done))
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            path.replace(target)
        except OSError:  # open in Excel (or its lock file): left where it is
            continue
        moved += 1
    for folder in sorted((p for p in ws.deliveries_done.rglob("*") if p.is_dir()), reverse=True):
        try:
            folder.rmdir()
        except OSError:
            pass
    return moved


def original_copy(ws: Workspace, source_hash: str) -> Path | None:
    p = ws.originals / f"{source_hash}.xlsx"
    return p if p.exists() else None


def viewing_copy(ws: Workspace, source_hash: str, name: str = "") -> Path | None:
    """A read-only copy of the stored original in the system's temp folder, to open in Excel: the stored copy
    is never opened itself, so Excel leaves no lock file in data/phieu-goc and cannot save over it."""
    src = original_copy(ws, source_hash)
    if src is None:
        return None
    folder = Path(tempfile.gettempdir()) / "DiBeKho" / source_hash[:12]
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / (Path(name).name if name.lower().endswith(".xlsx") else f"{source_hash[:12]}.xlsx")
    try:
        if target.exists():
            target.chmod(stat.S_IWRITE | stat.S_IREAD)
        shutil.copyfile(src, target)
        target.chmod(stat.S_IREAD)
    except OSError:  # already open in Excel: open that one again
        if not target.exists():
            return src
    return target

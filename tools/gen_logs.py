"""Golden for the activity log sent to the cloud (core/cloud/logs.py anonymize), on a made-up app.log:
    uv --project K:/HeThongSonDiBe run python -X utf8 tools/gen_logs.py K:/HeThongSonDiBe

Writes Tests/DiBeKhoCoreTests/Generated/GoldenLogs.swift: the made-up log, what anonymize() gives per day, gzip bytes
and a cloud backup (.sqlite.gz of a made-up shop) as Python writes them, and the
number and hash of the window titles the app knows (from i18n/*.json, which the Swift app embeds through
tools/gen_phase3.py: run that first when the Python texts changed). Only made-up names, phones and paths here.

With --check after the folder nothing is written: it fails when the Swift texts or the window titles of the golden are
not those of the Python app (the pre-push hook; CI was red for it on 21/11 and 28/11/2026).
"""

import base64
import gzip
import hashlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path

SRC = Path(sys.argv[1]).resolve()
OUT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SRC / "src"))

from dibekho import db  # noqa: E402
from dibekho.core.cloud import logs  # noqa: E402

commit = subprocess.run(["git", "-C", str(SRC), "log", "-1", "--format=%h"], capture_output=True, text=True).stdout.strip()

LOG = """2026-11-20 08:00:01 [start] DiBeKho 0.6.2 on Darwin
2026-11-20 08:00:05 [window] Tồn kho
2026-11-20 08:00:06 [window] Chi tiết khách: Công ty Mẫu ABC
2026-11-20 08:00:07 [window] Khách Mẫu — đơn 078
2026-11-20 08:00:08 [window] Cài đặt
2026-11-20 08:01:00 [click] export /Users/an/Desktop/bao-cao thang 11.xlsx
2026-11-20 08:02:00 [scan] read 2: phieu A.xlsx, phieu B.xlsx · waiting 1
2026-11-20 08:03:00 [apply] 3 dòng của phieu-12.xlsx vào đơn 078 (0901 234 567)
    dòng 2
    dòng 3
2026-11-20 08:04:00 [ask] Khách: Công ty Mẫu · SĐT: 0901234567 → yes
2026-11-20 08:04:30 [info] Đã lưu «Phiếu xuất A001» cho "Khách Mẫu"
2026-11-20 08:04:40 [info] Đã sao lưu: 2026-11-20_080440_thu-cong.sqlite
2026-11-20 08:05:00 [error] Không mở được C:\\Users\\an\\Documents\\DiBeKho\\input\\hang ve.xlsx: email test.user+1@example.com
    Traceback (most recent call last):
      File "C:\\Users\\an\\AppData\\Local\\Programs\\DiBeKho\\_internal\\dibekho\\core\\stock.py", line 5, in f
        raise ValueError('bad value here')
    ValueError: bad
2026-11-20 08:06:00 [click] sign_in
2026-11-20 08:06:30 [data] imported 12 products from danh muc.xlsx, 3 skipped
2026-11-20 08:07:00 [receipt] HV-0012 · 5 dòng · 'Nhà cung cấp X'
2026-11-21 09:00:00 [window] Thống kê
2026-11-21 09:00:01 [cloud] originals: 2 uploaded, 0 left for next time
2026-11-21 09:00:02 [crash] boom at /Users/an/x.py
      File "/Applications/DiBeKho.app/Contents/Frameworks/dibekho/ui/main.py", line 10, in run
not a log line
2026-11-21 09:00:03 [forget] alias 'sơn chống thấm 20kg' 4
2026-11-21 09:00:04 [ask] Xoá hẳn phiếu 078? → no
2026-11-21 09:00:05 [ask] Thay dữ liệu bằng /Volumes/USB/sao-luu/kho cu.sqlite?
2026-11-21 09:00:06 [click] Sửa thông tin khách hàng… (+84 912 345 678)
2026-11-21 09:00:07 [scan] nothing new
"""


def swift_str(s: str) -> str:
    assert "\r" not in s and "\t" not in s
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n") + '"'


def main() -> int:
    # the Swift app embeds the same i18n texts (tools/gen_phase3.py); a difference would change the title check
    strings = (OUT / "Sources/DiBeKhoCore/Generated/Strings.swift").read_text(encoding="utf-8")
    for lang in ("vi", "en", "zh"):
        py = json.loads((SRC / "src/dibekho/i18n" / f"{lang}.json").read_text(encoding="utf-8"))
        start = strings.index(f'"{lang}": #"""\n') + len(f'"{lang}": #"""\n')
        swift = json.loads(strings[start:strings.index('\n"""#', start)])
        if py != swift:
            print(f"i18n/{lang}.json differs from Strings.swift: run tools/gen_phase3.py first")
            return 1
    if "--check" in sys.argv[2:]:
        titles = sorted(logs._app_titles())
        digest = hashlib.sha1("\n".join(titles).encode("utf-8")).hexdigest()
        golden = (OUT / "Tests/DiBeKhoCoreTests/Generated/GoldenLogs.swift").read_text(encoding="utf-8")
        if f"static let titleCount = {len(titles)}\n" not in golden or f"static let titleHash = {swift_str(digest)}\n" not in golden:
            print("The window titles of GoldenLogs.swift are old: run tools/gen_logs.py and commit the golden")
            return 1
        print("gen_logs --check: the texts and window titles are those of the Python app")
        return 0
    # gzip as the Python app writes the cloud backups (gzip.compress: an mtime and an OS byte in the header), so the
    # Swift gunzip is tested on Python's bytes, not only on its own; and a whole backup of a made-up shop
    sample = ("DiBeKho sao lưu thử · " * 300 + "".join(chr(0x4E00 + i) for i in range(400))).encode("utf-8")
    sample_gz = gzip.compress(sample, compresslevel=6, mtime=1_794_389_400)
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "kho.sqlite"
        conn = db.connect(path)
        with db.transaction(conn):
            conn.execute("INSERT INTO customers(name, phone) VALUES ('Khách Mẫu', '0900000001')")
            conn.execute("INSERT INTO scanned_files(hash, rel_path, status) VALUES ('h1', 'phieu-giao-hang/a.xlsx', 'imported')")
        schema = conn.execute("PRAGMA user_version").fetchone()[0]
        conn.close()
        backup_gz = gzip.compress(path.read_bytes(), compresslevel=6, mtime=1_794_389_400)
    days = logs.anonymize(LOG)
    titles = sorted(logs._app_titles())
    digest = hashlib.sha1("\n".join(titles).encode("utf-8")).hexdigest()
    out = [f"// GENERATED by tools/gen_logs.py from the Python app (commit {commit}). Do not edit.\n",
           "enum GoldenLogs {",
           f"    static let log = {swift_str(LOG)}",
           "    /// core/cloud/logs.anonymize(log)",
           "    static let days: [String: String] = ["]
    out += [f"        {swift_str(day)}: {swift_str(text)}," for day, text in sorted(days.items())]
    out += ["    ]",
            "    /// logs._app_titles(): how many and the sha1 of the sorted titles joined by newlines",
            f"    static let titleCount = {len(titles)}",
            f"    static let titleHash = {swift_str(digest)}",
            "    /// gzip.compress(sample) by Python, and the sha256 of the sample",
            f"    static let sampleGz = {swift_str(base64.b64encode(sample_gz).decode())}",
            f"    static let sampleSha256 = {swift_str(hashlib.sha256(sample).hexdigest())}",
            "    /// a cloud backup as the Python app uploads it: kho.sqlite of a made-up shop (one customer, one note read)",
            f"    static let backupGz = {swift_str(base64.b64encode(backup_gz).decode())}",
            f"    static let backupSchema = {schema}",
            "}", ""]
    path = OUT / "Tests/DiBeKhoCoreTests/Generated/GoldenLogs.swift"
    path.write_text("\n".join(out), encoding="utf-8", newline="\n")
    print("written:", path.name, len(days), "days,", len(titles), "titles")
    for day, text in sorted(days.items()):
        print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())

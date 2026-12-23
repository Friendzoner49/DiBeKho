"""Stock issue note (Phiếu xuất kho 出库单): written by the app (and the very same cells by the web page,
webapp/xlsx.js), read back by excel/delivery_note.py like any delivery note.

The user asked for the two notes to be laid out alike so a file can go either way: this is the grid of the shop's
own delivery notes (销售单 PHIẾU GIAO HÀNG) cell for cell - the company lines, the title, the customer block,
STT · Tên hàng · Quy cách · Số lượng · Đơn giá · Thành tiền · Ghi chú, the total in words, the signatures - with
the same widths, heights, fonts and print setup. Only the title says PHIẾU XUẤT KHO.

The company name and address are not in the code (the repository is public): they are the lines the app read
above the title of the shop's latest delivery note (core/deliveries.keep_letterhead, meta 'note_letterhead').

Two hidden columns (not seen, not printed) keep what the app needs to read the file back exactly: H 'Mã hàng' (the
product, so a renamed one still matches: 'SP008|10KG|<name>', trusted only while the row still shows that name and
packing, so a row retyped in Excel to another product is read by its new name) and I 'Lấy từ kho' ('Kho tổng 总仓: 3; Văn phòng Hà Nội 河内办公室: 2'). A customer
note has neither and reads as before. Only plain values, never formulas: the reader opens files with
data_only=True, and a formula saved by a program has no value until Excel opens it.

A note priced in yuan (the ₫ | ¥ switch on ¥ while it is made, user 21/11/2026) keeps its yuan: the two price headers
say CNY, the money cells carry a ¥ format with two decimals and the words end in NHÂN DÂN TỆ, the signs the reader
(excel/delivery_note._currency) takes for a yuan note, so it is recorded with currency CNY.

tests/test_web_issue.py compares this file with the web's cell by cell.
"""

import math
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

import openpyxl
from openpyxl.styles import Alignment, Border, Font, Side
from openpyxl.worksheet.properties import PageSetupProperties

from dibekho.core.text import is_online

TITLE = "出库单 PHIẾU XUẤT KHO"
# a draft order (customer's request 21/11/2026): the same file, nothing recorded; the scan refuses a file with this mark
DRAFT_MARK = "(NHÁP)"
TITLE_DRAFT = "出库单（草稿） PHIẾU XUẤT KHO " + DRAFT_MARK
LABELS = {
    "customer": "客户名称 ( Tên khách hàng ): ",
    "phone": "联系电话 ( Điện thoại liên hệ ): ",
    "code": "订货单号 ( Mã đơn hàng )：",
    "tax_code": "MST 税号： ",
    "email": "email邮箱：",
    "contact": "联系人( Người liên hệ )：",
    "date": "送货日期 ( Ngày giao hàng )：",
    "address": "地址( Địa chỉ):  ",
    "ref_code": "平台订单号 ( Mã đơn trên sàn )： ",  # online orders: stands where MST is
    "platform": "平台 ( Sàn )： ",  # online order of a named company: the marketplace, under the company
}
HEADERS = ["编 号\nSTT", "商 品 全 名\nTên hàng", "规格\nQUY CÁCH ", "数 量\nSố lượng", "单 价\nVND", "金 额\nVND",
           "备 注\nGhi chú", "货号\nMã hàng", "取货地点\nLấy từ kho"]
HEADERS_CNY = HEADERS[:4] + ["单 价\nCNY", "金 额\nCNY"] + HEADERS[6:]
# 2 was written "Văn phòng 办公室" before 25/11/2026 (one office); the reader still takes that as Hà Nội
PLACES = {1: "Kho tổng 总仓", 2: "Văn phòng Hà Nội 河内办公室", 3: "Văn phòng Bắc Ninh 北宁办公室", 4: "Kho sàn TMĐT 电商仓"}
WORDS_LABEL = "总计大写\n (Tổng cộng viết bằng chữ)"
QTY_LABEL = "页小计 \n( Tổng số lượng ):\n"
SIGN_FROM = "送货单位及经手人（盖章）：Người giao hàng"
SIGN_TO = "收货单位及经手人（盖章）：Người nhận hàng"
SHEET = "出库单"
HEADER_ROW = 9  # 8 before 18/11/2026 (no MST / email row); the reader finds the header by its label either way
WIDTHS = [17.0, 62.6640625, 38.33203125, 13.0, 34.6640625, 25.0, 25.83203125, 12.0, 24.0]  # A..I; H, I hidden
HIDDEN = (8, 9)
HEIGHTS = {1: 61.0, 2: 41.0, 3: 9.0, 4: 40.0, 5: 54.0, 6: 54.0, 7: 44.25, 8: 32.0, HEADER_ROW: 54.0}
LINE_HEIGHT, TOTAL_HEIGHT, SIGN_HEIGHT = 152.0, 83.0, 43.75  # the template of 18/11/2026
MONEY = '[$VND]\\ 0'  # no thousands separator in any Excel file (user, 21/11/2026: 6182.98, not 6.182,98)
MONEY_CNY = '[$¥]\\ 0.00'
TNR = "Times New Roman"  # most cells, as the shop's note shows (Chinese falls back to a CJK font)
SONG = "宋体"  # SimSun: the customer, the code, e-mail and date labels, the two total labels (the template's own)

_DIGITS = ["không", "một", "hai", "ba", "bốn", "năm", "sáu", "bảy", "tám", "chín"]
_UNITS = ["", "nghìn", "triệu", "tỷ", "nghìn tỷ", "triệu tỷ"]


@dataclass
class IssueRow:
    code: str
    name_vi: str
    name_zh: str
    spec: str
    qty: float
    places: list[tuple[int, float]] = field(default_factory=list)  # [(location id, qty)], adding up to qty
    unit_price: float | None = None
    amount: float | None = None
    note: str = ""


@dataclass
class IssueHead:
    code: str
    doc_date: date
    customer: str
    phone: str = ""
    contact: str = ""
    address: str = ""
    tax_code: str = ""
    email: str = ""
    letterhead: list[str] = field(default_factory=list)  # company name, address (from the shop's delivery notes)
    currency: str = "VND"  # "CNY": the prices are yuan
    draft: bool = False  # a draft order: the title says NHÁP
    ref_code: str = ""  # online order: its number on the marketplace
    platform: str = ""  # online order: the marketplace, when the customer is the company that bought


def is_draft_title(title: str) -> bool:
    """True for the title of a draft order (TITLE_DRAFT), whatever its spacing."""
    return DRAFT_MARK in (title or "").upper().replace(" )", ")").replace("( ", "(")


@dataclass
class Cell:
    value: object
    font: str = TNR
    size: float = 15
    border: bool | str = False  # True: a box; "bottom": the line under the address row
    align: str = "center"  # horizontal
    wrap: bool = True
    money: bool = False


@dataclass
class Sheet:
    cells: dict = field(default_factory=dict)  # (row, col) -> Cell
    merges: list[str] = field(default_factory=list)
    heights: dict = field(default_factory=dict)
    last_row: int = 0
    money_format: str = MONEY


def product_name(name_vi: str, name_zh: str) -> str:
    """'中文名\\nTên Việt', like the customer's notes (text.split_bilingual_name reads it back)."""
    return f"{name_zh}\n{name_vi}" if name_zh and name_vi else (name_vi or name_zh)


def number_text(value: float) -> str:
    """3 -> '3', 2.5 -> '2.5' (as webapp/xlsx.js numberText)."""
    return str(int(value)) if float(value).is_integer() else repr(float(value))


def places_text(places) -> str:
    return "; ".join(f"{PLACES[loc]}: {number_text(qty)}" for loc, qty in places if qty)


def _three(n: int, full: bool) -> list[str]:
    hundreds, tens, units = n // 100, n // 10 % 10, n % 10
    words = []
    if full or hundreds:
        words += [_DIGITS[hundreds], "trăm"]
    if tens == 0:
        if units and (full or hundreds):
            words.append("linh")
    elif tens == 1:
        words.append("mười")
    else:
        words += [_DIGITS[tens], "mươi"]
    if units:
        words.append("mốt" if units == 1 and tens >= 2 else "lăm" if units == 5 and tens >= 1 else _DIGITS[units])
    return words


def _number_words(n: int) -> str:
    """2376000 -> 'HAI TRIỆU BA TRĂM BẢY MƯƠI SÁU NGHÌN' (n >= 0)."""
    if n == 0:
        return "KHÔNG"
    groups = []
    while True:
        groups.append(n % 1000)
        n //= 1000
        if not n:
            break
    words: list[str] = []
    for i in range(len(groups) - 1, -1, -1):
        if groups[i] == 0 and (words or i):
            continue
        words += _three(groups[i], bool(words))
        if _UNITS[i]:
            words.append(_UNITS[i])
    return " ".join(words).upper()


def vnd_words(amount: float) -> str:
    """2376000 -> 'HAI TRIỆU BA TRĂM BẢY MƯƠI SÁU NGHÌN VIỆT NAM ĐỒNG', as the shop writes it (webapp/xlsx.js vndWords)."""
    n = int(math.floor(amount + 0.5))
    if n < 0:
        return ""
    return _number_words(n) + " VIỆT NAM ĐỒNG"


def cny_words(amount: float) -> str:
    """1250.5 -> 'MỘT NGHÌN HAI TRĂM NĂM MƯƠI NHÂN DÂN TỆ NĂM MƯƠI XU' (1 ¥ = 100 xu; webapp/xlsx.js cnyWords)."""
    cents = int(math.floor(amount * 100 + 0.5))
    if cents < 0:
        return ""
    whole, fen = divmod(cents, 100)
    return _number_words(whole) + " NHÂN DÂN TỆ" + (f" {_number_words(fen)} XU" if fen else "")


def _wrapped_lines(text: str, width: float, size: float) -> int:
    """About how many lines a wrapped cell takes (Excel does not grow a row a program wrote)."""
    per_line = max(1.0, width * 11 / size * 0.72)  # bold Times New Roman runs wider than Excel's width unit
    total = 0
    for part in str(text).split("\n"):
        units = sum(2 if ord(ch) > 0x2E7F else 1 for ch in part)
        total += max(1, math.ceil(units / per_line))
    return total


def issue_sheet(head: IssueHead, rows: list[IssueRow]) -> Sheet:
    """The cells of the note. webapp/xlsx.js issueSheet builds the same ones."""
    cny = head.currency == "CNY"
    sh = Sheet(heights=dict(HEIGHTS), money_format=MONEY_CNY if cny else MONEY)

    def put(r, c, value, **style):
        sh.cells[(r, c)] = Cell(value, **style)

    letter = (head.letterhead + ["", ""])[:2]
    put(1, 1, letter[0] or None, size=20)
    put(2, 1, letter[1] or None, size=20)
    put(4, 1, TITLE_DRAFT if head.draft else TITLE, size=24)
    # the customer block cell for cell as the template of 18/11/2026: fonts, wrapping, merges (row 6 is not merged)
    put(5, 1, LABELS["customer"] + " " + head.customer, font=SONG, size=20, align="left")
    put(5, 3, LABELS["phone"] + head.phone, size=14, align="left", wrap=False)
    put(5, 6, LABELS["code"] + head.code, font=SONG, size=14, align="left")
    extra = LABELS["ref_code"] + head.ref_code if is_online(head.code) else LABELS["tax_code"] + head.tax_code
    put(6, 3, extra, size=14, align="left", wrap=False)
    put(6, 6, LABELS["email"] + head.email, font=SONG, size=14, align="left")
    put(7, 3, LABELS["contact"] + head.contact, size=14, align="left", wrap=False)
    put(7, 6, LABELS["date"] + head.doc_date.strftime("%d-%m-%Y"), font=SONG, size=14, align="left", wrap=False)
    put(8, 1, LABELS["address"] + head.address, size=14, align="left", border="bottom")
    for c in range(2, 8):
        put(8, c, None, size=14, align="left", border="bottom")
    if head.platform:
        put(7, 1, LABELS["platform"] + head.platform, font=SONG, size=14, align="left")
    sh.merges += ["A1:G1", "A2:G2", "A3:G3", "A4:G4", *(["A5:B6", "A7:B7"] if head.platform else ["A5:B7"]), "C5:E5", "F5:G5", "C7:E7", "F7:G7", "A8:E8"]
    for c, text in enumerate(HEADERS_CNY if cny else HEADERS, start=1):
        put(HEADER_ROW, c, text, border=c <= 7)
    r = HEADER_ROW
    qty_total, money_total, priced = 0.0, 0.0, False
    for i, ln in enumerate(rows, start=1):
        r = HEADER_ROW + i
        name = product_name(ln.name_vi, ln.name_zh)
        put(r, 1, i, border=True)
        put(r, 2, name, border=True)
        put(r, 3, ln.spec or None, size=18, border=True)
        put(r, 4, ln.qty, size=18, border=True)
        put(r, 5, ln.unit_price, size=18, border=True, money=True, wrap=False)
        put(r, 6, ln.amount, size=18, border=True, money=True, wrap=False)
        put(r, 7, ln.note or None, border=True)
        put(r, 8, f"{ln.code}|{ln.spec}|{name}", size=11, wrap=False)  # the code, trusted while the row is unchanged
        put(r, 9, places_text(ln.places) or None, size=11, wrap=False)
        lines = max(_wrapped_lines(name, WIDTHS[1], 15), _wrapped_lines(ln.note, WIDTHS[6], 15),
                    _wrapped_lines(ln.spec, WIDTHS[2], 18))
        sh.heights[r] = max(LINE_HEIGHT, 20.0 * lines + 8)
        qty_total += ln.qty
        if ln.amount is not None:
            money_total += ln.amount
            priced = True
    r += 1
    put(r, 1, WORDS_LABEL, font=SONG, border=True)
    put(r, 2, (cny_words(money_total) if cny else vnd_words(money_total)) if priced else None, border=True)
    put(r, 3, None, border=True)
    put(r, 4, QTY_LABEL + number_text(qty_total), font=SONG, border=True)
    put(r, 5, None, border=True)
    put(r, 6, money_total if priced else None, size=18, border=True, money=True, wrap=False)
    put(r, 7, None, border=True)
    sh.merges.append(f"B{r}:C{r}")
    sh.heights[r] = TOTAL_HEIGHT
    r += 1
    put(r, 1, SIGN_FROM, size=14, align="left", wrap=False)
    put(r, 4, SIGN_TO, size=14, align="left", wrap=False)
    sh.merges.append(f"A{r}:C{r}")
    sh.heights[r] = SIGN_HEIGHT
    sh.last_row = r
    return sh


def write_issue_note(path: Path, head: IssueHead, rows: list[IssueRow]) -> Path:
    sh = issue_sheet(head, rows)
    wb = openpyxl.Workbook()
    wb.properties.creator = ""
    wb.properties.lastModifiedBy = ""
    ws = wb.active
    ws.title = SHEET
    thin = Side(style="thin")
    box = Border(left=thin, right=thin, top=thin, bottom=thin)
    under = Border(bottom=thin)
    for (r, c), cell in sorted(sh.cells.items()):
        x = ws.cell(row=r, column=c, value=cell.value)
        x.font = Font(name=cell.font, size=cell.size, bold=True)
        x.alignment = Alignment(horizontal=cell.align, vertical="center", wrap_text=cell.wrap or None,
                                shrink_to_fit=cell.money or None)  # a big amount shrinks, never shows ####
        if cell.border:
            x.border = under if cell.border == "bottom" else box
        if cell.money:
            x.number_format = sh.money_format
    for m in sh.merges:
        ws.merge_cells(m)
    for r, height in sh.heights.items():
        ws.row_dimensions[r].height = height
    for i, width in enumerate(WIDTHS):
        letter = "ABCDEFGHI"[i]
        ws.column_dimensions[letter].width = width
        if i + 1 in HIDDEN:
            ws.column_dimensions[letter].hidden = True
    ws.page_setup.orientation = "landscape"
    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.page_setup.scale = 67
    ws.sheet_properties.pageSetUpPr = PageSetupProperties(fitToPage=False)
    ws.page_margins.left = ws.page_margins.right = 0.0
    ws.page_margins.top, ws.page_margins.bottom = 0.393700787401575, 0.0
    ws.print_options.horizontalCentered = True
    ws.print_area = f"A1:G{sh.last_row}"
    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)
    from dibekho.excel.receipt import _plain_app_properties

    _plain_app_properties(path)
    return path

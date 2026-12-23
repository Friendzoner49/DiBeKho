"""Excel exports: period statistics (Thống kê) and one customer's purchases with prices (Chi tiết khách).

Money columns are the selling prices read from the delivery notes (no purchase price, no profit).
"""

from datetime import date, datetime
from pathlib import Path

import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from dibekho.core import queries, stats
from dibekho.core.stock import LOCATION_CODES
from dibekho.i18n import t

SHEETS = ("summary", "details", "customers", "top")
_HEAD_FILL = PatternFill("solid", fgColor="DDEBF7")
_ORDER_FILL = PatternFill("solid", fgColor="F2F2F2")
_BOLD = Font(bold=True)
MONEY = "0"  # no thousands separator in any Excel file (user, 21/11/2026: 6182.98, not 6.182,98)


def _place(location_id) -> str:
    return t(f"loc.{LOCATION_CODES[location_id]}") if location_id in LOCATION_CODES else ""


MONEY_CNY = '"¥"0.00'  # an amount of a note priced in yuan (documents.currency = 'CNY')


def _dong(value) -> str:
    """'120000000': no thousands separator in the files (as MONEY)"""
    return str(round(value or 0))


def _both(vnd, cny=None, approx=None) -> str:
    """'120000000', or with notes in yuan '120000000 ₫ + ¥4800.5 (≈ 137280000 ₫)': the two currencies are never
    one number (user, 15/11/2026); the bracket is the yuan as dong at the rates kept with those notes. The files do
    not follow the ₫ | ¥ switch of the screen."""
    if not cny:
        return _dong(vnd)
    yuan = "¥" + f"{round(cny, 2):.2f}".rstrip("0").rstrip(".")
    about = f" (≈ {_dong((vnd or 0) + approx)} ₫)" if approx else ""
    return (f"{_dong(vnd)} ₫ + {yuan}" if vnd else yuan) + about


def _back(returned, returned_cny=None) -> str:
    """' · đã trừ hàng khách trả lại: …' when something came back in the period."""
    return t("money.returned", returned=_both(returned, returned_cny)) if returned or returned_cny else ""


def _money_line(m: stats.Money) -> str:
    total = _both(m.total, m.total_cny, m.approx)
    if m.fees is None:
        return t("stats.money_goods", goods=total, orders=m.orders) + _back(m.returned, m.returned_cny)
    return t("stats.money", total=total, goods=_both(m.goods, m.goods_cny), fees=_both(m.fees, m.fees_cny),
             orders=m.orders) + _back(m.returned, m.returned_cny)


def export(path: Path, conn, start: date, end: date, filters: stats.Filters, by: str,
           sheets: set[str], period_label: str, scope_label: str) -> Path:
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    info = [
        t("report.period", period=period_label),
        t("report.scope", scope=scope_label),
        _money_line(stats.money(conn, start, end, filters)),
        t("report.exported_at", at=datetime.now().strftime("%d/%m/%Y %H:%M")),
    ]
    if "summary" in sheets:
        _summary(wb, conn, start, end, filters, by, info)
    if "details" in sheets:
        _details(wb, conn, start, end, filters, info)
    if "customers" in sheets:
        _customers(wb, conn, start, end, filters, info)
    if "top" in sheets:
        _top(wb, conn, start, end, filters, info)
    if not wb.worksheets:
        raise ValueError("no sheet selected")
    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)
    return path


def _sheet(wb, title: str, info: list[str], headers: list[str]):
    ws = wb.create_sheet(title[:31])
    for i, line in enumerate(info, start=1):
        ws.cell(row=i, column=1, value=line).font = Font(italic=True, color="555555")
    header_row = len(info) + 2
    for col, text in enumerate(headers, start=1):
        c = ws.cell(row=header_row, column=col, value=text)
        c.font, c.fill = _BOLD, _HEAD_FILL
        c.alignment = Alignment(wrap_text=True, vertical="center", horizontal="center")
    ws.freeze_panes = ws.cell(row=header_row + 1, column=3)
    return ws, header_row + 1


def _widths(ws, widths: list[int]) -> None:
    for i, w in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(i)].width = w


def _write(ws, r: int, values: list, money_cols=(), date_cols=(), cny_cols=()) -> None:
    for col, v in enumerate(values, start=1):
        cell = ws.cell(row=r, column=col, value=v)
        if col in cny_cols:
            cell.number_format = MONEY_CNY
        elif col in money_cols:
            cell.number_format = MONEY
        elif col in date_cols:
            cell.number_format = "DD/MM/YYYY"


def _summary(wb, conn, start, end, filters, by, info):
    rows = stats.summary(conn, start, end, filters, by)
    labels = [b.label for b in stats.buckets(start, end, by)] if by != "none" else []
    customer_filtered = bool(filters.customer_ids)
    headers = [t("col.code"), t("col.product"), t("col.name_zh"), t("col.spec"), t("col.variant"), t("col.unit"),
               t("col.category")]
    if not customer_filtered:
        headers.append(t("col.opening"))
    headers += [t("col.in"), t("col.out"), t("col.adjust")]
    if not customer_filtered:
        headers.append(t("col.closing"))
    yuan = any(row.revenue_cny for row in rows)  # notes priced in yuan: their revenue in a column of its own
    headers += [t("col.revenue")] + ([t("col.revenue_cny")] if yuan else []) + [t("col.stock_note")]
    money_col = len(headers) - 1 - yuan
    for label in labels:
        headers += [f"{t('col.in')} {label}", f"{t('col.out')} {label}"]
    ws, r = _sheet(wb, t("sheet.summary"), info, headers)
    for row in rows:
        values = [row.code, row.name_vi, row.name_zh, row.spec, row.variant, row.unit, row.category]
        if not customer_filtered:
            values.append(row.opening)
        values += [row.qty_in, row.qty_out, row.adjust]
        if not customer_filtered:
            values.append(row.closing)
        values += [row.revenue] + ([row.revenue_cny] if yuan else []) + [row.stock_note or None]
        for label in labels:
            qin, qout = row.per_bucket.get(label, (0, 0))
            values += [qin or None, qout or None]
        _write(ws, r, values, money_cols=(money_col,), cny_cols=(money_col + 1,) if yuan else ())
        r += 1
    _widths(ws, [9, 45, 20, 16, 14, 8, 14] + [11] * (money_col - 8) + [14] * (1 + yuan) + [36]
            + [11] * (len(headers) - money_col - 1 - yuan))


def _details(wb, conn, start, end, filters, info):
    kinds = {
        "delivery_out": t("kind.delivery"), "delivery_reverse": t("kind.delivery_cancel"),
        "receipt_in": t("kind.receipt"), "receipt_reverse": t("kind.receipt_cancel"),
        "count_adjust": t("kind.count"), "count_reverse": t("kind.count_cancel"),
        "transfer_out": t("move.transfer_out"), "transfer_in": t("move.transfer_in"),
        "transfer_reverse": t("move.transfer_reverse"),
        "trial_out": t("move.trial_out"), "trial_reverse": t("move.trial_reverse"),
    }
    headers = [t("col.date"), t("col.kind"), t("col.doc_code"), t("col.customer"), t("col.place"), t("col.code"),
               t("col.product"), t("col.name_zh"), t("col.spec"), t("col.variant"), t("col.unit"), t("col.qty_change"),
               t("col.unit_price"), t("col.amount"), t("col.note")]
    ws, r = _sheet(wb, t("sheet.details"), info, headers)
    header_row = r - 1
    for m in stats.detail_lines(conn, start, end, filters):
        kind = kinds.get(m["kind"], m["kind"])
        if m["receipt_source"] in ("return", "online_return") and m["kind"] in ("receipt_in", "receipt_reverse"):
            kind += " · " + t(f"receipt_form.source_short_{m['receipt_source']}")
        values = [date.fromisoformat(m["occurred_on"]), kind, m["code"], m["customer_name"], _place(m["location_id"]),
                  m["product_code"], m["name_vi"], m["name_zh"], m["spec"], m["variant"], m["unit"], m["qty"],
                  m["unit_price"], m["amount"], m["note"]]
        yuan = m["currency"] == "CNY"  # the price cells of a note in yuan show ¥
        if yuan and m["unit_price"] is not None:
            values.append("CNY")
            ws.cell(row=header_row, column=16, value=t("report.currency")).font = _BOLD
        _write(ws, r, values, money_cols=(13, 14), date_cols=(1,), cny_cols=(13, 14) if yuan else ())
        r += 1
    _widths(ws, [11, 16, 10, 30, 12, 9, 40, 20, 16, 14, 8, 10, 12, 14, 30, 10])


def _customers(wb, conn, start, end, filters, info):
    headers = [t("col.customer"), t("col.code"), t("col.product"), t("col.name_zh"), t("col.spec"), t("col.variant"),
               t("col.unit"), t("col.total_qty"), t("col.revenue"), t("col.times"), t("col.last_date")]
    rows = stats.customer_product(conn, start, end, filters)
    yuan = any(row["revenue_cny"] for row in rows)
    ws, r = _sheet(wb, t("sheet.customers"), info, headers + ([t("col.revenue_cny")] if yuan else []))
    for row in rows:
        values = [row["customer_name"], row["code"], row["name_vi"], row["name_zh"], row["spec"], row["variant"],
                  row["unit"], row["total_qty"], row["revenue"], row["times"], date.fromisoformat(row["last_date"])]
        _write(ws, r, values + ([row["revenue_cny"]] if yuan else []), money_cols=(9,), date_cols=(11,), cny_cols=(12,))
        r += 1
    _widths(ws, [32, 9, 40, 20, 16, 14, 8, 12, 14, 10, 12, 14])


def _top(wb, conn, start, end, filters, info):
    headers = [t("col.rank"), t("col.code"), t("col.product"), t("col.name_zh"), t("col.spec"), t("col.variant"),
               t("col.unit"), t("col.out"), t("col.revenue")]
    rows = stats.top_out(conn, start, end, filters, limit=50)
    yuan = any(row.revenue_cny for row in rows)
    ws, r = _sheet(wb, t("sheet.top"), info, headers + ([t("col.revenue_cny")] if yuan else []))
    for i, row in enumerate(rows, start=1):
        _write(ws, r, [i, row.code, row.name_vi, row.name_zh, row.spec, row.variant, row.unit, row.qty_out,
                       row.revenue] + ([row.revenue_cny] if yuan else []), money_cols=(9,), cny_cols=(10,))
        r += 1
    _widths(ws, [6, 9, 45, 20, 16, 14, 8, 12, 14, 14])


# ---- one customer ---------------------------------------------------------------------------------------------

def export_customer(path: Path, conn, customer_id: int, start: date | None, end: date | None,
                    period_label: str) -> Path:
    """What one customer bought and at what price, in a period (the customer window with its date filter):
    sheet 1 every order with its lines, fees and total; sheet 2 the products with quantity, revenue and
    price range."""
    c = queries.customer(conn, customer_id)
    money = queries.customer_money(conn, customer_id, start, end)
    yuan = money["cny"]
    info = [
        t("report.customer", name=c["name"], phone=c["phone"] or "—"),
        t("report.period", period=period_label),
        t("cust.money_value", total=_both(money["total"], yuan["total"], money["approx"]), orders=money["orders"],
          goods=_both(money["goods"], yuan["goods"]), fees=_both(money["fees"], yuan["fees"]))
        + _back(money["returned"], yuan["returned"]),
        t("report.exported_at", at=datetime.now().strftime("%d/%m/%Y %H:%M")),
    ]
    wb = openpyxl.Workbook()
    wb.remove(wb.active)

    headers = [t("col.date"), t("col.doc_code"), t("col.code"), t("col.product"), t("col.name_zh"), t("col.spec"),
               t("col.variant"), t("col.qty"), t("col.unit"), t("col.unit_price"), t("col.amount"), t("col.note")]
    ws, r = _sheet(wb, t("sheet.customer_orders"), info, headers)
    lines: dict[int, list] = {}
    for ln in queries.customer_lines(conn, customer_id, start, end):
        lines.setdefault(ln["document_id"], []).append(ln)
    for d in reversed(queries.documents(conn, "delivery", start, end, customer_id=customer_id, online=False)):  # oldest first
        day = date.fromisoformat(d["doc_date"])
        cny = (10, 11) if d["currency"] == "CNY" else ()  # an order priced in yuan: its price cells show ¥
        for ln in lines.get(d["id"], []):
            _write(ws, r, [day, d["code"], ln["product_code"], ln["name_vi"], ln["name_zh"], ln["spec"], ln["variant"],
                           ln["qty"], ln["unit"], ln["unit_price"], ln["amount"], ln["note"]],
                   money_cols=(10, 11), date_cols=(1,), cny_cols=cny)
            r += 1
        _write(ws, r, [day, d["code"], None, t("report.order_total"), None, None, None, d["total_qty"], None, None,
                       d["goods_amount"]], money_cols=(11,), date_cols=(1,), cny_cols=cny)
        for col in range(1, len(headers) + 1):
            ws.cell(row=r, column=col).font = _BOLD
            ws.cell(row=r, column=col).fill = _ORDER_FILL
        r += 1
        if d["fee_amount"]:  # apart, not in the revenue
            _write(ws, r, [day, d["code"], None, t("cust.fees"), None, None, None, None, None, None, d["fee_amount"]],
                   money_cols=(11,), date_cols=(1,), cny_cols=cny)
            for col in range(1, len(headers) + 1):
                ws.cell(row=r, column=col).font = Font(italic=True, color="777777")
            r += 1
    _widths(ws, [11, 9, 9, 40, 20, 16, 14, 8, 8, 13, 15, 30])

    headers = [t("col.code"), t("col.product"), t("col.name_zh"), t("col.spec"), t("col.variant"), t("col.total_qty"),
               t("col.unit"), t("col.revenue"), t("report.price_low"), t("report.price_high"), t("col.times"),
               t("col.last_date")]
    prods = queries.customer_products(conn, customer_id, start, end)
    extra = [t("col.revenue_cny"), t("report.price_low") + " (¥)", t("report.price_high") + " (¥)"] \
        if any(p["min_price_cny"] is not None for p in prods) else []  # bought in yuan too: those amounts apart
    ws, r = _sheet(wb, t("sheet.customer_products"), info, headers + extra)
    for p in prods:
        _write(ws, r, [p["code"], p["name_vi"], p["name_zh"], p["spec"], p["variant"], p["total_qty"], p["unit"],
                       p["revenue"], p["min_price"], p["max_price"], p["times"], date.fromisoformat(p["last_date"])]
               + ([p["revenue_cny"], p["min_price_cny"], p["max_price_cny"]] if extra else []),
               money_cols=(8, 9, 10), date_cols=(12,), cny_cols=(13, 14, 15))
        r += 1
    _widths(ws, [9, 40, 20, 16, 14, 10, 8, 15, 13, 13, 9, 12, 14, 13, 13])

    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)
    return path

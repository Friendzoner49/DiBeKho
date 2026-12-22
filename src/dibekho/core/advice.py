"""Two small helps worked out from the sales of the last 90 days (user, 30/11/2026); nothing is stored:
- frequent(): the products offered first in the product window;
- to_order(): the goods that will run out before the next ones come in, shown in small letters on Hàng về.
webapp/advice.js follows the same rules."""

import math
from dataclasses import dataclass
from datetime import date, timedelta

from dibekho.core.queries import RETURNED

DAYS = 90
FREQUENT = 10
MIN_DAYS = 30  # a product sold for less than this: its speed is still taken over 30 days
COVER_DAYS = 90  # goods come in once or twice a quarter: enough for this long


def _since(today: date) -> str:
    return (today - timedelta(days=DAYS - 1)).isoformat()


def frequent(conn, customer_name: str = "", today: date | None = None) -> list[int]:
    """At most FREQUENT products in use: this customer's first (when named), then the whole shop's; each by the number
    of orders in the last 90 days, then by code."""
    today = today or date.today()

    def most(name: str = "") -> list[int]:
        return [r[0] for r in conn.execute(
            "SELECT p.id FROM document_lines l JOIN documents d ON d.id = l.document_id "
            "JOIN products p ON p.id = l.product_id LEFT JOIN customers c ON c.id = d.customer_id "
            "WHERE d.kind = 'delivery' AND d.status = 'active' AND p.active = 1 AND d.doc_date BETWEEN ? AND ? "
            + ("AND c.name = ? " if name else "")
            + "GROUP BY p.id ORDER BY COUNT(DISTINCT d.id) DESC, LENGTH(p.code), p.code LIMIT ?",
            [_since(today), today.isoformat(), *([name] if name else []), FREQUENT])]

    own = most(customer_name) if customer_name else []
    return (own + [p for p in most() if p not in own])[:FREQUENT]


@dataclass
class OrderTip:
    product_id: int
    stock: float
    sold: float  # in the last 90 days, less what customers sent back
    days_left: int  # how many days the stock lasts at that speed (0: none left)
    quantity: int  # to order, so that it lasts COVER_DAYS


def to_order(conn, today: date | None = None) -> list[OrderTip]:
    """Products in use whose stock does not last COVER_DAYS at the speed they sell, the soonest to run out first (then
    the biggest quantity, then by code). Sales less returns; trial use and stock counts are no sales."""
    today = today or date.today()
    end = today.isoformat()
    tips = []
    for r in conn.execute(
            f"""
            SELECT p.id, p.code,
                   (SELECT COALESCE(SUM(m.qty), 0) FROM stock_movements m WHERE m.product_id = p.id) AS stock,
                   SUM(CASE WHEN d.doc_date >= ? THEN CASE WHEN d.kind = 'delivery' THEN l.qty ELSE -l.qty END END) AS sold,
                   MIN(CASE WHEN d.kind = 'delivery' THEN d.doc_date END) AS first_out
            FROM document_lines l JOIN documents d ON d.id = l.document_id JOIN products p ON p.id = l.product_id
            WHERE (d.kind = 'delivery' OR {RETURNED}) AND d.status = 'active' AND p.active = 1 AND d.doc_date <= ?
            GROUP BY p.id
            """, (_since(today), end)).fetchall():
        if (r["sold"] or 0) <= 0 or not r["first_out"]:
            continue
        days = min(DAYS, max(MIN_DAYS, (today - date.fromisoformat(r["first_out"])).days + 1))
        speed = r["sold"] / days
        need = math.ceil(round(speed * COVER_DAYS - r["stock"], 6))
        if need > 0:
            left = int(math.floor(round(max(r["stock"], 0) / speed, 6)))
            tips.append(((left, -need, len(r["code"]), r["code"]),
                         OrderTip(r["id"], r["stock"], r["sold"], left, need)))
    return [tip for _, tip in sorted(tips, key=lambda x: x[0])]

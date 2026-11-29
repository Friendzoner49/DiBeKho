"""'Xem giá nhập bằng: ₫ | ¥ | $' on Hàng về and Tồn kho (the owner, 29/11/2026): only the import prices and the
values worked out from them, at today's rate. The ₫ | ¥ switch at the bottom left (sales) is something else.

The rate is the one of that switch (core/fx.Display.rate, fetched by ui/currency_switch); this one asks for it when
it has none, an old one, or one without dollars. The import prices are the owner's: staff see neither."""

from time import monotonic

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QButtonGroup, QHBoxLayout, QLabel, QPushButton, QWidget

from dibekho import i18n
from dibekho.core import costs, fx
from dibekho.core.cloud import approval
from dibekho.core.text import fmt_money
from dibekho.i18n import t
from dibekho.ui.common import SortItem

SIGNS = {"VND": "₫", "CNY": "¥", "USD": "$"}


def shown(ctx) -> bool:
    return approval.is_owner(ctx.cfg)


def view(ctx) -> str:
    value = getattr(ctx.cfg, "cost_view", "VND")
    return value if value in costs.CURRENCIES else "VND"


def text(ctx, sums: dict) -> str:
    return fx.cost_text(sums, view(ctx), fx.Display.rate, i18n.language())


def item(ctx, value: float | None, currency: str) -> SortItem:
    """A cell: an import price or an amount of it; '—' when unknown."""
    sums = {} if value is None else {currency: value}
    key = None
    if value is not None:
        in_view = fx.converted(sums, view(ctx), fx.Display.rate)
        key = value if in_view is None else in_view
    cell = SortItem(text(ctx, sums), key)
    cell.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
    return cell


def total_text(ctx, key: str, money: costs.Money, unpriced: str = "cost.unpriced") -> str:
    out = t(key, total=text(ctx, money.sums))
    if money.unpriced:
        out += " · " + t(unpriced, count=money.unpriced)
    return out


class CostSwitch(QWidget):
    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        self.caption = QLabel(t("cost.view") + " ")
        row.addWidget(self.caption)
        self.group = QButtonGroup(self)
        self.buttons = {}
        for currency in costs.CURRENCIES:
            b = QPushButton(SIGNS[currency])
            b.setCheckable(True)
            b.setToolTip(t(f"cost.currency_{currency.lower()}"))
            b.setMinimumWidth(48)
            b.setAutoDefault(False)
            b.setStyleSheet("QPushButton:checked { background: palette(highlight); color: palette(highlighted-text); font-weight: bold; }")
            b.clicked.connect(lambda _=False, c=currency: self.choose(c))
            self.group.addButton(b)
            self.buttons[currency] = b
            row.addWidget(b)
        self.rate = QLabel()
        self.rate.setStyleSheet("color: palette(placeholder-text);")
        row.addSpacing(10)
        row.addWidget(self.rate)
        row.addStretch()

    def hide_buttons(self) -> None:
        """A detail window: the rate only; the currency is the one chosen on the page behind it."""
        for w in (self.caption, *self.buttons.values()):
            w.hide()

    def choose(self, currency: str) -> None:
        self.ctx.cfg.cost_view = currency
        try:
            self.ctx.cfg.save()
        except OSError:
            pass  # only a preference
        self.ctx.notify()

    def sync(self, used: set) -> None:
        """Show the choice and the rate. used: the currencies of the prices on screen (a rate is asked for only when
        something has to be converted)."""
        self.setVisible(shown(self.ctx))
        if not shown(self.ctx):
            return
        chosen = view(self.ctx)
        self.buttons[chosen].setChecked(True)
        rate = fx.Display.rate
        needed = (used | {chosen}) if used - {chosen} else set()
        if needed - {"VND"}:
            self.ctx.cost_rate_wanted = True  # the window keeps it fresh from now on
            missing = rate is None or any(rate.vnd_per(c) is None for c in needed)
            # once a minute at most: the answer redraws the screen, which comes back here
            if ((missing or not fx.is_fresh(rate)) and self.ctx.ask_rate is not None
                    and monotonic() - self.ctx.rate_asked_at > 60):
                self.ctx.rate_asked_at = monotonic()
                self.ctx.ask_rate()
        parts = []
        if rate is not None:
            for currency in ("USD", "CNY"):
                if currency in needed and rate.vnd_per(currency):
                    parts.append(f"1 {SIGNS[currency]} = {fmt_money(round(rate.vnd_per(currency)))} ₫")
        if parts:
            parts.append(t("cost.rate_time", when=rate.updated.strftime("%H:%M %d/%m")))
        elif needed and (rate is None or any(rate.vnd_per(c) is None for c in needed)):
            parts.append(t("cost.no_rate"))
        self.rate.setText(" · ".join(parts))

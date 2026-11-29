"""CNY ⇄ VND, for the ₫ | ¥ switch at the bottom left (user's request, 14/11/2026: the market rate).

The rate comes from FXRatesAPI (no key, the market rate of the minute; user 15/11/2026: the once-a-day rate "does
not work in real time"); when it does not answer, from the free ExchangeRate-API endpoint (once a day). Both ask to
be named next to the rate. It is kept in fx.json next to config.json, so the switch still works offline with the
last rate, which then shows its time. Nothing about the user or the data is sent: one plain GET.
"""

import json
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from dibekho.core import net, workspace

URL = "https://api.fxratesapi.com/latest?base=CNY&currencies=VND,USD"  # USD: for the import prices only
SOURCE = "FXRatesAPI"
DAILY_URL = "https://open.er-api.com/v6/latest/CNY"  # the fallback: one rate a day
DAILY_SOURCE = "ExchangeRate-API"
TIMEOUT = 8  # seconds; the window shows the cached rate meanwhile
FILE = "fx.json"
FRESH_SECONDS = 600  # the rate on screen is asked again when older than this (the switch, every 10 minutes)


@dataclass
class Rate:
    vnd_per_cny: float
    updated: datetime  # when the provider computed it (local time)
    fetched: datetime  # when this computer got it
    source: str = SOURCE
    usd_per_cny: float | None = None  # None: a rate kept by a version before the import prices

    def vnd_per(self, currency: str) -> float | None:
        """Dong for one unit of 'VND', 'CNY' or 'USD'; None when this rate does not say."""
        if currency == "VND":
            return 1.0
        if currency == "CNY":
            return self.vnd_per_cny
        return self.vnd_per_cny / self.usd_per_cny if self.usd_per_cny else None

    def to_vnd(self, cny: float) -> float:
        return cny * self.vnd_per_cny

    def to_cny(self, vnd: float) -> float:
        return vnd / self.vnd_per_cny


def _path() -> Path:
    return workspace.config_dir() / FILE  # through the module: tests point it at a temporary folder


def parse(data: dict, fetched: datetime | None = None) -> Rate:
    """A provider's JSON -> Rate: FXRatesAPI ({"success": true, "base": "CNY", "timestamp": ...}) or ExchangeRate-API
    ({"result": "success", "base_code": "CNY", "time_last_update_unix": ...}). Raises ValueError when it is not a
    usable answer."""
    if not isinstance(data, dict):
        raise ValueError("Trang tỷ giá trả lời không đúng.")
    if data.get("success") is True and data.get("base") == "CNY":
        stamp, source = data.get("timestamp"), SOURCE
    elif data.get("result") == "success" and data.get("base_code") == "CNY":
        stamp, source = data.get("time_last_update_unix"), DAILY_SOURCE
    else:
        raise ValueError("Trang tỷ giá trả lời không đúng.")
    rates = data.get("rates")
    vnd = rates.get("VND") if isinstance(rates, dict) else None
    if isinstance(vnd, bool) or not isinstance(vnd, (int, float)) or not vnd > 0:
        raise ValueError("Trang tỷ giá không có tỷ giá VND.")
    try:
        updated = datetime.fromtimestamp(int(stamp or 0), timezone.utc).astimezone()
    except (TypeError, ValueError, OverflowError, OSError) as exc:
        raise ValueError("Trang tỷ giá trả lời không đúng.") from exc
    return Rate(float(vnd), updated.replace(tzinfo=None), fetched or datetime.now(), source, _positive(rates.get("USD")))


def _positive(value) -> float | None:
    return float(value) if not isinstance(value, bool) and isinstance(value, (int, float)) and value > 0 else None


def _get(url: str, timeout: float) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": "DiBeKho", "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout, context=net.ssl_context()) as resp:
        return json.loads(resp.read().decode("utf-8"))


def fetch(timeout: float = TIMEOUT, get=_get) -> Rate:
    """Ask the provider of the minute's rate, then the once-a-day one (network); the rate got is cached.
    Raises OSError/ValueError when neither answers."""
    try:
        rate = parse(get(URL, timeout))
    except (OSError, ValueError):
        rate = parse(get(DAILY_URL, timeout))
    save(rate)
    return rate


def known() -> Rate | None:
    """The rate to keep with a note priced in yuan when it is read (documents.fx_rate): the one the ₫ | ¥ switch got,
    else the last one kept on this computer. Never the network: notes are read inside a transaction on the screen's
    thread (the switch asks for a new rate in the background; deliveries.fill_rates gives it to the notes after)."""
    return Display.rate or cached()


def save(rate: Rate) -> None:
    try:
        path = _path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"vnd_per_cny": rate.vnd_per_cny, "updated": rate.updated.isoformat(),
                                    "fetched": rate.fetched.isoformat(), "source": rate.source,
                                    "usd_per_cny": rate.usd_per_cny}), encoding="utf-8")
    except OSError:
        pass  # only a cache


def cached() -> Rate | None:
    try:
        data = json.loads(_path().read_text(encoding="utf-8"))
        return Rate(float(data["vnd_per_cny"]), datetime.fromisoformat(data["updated"]),
                    datetime.fromisoformat(data["fetched"]), str(data.get("source") or DAILY_SOURCE),
                    _positive(data.get("usd_per_cny")))
    except (OSError, ValueError, KeyError, TypeError):
        return None


class Display:
    """What the screens show money in (the ₫ / ¥ switch at the bottom left, user's request 14/11/2026: every amount
    of the app in yuan at today's rate). The data and every file stay in VND; only the text on screen changes."""

    currency = "vnd"  # "vnd" | "cny"
    rate: Rate | None = None

    @classmethod
    def in_cny(cls) -> bool:
        return cls.currency == "cny" and cls.rate is not None


def show_money(value, lang: str = "vi") -> str:
    """An amount (VND in the data) as the screens show it: '1.188.000' in dong, '¥308,88' in yuan at the chosen
    rate (two decimals at most; Vietnamese writes 1.234,5, Chinese and English 1,234.5). Unknown -> '—'."""
    if value is None:
        return "—"
    if not Display.in_cny():
        return f"{round(float(value)):,}".replace(",", ".")
    return cny_text(float(value) / Display.rate.vnd_per_cny, lang)


def _dong(value: float) -> str:
    return f"{round(float(value)):,}".replace(",", ".")


def _rate_now() -> float | None:
    return Display.rate.vnd_per_cny if Display.rate is not None else None


def native_text(value, currency: str = "", rate: float | None = None, lang: str = "vi", approx: bool = True) -> str:
    """An amount of ONE note, in the note's own currency (documents.currency). A note in dong shows as show_money
    does. A note in yuan always shows its yuan as printed ('¥4.800'); while the switch is on dong, 'about … dong'
    follows in brackets, at the rate kept with the note (rate; today's when it has none)."""
    if value is None or currency != "CNY":
        return show_money(value, lang)
    text = cny_text(float(value), lang)
    rate = rate or _rate_now()
    if Display.in_cny() or not approx or not rate:
        return text
    return f"{text} (≈ {_dong(float(value) * rate)} ₫)"


def both_text(vnd, cny, approx=None, lang: str = "vi", brackets: bool = True) -> str:
    """A sum over notes of both currencies (user, 15/11/2026: never one number): '120.000.000 ₫ + ¥4.800
    (≈ 137.280.000 ₫)'. vnd = the notes in dong, cny = the notes in yuan, approx = cny as dong at the notes' rates
    (today's rate when unknown). While the switch is on yuan everything shows as one yuan amount, as the rest of the
    screen does. No yuan at all -> exactly show_money(vnd)."""
    if not cny:
        return show_money(vnd, lang)
    if Display.in_cny():
        return cny_text((vnd or 0) / Display.rate.vnd_per_cny + cny, lang)
    if not approx and _rate_now():
        approx = cny * _rate_now()
    yuan = cny_text(float(cny), lang)
    if not vnd:
        return yuan + (f" (≈ {_dong(approx)} ₫)" if approx and brackets else "")
    return f"{_dong(vnd)} ₫ + {yuan}" + (f" (≈ {_dong(vnd + approx)} ₫)" if approx and brackets else "")


def sort_value(vnd, cny=None, approx=None):
    """One number to sort such sums by (dong; the yuan at the notes' rates, else today's)."""
    if vnd is None and not cny:
        return None
    return (vnd or 0) + (approx or (cny or 0) * (_rate_now() or 0))


def _decimals(value: float, lang: str) -> str:
    text = f"{round(value, 2):,.2f}".rstrip("0").rstrip(".")
    if lang == "vi":
        text = text.replace(",", " ").replace(".", ",").replace(" ", ".")
    return text


def cny_text(cny: float, lang: str = "vi") -> str:
    """'¥308,88': two decimals at most; Vietnamese writes 1.234,5, Chinese and English 1,234.5."""
    return "¥" + _decimals(cny, lang)


# ---- import prices (core/costs): their own ₫ | ¥ | $ view, apart from the switch above ---------------------------

def own_text(value: float, currency: str, lang: str = "vi") -> str:
    """An amount in its currency, always with its sign: '1.188.000 ₫', '¥308,88', '$12,5'."""
    if currency == "VND":
        return _dong(value) + " ₫"
    return ("¥" if currency == "CNY" else "$") + _decimals(value, lang)


def converted(sums: dict, view: str, rate: Rate | None) -> float | None:
    """{currency: amount} as one amount of currency `view` at today's rate; None when a rate needed is unknown."""
    total = 0.0
    for currency, value in sums.items():
        if currency == view:
            total += value
            continue
        here, there = (rate.vnd_per(currency), rate.vnd_per(view)) if rate else (None, None)
        if not here or not there:
            return None
        total += value * here / there
    return total


def cost_text(sums: dict, view: str, rate: Rate | None, lang: str = "vi") -> str:
    """'≈ 12.000.000 ₫' for {currency: amount} seen in `view` ('≈' when something was converted); without a rate each
    currency apart ('¥300 + $12'); '—' for nothing."""
    if not sums:
        return "—"
    total = converted(sums, view, rate)
    if total is None:
        return " + ".join(own_text(sums[c], c, lang) for c in ("VND", "CNY", "USD") if c in sums)
    return ("≈ " if set(sums) != {view} else "") + own_text(total, view, lang)


def is_fresh(rate: Rate | None, now: datetime | None = None) -> bool:
    """Fetched within the last FRESH_SECONDS: no need to ask again."""
    return rate is not None and ((now or datetime.now()) - rate.fetched).total_seconds() < FRESH_SECONDS

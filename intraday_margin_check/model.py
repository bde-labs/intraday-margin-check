import calendar
import decimal
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Iterable

decimal.getcontext().prec = 60
NL = chr(10)
MAX_BYTES = 1000000
MAX_ITEMS = 1000
MAX_UNORDERED = 6
MAX_UNORDERED_TOTAL = 30
BIG = Decimal(10) ** 12
CENT = Decimal("0.01")
REGIMES = ("intraday_4210", "legacy_pdt_house")
EVENT_TYPES = ("buy", "sell", "short", "cover", "sell_option", "buy_option", "deposit", "withdraw")
STOCK_EVENTS = ("buy", "sell", "short", "cover")
OPTION_EVENTS = ("sell_option", "buy_option")
PDT_REMOVED = date(2026, 6, 4)


class InputError(Exception):
    pass


@dataclass
class Finding:
    where: str
    check: str
    severity: str
    message: str


def cents(d: Decimal) -> Decimal:
    return d.quantize(CENT, rounding=ROUND_HALF_UP)


def money(d: Decimal) -> str:
    return "{:.2f}".format(cents(d))


def parse_date(v: object, where: str) -> date:
    ok = isinstance(v, str) and len(v) == 10 and v.isascii() and v[4] == "-" and v[7] == "-" and (v[:4] + v[5:7] + v[8:]).isdigit()
    if not ok or not isinstance(v, str):
        raise InputError(where + ": must be a date as YYYY-MM-DD")
    try:
        d = date(int(v[:4]), int(v[5:7]), int(v[8:]))
    except ValueError:
        raise InputError(where + ": must be a real date")
    if d.year < 2000 or d.year > 2099:
        raise InputError(where + ": year must be 2000 to 2099")
    return d


def add_months(d: date, months: int) -> date:
    index = d.year * 12 + (d.month - 1) + months
    year, month = index // 12, index % 12 + 1
    return date(year, month, min(d.day, calendar.monthrange(year, month)[1]))


def is_business_day(d: date, holidays: Iterable[date]) -> bool:
    return d.weekday() < 5 and d not in set(holidays)


def business_day_after(d: date, n: int, holidays: Iterable[date]) -> date:
    skip = set(holidays)
    out = d
    while n > 0:
        out += timedelta(days=1)
        if out.weekday() < 5 and out not in skip:
            n -= 1
    return out

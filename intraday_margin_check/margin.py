from datetime import date
from decimal import Decimal
from typing import Any, Dict, List, Tuple

from .model import Finding, add_months

D = Decimal
TWENTY = D("0.20")
TEN = D("0.10")
QUARTER = D("0.25")
SHORT_LOW = D("2.50")
SHORT_HIGH = D("5.00")
SHORT_HIGH_PCT = D("0.30")
LONG_OPTION_LATE = D("0.75")


def stock_requirement(qty: int, mark: Decimal, eligible: bool) -> Decimal:
    value = abs(qty) * mark
    if qty > 0:
        return value if not eligible else value * QUARTER
    if mark < 5:
        return max(SHORT_LOW * abs(qty), value)
    return max(SHORT_HIGH * abs(qty), value * SHORT_HIGH_PCT)


def option_value(info: Dict[str, Any], premium: Decimal, qty: int) -> Decimal:
    return qty * info["multiplier"] * premium


def uncovered_requirement(info: Dict[str, Any], premium: Decimal, contracts: int, spot: Decimal) -> Decimal:
    strike = info["strike"]
    if info["kind"] == "call":
        otm = max(D(0), strike - spot)
        floor = premium + TEN * spot
    else:
        otm = max(D(0), spot - strike)
        floor = premium + TEN * strike
    return max(premium + TWENTY * spot - otm, floor) * contracts * info["multiplier"]


def long_requirement(info: Dict[str, Any], premium: Decimal, contracts: int, today: date) -> Decimal:
    value = option_value(info, premium, contracts)
    if info["listed"] and info["expiry"] > add_months(today, 9):
        return value * LONG_OPTION_LATE
    return value


def spread_failures(legs: List[Tuple[Dict[str, Any], int]]) -> List[str]:
    """Return the failed (f)(2)(A)(xxxii) conditions a to e for one spread group."""
    out: List[str] = []
    infos = [i for i, _ in legs]
    if len({i["underlying"] for i in infos}) > 1:
        out.append("a (all options must have the same underlying)")
    if len({i["style"] for i in infos}) > 1:
        out.append("b (all options must be American-style or all European-style)")
    if len({i["listed"] for i in infos}) > 1:
        out.append("c (all options must be listed or all OTC)")
    unequal = False
    late = False
    for kind in ("call", "put"):
        of_kind = [(i, q) for i, q in legs if i["kind"] == kind]
        if not of_kind:
            continue
        long_units = sum(q * i["multiplier"] for i, q in of_kind if q > 0)
        short_units = sum(-q * i["multiplier"] for i, q in of_kind if q < 0)
        if long_units != short_units:
            unequal = True
        longs = [i["expiry"] for i, q in of_kind if q > 0]
        shorts = [i["expiry"] for i, q in of_kind if q < 0]
        if longs and shorts and max(shorts) > min(longs):
            late = True
    if unequal:
        out.append("d (long and short underlying contract values must be equal within each option type)")
    if late:
        out.append("e (short options must expire on or before the long options)")
    return out


def max_potential_loss(legs: List[Tuple[Dict[str, Any], int]]) -> Decimal:
    best = D(0)
    for point in sorted({i["strike"] for i, _ in legs}):
        loss = D(0)
        for i, q in legs:
            intrinsic = max(D(0), point - i["strike"]) if i["kind"] == "call" else max(D(0), i["strike"] - point)
            loss -= q * i["multiplier"] * intrinsic
        best = max(best, loss)
    return best


def option_requirement(options: Dict[str, int], info: Dict[str, Dict[str, Any]], prem: Dict[str, Decimal], marks: Dict[str, Decimal], today: date, warn: List[Finding]) -> Decimal:
    total = D(0)
    uncovered: List[Tuple[str, int]] = []
    groups: Dict[str, List[str]] = {}
    for sym in sorted(options):
        qty = options[sym]
        if qty == 0:
            continue
        sid = info[sym]["spread_id"]
        if sid is not None:
            groups.setdefault(sid, []).append(sym)
        elif qty > 0:
            total += long_requirement(info[sym], prem[sym], qty, today)
        else:
            uncovered.append((sym, -qty))
    for sid in sorted(groups):
        legs = [(info[s], options[s]) for s in groups[sid]]
        failed = spread_failures(legs)
        has_both = any(q > 0 for _, q in legs) and any(q < 0 for _, q in legs)
        if not has_both:
            failed = failed or ["d (a spread needs a long and a short position)"]
        if failed:
            for f in failed:
                warn.append(Finding(sid, "option-margin", "warning", "spread " + sid + " fails condition " + f + "; its short options are margined uncovered"))
            for s in groups[sid]:
                if options[s] > 0:
                    total += long_requirement(info[s], prem[s], options[s], today)
                else:
                    uncovered.append((s, -options[s]))
            continue
        short_e = sum((uncovered_requirement(info[s], prem[s], -options[s], marks[info[s]["underlying"]]) for s in groups[sid] if options[s] < 0), D(0))
        longs = sum((option_value(info[s], prem[s], options[s]) for s in groups[sid] if options[s] > 0), D(0))
        total += min(short_e, max_potential_loss(legs)) + longs
    by_under: Dict[str, Dict[str, List[Tuple[str, int]]]] = {}
    for sym, n in uncovered:
        i = info[sym]
        by_under.setdefault(i["underlying"], {"call": [], "put": []})[i["kind"]].append((sym, n))
    for under in sorted(by_under):
        sides = by_under[under]
        reqs = {k: sum((uncovered_requirement(info[s], prem[s], n, marks[under]) for s, n in v), D(0)) for k, v in sides.items()}
        units = {k: sum((n * info[s]["multiplier"] for s, n in v), 0) for k, v in sides.items()}
        listed = all(info[s]["listed"] for v in sides.values() for s, _ in v)
        if sides["call"] and sides["put"] and listed and units["call"] == units["put"]:
            big, small = ("call", "put") if reqs["call"] >= reqs["put"] else ("put", "call")
            other_value = sum((option_value(info[s], prem[s], n) for s, n in sides[small]), D(0))
            total += reqs[big] + other_value
        else:
            total += reqs["call"] + reqs["put"]
    return total

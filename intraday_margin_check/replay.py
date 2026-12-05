from decimal import Decimal
from itertools import permutations
from typing import Any, Dict, List, Tuple

from .model import OPTION_EVENTS
from .state import Account

Step = Dict[str, Any]


def closes_start_position(e: Dict[str, Any], rem_stock: Dict[str, int], rem_opt: Dict[str, int]) -> bool:
    kind, sym, qty = e["type"], e.get("symbol"), e.get("qty", 0)
    if kind == "sell" and rem_stock.get(sym, 0) >= qty:
        rem_stock[sym] -= qty
        return True
    if kind == "cover" and rem_stock.get(sym, 0) <= -qty:
        rem_stock[sym] += qty
        return True
    if kind == "sell_option" and rem_opt.get(sym, 0) >= qty:
        rem_opt[sym] -= qty
        return True
    if kind == "buy_option" and rem_opt.get(sym, 0) <= -qty:
        rem_opt[sym] += qty
        return True
    return False


def build_steps(data: Dict[str, Any]) -> List[Step]:
    pol = data["policy"]
    rem_stock, rem_opt = dict(data["start_stocks"]), dict(data["start_options"])
    start: List[Dict[str, Any]] = []
    rest: List[Dict[str, Any]] = []
    for e in data["events"]:
        cash_move = e["type"] in ("deposit", "withdraw")
        if (pol["deposits_at_start"] and cash_move) or (pol["closing_at_start"] and closes_start_position(e, rem_stock, rem_opt)):
            start.append(e)
        else:
            rest.append(e)
    steps: List[Step] = []
    if start:
        steps.append({"events": start, "known": True})
    placed: Dict[str, Step] = {}
    for e in rest:
        sid = e.get("spread_id") if e["type"] in OPTION_EVENTS else None
        if pol["spread_legs_simultaneous"] and sid is not None and sid in placed:
            placed[sid]["events"].append(e)
            placed[sid]["known"] = placed[sid]["known"] and e["order_known"]
            continue
        step = {"events": [e], "known": e["order_known"]}
        if pol["spread_legs_simultaneous"] and sid is not None:
            placed[sid] = step
        steps.append(step)
    return steps


def run_steps(acct: Account, steps: List[Step]) -> Tuple[Decimal, List[Decimal]]:
    """Apply steps in order; return the largest deficit among IML-reducing steps and the IML after each step."""
    deficit = Decimal(0)
    levels: List[Decimal] = []
    before = acct.iml()
    for step in steps:
        for e in step["events"]:
            acct.apply(e)
        after = acct.iml()
        if after < before:
            deficit = max(deficit, -after)
        levels.append(after)
        before = after
    return deficit, levels


def replay(data: Dict[str, Any]) -> Dict[str, Any]:
    acct = Account(data)
    steps = build_steps(data)
    imls: Dict[int, Decimal] = {}
    deficit = Decimal(0)
    i = 0
    while i < len(steps):
        j = i + 1
        if not steps[i]["known"]:
            while j < len(steps) and not steps[j]["known"]:
                j += 1
        block = steps[i:j]
        touched = sorted({e["symbol"] for step in block for e in step["events"] if "symbol" in e})
        origin = acct.save(touched)
        best_deficit = Decimal(-1)
        best_state = origin
        best_levels: List[Decimal] = []
        best_order: List[Step] = block
        for order in permutations(range(len(block))):
            ordered = [block[k] for k in order]
            d, levels = run_steps(acct, ordered)
            if d > best_deficit:
                best_deficit, best_state, best_levels, best_order = d, acct.save(touched), levels, ordered
            acct.restore(origin)
        acct.restore(best_state)
        deficit = max(deficit, best_deficit)
        for step, level in zip(best_order, best_levels):
            for e in step["events"]:
                if e["seq"] is not None:
                    imls[e["seq"]] = level
        i = j
    return {"imls": imls, "deficit": deficit}

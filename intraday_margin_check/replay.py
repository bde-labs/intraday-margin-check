from decimal import Decimal
from itertools import permutations
from typing import Any, Dict, List, Optional, Set, Tuple

from .model import MAX_UNORDERED, OPTION_EVENTS, InputError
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
    rest: List[Tuple[int, Dict[str, Any], Optional[int]]] = []
    group_id = 0
    in_unordered = False
    for idx, e in enumerate(data["events"]):
        if e["order_known"]:
            if in_unordered:
                group_id += 1
                in_unordered = False
            ev_group: Optional[int] = None
        else:
            in_unordered = True
            ev_group = group_id
        cash_move = e["type"] in ("deposit", "withdraw")
        if (pol["deposits_at_start"] and cash_move) or (pol["closing_at_start"] and closes_start_position(e, rem_stock, rem_opt)):
            start.append(e)
        else:
            rest.append((idx, e, ev_group))
    steps: List[Step] = []
    if start:
        steps.append({"events": start, "known": True, "group": None})
    placed_unordered: Dict[Tuple[int, str], Tuple[Step, Set[str]]] = {}
    last_known_spread: Optional[Tuple[str, int, Step, Set[str]]] = None
    option_info = data["option_info"]
    for idx, e, ev_group in rest:
        if e["type"] in OPTION_EVENTS:
            sid = e.get("spread_id")
            if sid is None:
                sid = option_info.get(e["symbol"], {}).get("spread_id")
        else:
            sid = None
        if pol["spread_legs_simultaneous"] and sid is not None:
            sym = e["symbol"]
            if ev_group is None:
                if (
                    last_known_spread is not None
                    and last_known_spread[0] == sid
                    and last_known_spread[1] + 1 == idx
                    and sym not in last_known_spread[3]
                ):
                    last_known_spread[2]["events"].append(e)
                    last_known_spread[3].add(sym)
                    last_known_spread = (sid, idx, last_known_spread[2], last_known_spread[3])
                    continue
                step: Step = {"events": [e], "known": True, "group": None}
                steps.append(step)
                last_known_spread = (sid, idx, step, {sym})
                continue
            last_known_spread = None
            key = (ev_group, sid)
            existing = placed_unordered.get(key)
            if existing is not None and sym not in existing[1]:
                existing[0]["events"].append(e)
                existing[1].add(sym)
                continue
            step = {"events": [e], "known": False, "group": ev_group}
            steps.append(step)
            placed_unordered[key] = (step, {sym})
            continue
        last_known_spread = None
        steps.append({"events": [e], "known": e["order_known"], "group": ev_group})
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
            gid = steps[i]["group"]
            while j < len(steps) and not steps[j]["known"] and steps[j]["group"] == gid:
                j += 1
        block = steps[i:j]
        if len(block) > MAX_UNORDERED:
            raise InputError("events: more than " + str(MAX_UNORDERED) + " unordered steps in a row")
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

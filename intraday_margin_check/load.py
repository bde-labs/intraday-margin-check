import json
from decimal import Decimal, InvalidOperation
from typing import Any, Dict, List, Sequence

from .model import (BIG, EVENT_TYPES, MAX_ITEMS, MAX_UNORDERED, MAX_UNORDERED_TOTAL, OPTION_EVENTS, REGIMES, STOCK_EVENTS, InputError, is_business_day, parse_date)

OPTION_FIELDS = ("underlying", "kind", "strike", "expiry", "premium", "multiplier", "style", "listed", "spread_id")
FIXED_FIELDS = ("underlying", "kind", "strike", "expiry", "multiplier", "style", "listed")
STATED_KEYS = ("requirement", "option_requirement", "imls", "deficit", "expires_after", "freeze_test_date", "de_minimis", "freeze", "rule_cited")


def read_text(raw: bytes, limit: int) -> str:
    if len(raw) > limit:
        raise InputError("larger than " + str(limit) + " bytes")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        raise InputError("not valid UTF-8")


def bad(where: str, why: str) -> InputError:
    return InputError(where + ": " + why)


def obj(v: Any, where: str, required: Sequence[str], optional: Sequence[str] = ()) -> Dict[str, Any]:
    if not isinstance(v, dict):
        raise bad(where, "must be an object")
    for k in required:
        if k not in v:
            raise bad(where, "missing key " + k)
    for k in v:
        if k not in required and k not in optional:
            raise bad(where, "unknown key " + str(k)[:40])
    return dict(v)


def items(v: Any, where: str) -> List[Any]:
    if not isinstance(v, list):
        raise bad(where, "must be a list")
    if len(v) > MAX_ITEMS:
        raise bad(where, "more than " + str(MAX_ITEMS) + " items")
    return v


def dec(v: Any, where: str, positive: bool = False, signed: bool = False) -> Decimal:
    if isinstance(v, bool) or not isinstance(v, (int, Decimal, str)):
        raise bad(where, "must be a number")
    if isinstance(v, str) and (v == "" or not v.isascii() or "_" in v or v != v.strip()):
        raise bad(where, "must be a number")
    try:
        d = Decimal(v)
    except InvalidOperation:
        raise bad(where, "must be a number")
    if not d.is_finite():
        raise bad(where, "must be a number")
    if d.copy_abs() > BIG:
        raise bad(where, "above 10^12")
    if int(d.as_tuple().exponent) < -6:
        raise bad(where, "more than 6 decimal places")
    if positive and d <= 0:
        raise bad(where, "must be above 0")
    if d < 0 and not signed:
        raise bad(where, "must not be negative")
    return d


def whole(v: Any, where: str, positive: bool = False) -> int:
    if isinstance(v, bool) or not isinstance(v, int) or abs(v) > 10 ** 9:
        raise bad(where, "must be a whole number")
    if v == 0 or (positive and v < 0):
        raise bad(where, "must be above 0" if positive else "must not be zero")
    return v


def name(v: Any, where: str) -> str:
    if not isinstance(v, str) or v == "" or len(v) > 64 or not v.isascii() or not v.isprintable():
        raise bad(where, "must be a short ASCII name")
    return v


def flag(v: Any, where: str) -> bool:
    if not isinstance(v, bool):
        raise bad(where, "must be true or false")
    return v


def choice(v: Any, where: str, allowed: Sequence[str]) -> str:
    if not isinstance(v, str) or v not in allowed:
        raise bad(where, "must be one of " + ", ".join(allowed))
    return v


def option_fields(o: Dict[str, Any], w: str) -> Dict[str, Any]:
    out: Dict[str, Any] = {"underlying": name(o["underlying"], w + ".underlying"), "kind": choice(o["kind"], w + ".kind", ("call", "put"))}
    out["strike"] = dec(o["strike"], w + ".strike", positive=True)
    out["expiry"] = parse_date(o["expiry"], w + ".expiry")
    out["premium"] = dec(o["premium"], w + ".premium")
    mult = o.get("multiplier", 100)
    out["multiplier"] = whole(mult, w + ".multiplier", positive=True)
    out["style"] = choice(o["style"], w + ".style", ("american", "european"))
    out["listed"] = flag(o["listed"], w + ".listed")
    sid = o.get("spread_id")
    out["spread_id"] = None if sid is None else name(sid, w + ".spread_id")
    return out


def load_day(text: str) -> Dict[str, Any]:
    try:
        raw = json.loads(text, parse_float=Decimal)
    except (ValueError, RecursionError, InvalidOperation):
        raise InputError("invalid JSON")
    top = obj(raw, "file", ("regime", "date", "start", "events", "marks"), ("holidays", "policy", "prior_deficits", "stated", "net_deposits_by_day5"))
    data: Dict[str, Any] = {"regime": choice(top["regime"], "regime", REGIMES), "date": parse_date(top["date"], "date")}
    data["holidays"] = [parse_date(h, "holidays") for h in items(top.get("holidays", []), "holidays")]
    if not is_business_day(data["date"], data["holidays"]):
        raise bad("date", "is not a business day")
    pol = obj(top.get("policy", {}), "policy", (), ("deposits_at_start", "closing_at_start", "spread_legs_simultaneous"))
    data["policy"] = {k: flag(pol.get(k, False), "policy." + k) for k in ("deposits_at_start", "closing_at_start", "spread_legs_simultaneous")}
    marks = top["marks"]
    if not isinstance(marks, dict):
        raise bad("marks", "must be an object")
    data["marks"] = {name(k, "marks"): dec(v, "marks." + str(k)[:20], positive=True) for k, v in marks.items()}
    eligible: Dict[str, bool] = {}
    options: Dict[str, Dict[str, Any]] = {}

    def declare_stock(sym: str, ok: bool, w: str) -> None:
        if eligible.setdefault(sym, ok) != ok:
            raise bad(w, "margin_eligible differs from an earlier declaration of " + sym)

    def declare_option(sym: str, f: Dict[str, Any], w: str) -> None:
        old = options.get(sym)
        if old is not None:
            for k in FIXED_FIELDS + ("spread_id",):
                if old[k] != f[k] and not (k == "spread_id" and f[k] is None):
                    raise bad(w, k + " differs from an earlier declaration of " + sym)
        options[sym] = dict(f, spread_id=f["spread_id"] if f["spread_id"] is not None or old is None else old["spread_id"])

    start = obj(top["start"], "start", ("cash", "positions"))
    data["cash"] = dec(start["cash"], "start.cash", signed=True)
    data["start_stocks"] = {}
    data["start_options"] = {}
    data["start_premium"] = {}
    for i, rp in enumerate(items(start["positions"], "start.positions")):
        w = "start.positions[" + str(i) + "]"
        if isinstance(rp, dict) and "underlying" in rp:
            p = obj(rp, w, ("symbol", "underlying", "kind", "strike", "expiry", "qty", "premium", "style", "listed"), ("multiplier", "spread_id"))
            sym = name(p["symbol"], w + ".symbol")
            if sym in data["start_options"] or sym in data["start_stocks"]:
                raise bad(w, "duplicate symbol")
            declare_option(sym, option_fields(p, w), w)
            data["start_options"][sym] = whole(p["qty"], w + ".qty")
            data["start_premium"][sym] = options[sym]["premium"]
        else:
            p = obj(rp, w, ("symbol", "qty"), ("margin_eligible", "price"))
            if "price" in p:
                dec(p["price"], w + ".price", positive=True)
            sym = name(p["symbol"], w + ".symbol")
            if sym in data["start_options"] or sym in data["start_stocks"]:
                raise bad(w, "duplicate symbol")
            declare_stock(sym, flag(p.get("margin_eligible", True), w + ".margin_eligible"), w)
            data["start_stocks"][sym] = whole(p["qty"], w + ".qty")
    events: List[Dict[str, Any]] = []
    seqs = set()
    run = 0
    unordered = 0
    for i, re_ in enumerate(items(top["events"], "events")):
        w = "events[" + str(i) + "]"
        if not isinstance(re_, dict):
            raise bad(w, "must be an object")
        kind = choice(re_.get("type"), w + ".type", EVENT_TYPES)
        if kind in STOCK_EVENTS:
            e = obj(re_, w, ("type", "seq", "symbol", "qty", "price"), ("order_known", "margin_eligible"))
            ev: Dict[str, Any] = {"symbol": name(e["symbol"], w + ".symbol"), "qty": whole(e["qty"], w + ".qty", positive=True), "price": dec(e["price"], w + ".price", positive=True)}
            if ev["symbol"] in options:
                raise bad(w, "symbol is an option")
            declare_stock(ev["symbol"], flag(e.get("margin_eligible", True), w + ".margin_eligible"), w)
        elif kind in OPTION_EVENTS:
            e = obj(re_, w, ("type", "seq", "symbol", "underlying", "kind", "strike", "expiry", "qty", "premium", "style", "listed"), ("order_known", "multiplier", "spread_id"))
            ev = dict(option_fields(e, w), symbol=name(e["symbol"], w + ".symbol"), qty=whole(e["qty"], w + ".qty", positive=True))
            if ev["symbol"] in eligible:
                raise bad(w, "symbol is a stock")
            declare_option(ev["symbol"], ev, w)
            ev["spread_id"] = options[ev["symbol"]]["spread_id"]
        else:
            e = obj(re_, w, ("type", "seq", "amount"), ("order_known",))
            ev = {"amount": dec(e["amount"], w + ".amount", positive=True)}
        seq = e["seq"]
        if seq is not None:
            seq = whole(seq, w + ".seq", positive=True)
            if seq in seqs:
                raise bad(w, "duplicate seq")
            seqs.add(seq)
        ev.update(type=kind, seq=seq, order_known=flag(e.get("order_known", True), w + ".order_known"))
        run = 0 if ev["order_known"] else run + 1
        unordered += 0 if ev["order_known"] else 1
        if run > MAX_UNORDERED:
            raise bad("events", "more than " + str(MAX_UNORDERED) + " events in a row with order_known false")
        if unordered > MAX_UNORDERED_TOTAL:
            raise bad("events", "more than " + str(MAX_UNORDERED_TOTAL) + " events with order_known false")
        events.append(ev)
    data["events"] = events
    data["seqs"] = seqs
    data["eligible"] = eligible
    data["option_info"] = options
    for sym in list(eligible) + [o["underlying"] for o in options.values()]:
        if sym not in data["marks"]:
            raise bad("marks", "no mark for " + sym)
    prior: List[Dict[str, Any]] = []
    for i, rp in enumerate(items(top.get("prior_deficits", []), "prior_deficits")):
        w = "prior_deficits[" + str(i) + "]"
        p = obj(rp, w, ("date", "amount", "satisfied_by"))
        d = parse_date(p["date"], w + ".date")
        if d >= data["date"] or not is_business_day(d, data["holidays"]):
            raise bad(w, "date must be an earlier business day")
        prior.append({"date": d, "amount": dec(p["amount"], w + ".amount", positive=True), "satisfied_by": dec(p["satisfied_by"], w + ".satisfied_by")})
    data["prior"] = prior
    data["net_deposits"] = dec(top.get("net_deposits_by_day5", 0), "net_deposits_by_day5")
    st = obj(top.get("stated", {}), "stated", (), STATED_KEYS)
    stated: Dict[str, Any] = {}
    for k in ("requirement", "option_requirement", "deficit"):
        if st.get(k) is not None:
            stated[k] = dec(st[k], "stated." + k)
    for k in ("expires_after", "freeze_test_date"):
        if st.get(k) is not None:
            stated[k] = parse_date(st[k], "stated." + k)
    for k in ("de_minimis", "freeze"):
        if st.get(k) is not None:
            stated[k] = flag(st[k], "stated." + k)
    if st.get("rule_cited") is not None:
        stated["rule_cited"] = name(st["rule_cited"], "stated.rule_cited")
    stated["imls"] = []
    for i, ri in enumerate(items(st.get("imls", []), "stated.imls")):
        w = "stated.imls[" + str(i) + "]"
        o = obj(ri, w, ("after_seq", "iml"))
        after = whole(o["after_seq"], w + ".after_seq", positive=True)
        if after not in seqs:
            raise bad(w, "after_seq is not the seq of an event")
        stated["imls"].append({"after_seq": after, "iml": dec(o["iml"], w + ".iml", signed=True)})
    data["stated"] = stated
    return data

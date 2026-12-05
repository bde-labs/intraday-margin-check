import contextlib
import copy
import io
import json
import os
from decimal import Decimal
from typing import Any, Dict, List, Optional, Tuple

from intraday_margin_check import cli
from intraday_margin_check.load import load_day
from intraday_margin_check.model import Finding, InputError

HERE = os.path.dirname(os.path.abspath(__file__))
SAMPLES = os.path.join(os.path.dirname(HERE), "samples")
NL = chr(10)
DAY = "2026-11-30"


def day(**over: Any) -> Dict[str, Any]:
    doc: Dict[str, Any] = {"regime": "intraday_4210", "date": DAY, "start": {"cash": 10000, "positions": []}, "events": [], "marks": {"XYZ": 100}}
    doc.update(over)
    return copy.deepcopy(doc)


def stock(symbol: str, qty: int, **extra: Any) -> Dict[str, Any]:
    out: Dict[str, Any] = {"symbol": symbol, "qty": qty}
    out.update(extra)
    return out


def opt(symbol: str, kind: str, strike: int, qty: int, premium: str, **extra: Any) -> Dict[str, Any]:
    out: Dict[str, Any] = {"symbol": symbol, "underlying": "XYZ", "kind": kind, "strike": strike, "expiry": "2026-12-18", "qty": qty, "premium": premium, "style": "american", "listed": True}
    out.update(extra)
    return out


def with_positions(positions: List[Dict[str, Any]], cash: int = 0, **over: Any) -> Dict[str, Any]:
    return day(start={"cash": cash, "positions": positions}, **over)


def event(etype: str, seq: Optional[int], **fields: Any) -> Dict[str, Any]:
    out: Dict[str, Any] = {"type": etype, "seq": seq}
    out.update(fields)
    return out


def load(doc: Dict[str, Any]) -> Dict[str, Any]:
    return load_day(json.dumps(doc))


def bad(doc: Any) -> str:
    try:
        load_day(doc if isinstance(doc, str) else json.dumps(doc))
    except InputError as exc:
        return str(exc)
    return "NO ERROR"


def run(argv: List[str], data: Optional[Dict[str, bytes]] = None) -> Tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()

    def reader(path: str) -> bytes:
        if data is None or path not in data:
            raise OSError(path)
        return data[path]

    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli.main(argv, reader if data is not None else None)
    return code, out.getvalue(), err.getvalue()


def run_doc(doc: Dict[str, Any], flags: Optional[List[str]] = None) -> Tuple[int, str, str]:
    return run((flags or []) + ["t.json"], {"t.json": json.dumps(doc).encode()})


def sample(name: str) -> Tuple[int, str, str]:
    return run([os.path.join(SAMPLES, name)])


def read_sample(name: str) -> Dict[str, Any]:
    with open(os.path.join(SAMPLES, name), encoding="utf-8") as fh:
        return json.load(fh)


def dec(text: str) -> Decimal:
    return Decimal(text)


def kinds(found: List[Finding]) -> List[Tuple[str, str, str]]:
    return [(f.where, f.check, f.severity) for f in found]

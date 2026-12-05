from decimal import Decimal
from typing import Any, Dict, List, Optional, Tuple, cast

from .margin import option_requirement, option_value, stock_requirement
from .model import Finding

D = Decimal


class Account:
    """Cash, stock and option positions of one margin account, valued at the file's marks.

    Totals are kept up to date as events are applied, so one event costs one position's work.
    """

    def __init__(self, data: Dict[str, Any]) -> None:
        self.data = data
        self.cash = data["cash"]
        self.stocks: Dict[str, int] = dict(data["start_stocks"])
        self.options: Dict[str, int] = dict(data["start_options"])
        self.prem: Dict[str, Decimal] = dict(data["start_premium"])
        marks, info = data["marks"], data["option_info"]
        self.stock_value = sum((q * marks[s] for s, q in self.stocks.items()), D(0))
        self.option_total = sum((option_value(info[s], self.prem[s], q) for s, q in self.options.items()), D(0))
        self.stock_req = sum((self.stock_need(s, q) for s, q in self.stocks.items()), D(0))
        self.option_req: Optional[Decimal] = None

    def stock_need(self, sym: str, qty: int) -> Decimal:
        if qty == 0:
            return D(0)
        return stock_requirement(qty, self.data["marks"][sym], self.data["eligible"][sym])

    def option_worth(self, sym: str) -> Decimal:
        if sym not in self.options:
            return D(0)
        return option_value(self.data["option_info"][sym], self.prem[sym], self.options[sym])

    def save(self, symbols: List[str]) -> Tuple[Any, ...]:
        held = {s: (self.stocks.get(s), self.options.get(s), self.prem.get(s)) for s in symbols}
        return (self.cash, self.stock_value, self.option_total, self.stock_req, self.option_req, held)

    def restore(self, state: Tuple[Any, ...]) -> None:
        self.cash, self.stock_value, self.option_total, self.stock_req, self.option_req, held = state
        for sym, (st, op, pr) in held.items():
            for table, value in ((self.stocks, st), (self.options, op), (self.prem, pr)):
                if value is None:
                    table.pop(sym, None)
                else:
                    table[sym] = value

    def apply(self, e: Dict[str, Any]) -> None:
        kind = e["type"]
        if kind in ("deposit", "withdraw"):
            self.cash += e["amount"] if kind == "deposit" else -e["amount"]
        elif kind in ("buy", "sell", "short", "cover"):
            sym = e["symbol"]
            sign = 1 if kind in ("buy", "cover") else -1
            old = self.stocks.get(sym, 0)
            new = old + sign * e["qty"]
            self.stocks[sym] = new
            self.stock_value += (new - old) * self.data["marks"][sym]
            self.stock_req += self.stock_need(sym, new) - self.stock_need(sym, old)
            self.cash -= sign * e["qty"] * e["price"]
        else:
            sym = e["symbol"]
            sign = 1 if kind == "buy_option" else -1
            self.option_total -= self.option_worth(sym)
            self.options[sym] = self.options.get(sym, 0) + sign * e["qty"]
            self.prem[sym] = e["premium"]
            self.option_total += self.option_worth(sym)
            self.option_req = None
            self.cash -= sign * e["qty"] * e["multiplier"] * e["premium"]

    def equity(self) -> Decimal:
        return self.cash + self.stock_value + self.option_total

    def stock_requirement(self) -> Decimal:
        return self.stock_req

    def option_requirement(self, warn: List[Finding]) -> Decimal:
        d = self.data
        total = option_requirement(self.options, d["option_info"], self.prem, d["marks"], d["date"], warn)
        self.option_req = total
        return total

    def iml(self) -> Decimal:
        if self.option_req is None:
            self.option_requirement([])
        return self.equity() - self.stock_req - cast(Decimal, self.option_req)


def final_account(data: Dict[str, Any]) -> Account:
    acct = Account(data)
    for e in data["events"]:
        acct.apply(e)
    return acct

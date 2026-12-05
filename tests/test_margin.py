import json
import unittest
from decimal import Decimal
from typing import Any, Dict, List

from intraday_margin_check.checks import audit
from intraday_margin_check.margin import max_potential_loss
from intraday_margin_check.model import Finding
from intraday_margin_check.state import Account, final_account
from tests.helpers import NL, bad, day, dec, event, kinds, load, opt, read_sample, run, run_doc, sample, stock, with_positions


def stock_req(positions: List[Dict[str, Any]], marks: Dict[str, Any]) -> Decimal:
    return final_account(load(with_positions(positions, marks=marks))).stock_requirement()


def option_req(positions: List[Dict[str, Any]], spot: int = 100, warn: bool = False) -> Any:
    acct = final_account(load(with_positions(positions, marks={"XYZ": spot})))
    notes: List[Finding] = []
    total = acct.option_requirement(notes)
    return (total, notes) if warn else total


class MaintenanceTests(unittest.TestCase):
    def test_long_25_pct(self) -> None:
        self.assertEqual(stock_req([stock("XYZ", 1000)], {"XYZ": 20}), dec("5000"))

    def test_short_under_5_per_share_floor(self) -> None:
        self.assertEqual(stock_req([stock("XYZ", -1000)], {"XYZ": 3}), dec("3000"))
        self.assertEqual(stock_req([stock("XYZ", -1000)], {"XYZ": "0.50"}), dec("2500"))

    def test_short_5_per_share_beats_30_pct(self) -> None:
        self.assertEqual(stock_req([stock("XYZ", -1000)], {"XYZ": 8}), dec("5000"))

    def test_short_30_pct_beats_per_share(self) -> None:
        self.assertEqual(stock_req([stock("XYZ", -1000)], {"XYZ": 20}), dec("6000"))

    def test_non_margin_eligible_long_is_100_pct(self) -> None:
        self.assertEqual(stock_req([stock("XYZ", 1000, margin_eligible=False)], {"XYZ": 20}), dec("20000"))

    def test_stated_requirement_mismatch(self) -> None:
        doc = with_positions([stock("XYZ", -1000)], marks={"XYZ": 8}, stated={"requirement": 3000})
        found = audit(load(doc))
        self.assertEqual(kinds(found), [("day", "maintenance", "error")])
        self.assertEqual(found[0].message, "requirement stated 3000.00, expected 5000.00")
        self.assertEqual(audit(load(with_positions([stock("XYZ", -1000)], marks={"XYZ": 8}, stated={"requirement": "5000.004"}))), [])


class OptionTests(unittest.TestCase):
    def test_short_call_otm(self) -> None:
        self.assertEqual(option_req([opt("C105", "call", 105, -1, "1.50")]), dec("1650"))

    def test_short_put_otm(self) -> None:
        self.assertEqual(option_req([opt("P90", "put", 90, -1, "0.80")]), dec("1080"))

    def test_deep_otm_put_floor_uses_strike(self) -> None:
        self.assertEqual(option_req([opt("P70", "put", 70, -1, "0.05")]), dec("705"))
        self.assertEqual(option_req([opt("C140", "call", 140, -1, "0.05")]), dec("1005"))

    def test_itm_short_call_has_no_otm_credit(self) -> None:
        self.assertEqual(option_req([opt("C95", "call", 95, -2, "7.00")]), dec("5400"))

    def test_short_straddle_greater_plus_other_premium(self) -> None:
        legs = [opt("C105", "call", 105, -1, "1.50"), opt("P90", "put", 90, -1, "0.80")]
        self.assertEqual(option_req(legs), dec("1650") + dec("80"))
        unequal = [opt("C105", "call", 105, -2, "1.50"), opt("P90", "put", 90, -1, "0.80")]
        self.assertEqual(option_req(unequal), dec("3300") + dec("1080"))

    def test_credit_put_spread_max_loss(self) -> None:
        legs = [opt("P95", "put", 95, -1, "2.00", spread_id="s"), opt("P90", "put", 90, 1, "0.50", spread_id="s")]
        self.assertEqual(max_potential_loss([(load(with_positions(legs))["option_info"][s["symbol"]], s["qty"]) for s in legs]), dec("500"))
        self.assertEqual(option_req(legs), dec("500") + dec("50"))

    def test_debit_call_spread_zero(self) -> None:
        legs = [opt("C100", "call", 100, 1, "4.00", spread_id="s"), opt("C105", "call", 105, -1, "1.50", spread_id="s")]
        self.assertEqual(max_potential_loss([(load(with_positions(legs))["option_info"][s["symbol"]], s["qty"]) for s in legs]), dec("0"))
        self.assertEqual(option_req(legs), dec("400"))

    def test_iron_condor_larger_side(self) -> None:
        legs = [opt("P90", "put", 90, 1, "0.20", spread_id="ic"), opt("P95", "put", 95, -1, "0.60", spread_id="ic"), opt("C105", "call", 105, -1, "0.70", spread_id="ic"), opt("C110", "call", 110, 1, "0.30", spread_id="ic")]
        self.assertEqual(option_req(legs), dec("500") + dec("50"))

    def test_spread_short_expires_after_long_is_uncovered(self) -> None:
        legs = [opt("P95", "put", 95, -1, "2.00", spread_id="s", expiry="2027-01-15"), opt("P90", "put", 90, 1, "0.50", spread_id="s")]
        total, notes = option_req(legs, warn=True)
        self.assertEqual(total, dec("1750"))
        self.assertEqual(len(notes), 1)
        self.assertEqual(notes[0].message, "spread s fails condition e (short options must expire on or before the long options); its short options are margined uncovered")

    def test_each_failed_spread_condition_warns(self) -> None:
        base = [opt("P95", "put", 95, -1, "2.00", spread_id="s"), opt("P90", "put", 90, 1, "0.50", spread_id="s")]
        cases = {
            "a": [base[0], dict(base[1], underlying="ABC")],
            "b": [base[0], dict(base[1], style="european")],
            "c": [base[0], dict(base[1], listed=False)],
            "d": [base[0], dict(base[1], qty=2)],
        }
        for letter, legs in cases.items():
            doc = with_positions(legs, marks={"XYZ": 100, "ABC": 100})
            notes: List[Finding] = []
            final_account(load(doc)).option_requirement(notes)
            self.assertTrue(any(" condition " + letter + " (" in n.message for n in notes), letter)
        lone = [opt("P95", "put", 95, -1, "2.00", spread_id="s")]
        self.assertEqual(len(option_req(lone, warn=True)[1]), 1)

    def test_long_option_paid_in_full_or_75_pct_after_nine_months(self) -> None:
        self.assertEqual(option_req([opt("C100", "call", 100, 2, "3.00")]), dec("600"))
        self.assertEqual(option_req([opt("C100", "call", 100, 2, "3.00", expiry="2027-09-17")]), dec("450"))
        self.assertEqual(option_req([opt("C100", "call", 100, 2, "3.00", expiry="2027-08-30")]), dec("600"))

    def test_stated_option_requirement_mismatch(self) -> None:
        doc = with_positions([opt("C105", "call", 105, -1, "1.50")], stated={"option_requirement": 1650})
        self.assertEqual(audit(load(doc)), [])
        doc["stated"] = {"option_requirement": 1500}
        found = audit(load(doc))
        self.assertEqual(kinds(found), [("day", "option-margin", "error")])
        self.assertEqual(found[0].message, "option_requirement stated 1500.00, expected 1650.00")

    def test_equity_counts_cash_stock_and_option_values(self) -> None:
        doc = with_positions([stock("XYZ", 10), opt("C105", "call", 105, -1, "1.50")], cash=1000)
        self.assertEqual(Account(load(doc)).equity(), dec("1000") + dec("1000") - dec("150"))


class InputTests(unittest.TestCase):
    def test_bad_values(self) -> None:
        self.assertEqual(bad(day(regime="x")), "regime: must be one of intraday_4210, legacy_pdt_house")
        self.assertEqual(bad(day(date="2026-11-29")), "date: is not a business day")
        self.assertEqual(bad(day(date="2026-11-30", holidays=["2026-11-30"])), "date: is not a business day")
        self.assertEqual(bad(day(date="2026-13-01")), "date: must be a real date")
        self.assertEqual(bad(with_positions([stock("XYZ", 0)])), "start.positions[0].qty: must not be zero")
        self.assertEqual(bad(with_positions([stock("ABC", 5)])), "marks: no mark for ABC")
        self.assertEqual(bad(day(marks={"XYZ": -1})), "marks.XYZ: must be above 0")
        self.assertEqual(bad(day(unknown=1)), "file: unknown key unknown")
        self.assertEqual(bad({"regime": "intraday_4210"}), "file: missing key date")
        self.assertEqual(bad("[1]"), "file: must be an object")
        self.assertEqual(bad(day(events=[event("buy", 1, symbol="XYZ", qty=1, price=-1)])), "events[0].price: must be above 0")
        self.assertEqual(bad(day(events=[event("trade", 1)])), "events[0].type: must be one of buy, sell, short, cover, sell_option, buy_option, deposit, withdraw")
        self.assertEqual(bad(day(events=[event("deposit", 1, amount=5), event("deposit", 1, amount=5)])), "events[1]: duplicate seq")

    def test_start_stock_price_is_checked_and_ignored(self) -> None:
        self.assertEqual(stock_req([stock("XYZ", 1000, price=1)], {"XYZ": 20}), dec("5000"))
        self.assertEqual(bad(with_positions([stock("XYZ", 5, price=0)])), "start.positions[0].price: must be above 0")

    def test_declarations_must_agree(self) -> None:
        events = [event("buy", 1, symbol="XYZ", qty=1, price=100, margin_eligible=False)]
        self.assertEqual(bad(with_positions([stock("XYZ", 1)], events=events)), "events[0]: margin_eligible differs from an earlier declaration of XYZ")
        doc = with_positions([opt("C1", "call", 100, 1, "1")], events=[event("buy_option", 1, **opt("C1", "call", 105, 1, "1"))])
        self.assertEqual(bad(doc), "events[0]: strike differs from an earlier declaration of C1")

    def test_too_many_unordered_events(self) -> None:
        events = [event("deposit", i, amount=1, order_known=False) for i in range(1, 8)]
        self.assertEqual(bad(day(events=events)), "events: more than 6 events in a row with order_known false")
        self.assertEqual(bad(day(events=events[:6])), "NO ERROR")
        spread = [event("deposit", i, amount=1, order_known=i % 6 == 0) for i in range(1, 41)]
        self.assertEqual(bad(day(events=spread)), "events: more than 30 events with order_known false")
        self.assertEqual(bad(day(events=spread[:36])), "NO ERROR")

    def test_file_errors(self) -> None:
        self.assertEqual(run(["a"], {"a": bytes([255, 254])}), (2, "", "error: a: not valid UTF-8" + NL))
        self.assertEqual(run(["a"], {"a": b"x" * 1000001}), (2, "", "error: a: larger than 1000000 bytes" + NL))
        self.assertEqual(run(["b"], {"a": b"{}"}), (2, "", "error: b: cannot read file" + NL))
        self.assertEqual(run(["a"], {"a": b"{"}), (2, "", "error: a: invalid JSON" + NL))

    def test_usage_errors(self) -> None:
        for argv in ([], ["--bogus"], [""], ["--json"], ["--json", "--json", "a"]):
            self.assertEqual(run(argv, {"a": b"{}"}), (2, "", "error: expected [--json] FILE..." + NL))


class CliTests(unittest.TestCase):
    def test_cli_clean_sample_exit_0(self) -> None:
        self.assertEqual(sample("valid.json"), (0, "files: 1, events: 2, errors: 0, warnings: 0" + NL, ""))

    def test_cli_drift_sample_exit_1(self) -> None:
        code, out, err = sample("fail.json")
        self.assertEqual((code, err), (1, ""))
        self.assertIn("fail.json:day maintenance error: requirement stated 3000.00, expected 5000.00", out)
        self.assertTrue(out.endswith("files: 1, events: 2, errors: 2, warnings: 1" + NL))

    def test_json_output(self) -> None:
        code, out, err = run_doc(read_sample("fail.json"), ["--json"])
        self.assertEqual((code, err), (1, ""))
        data = json.loads(out)
        self.assertEqual((data["files"], data["events"], data["errors"], data["warnings"]), (1, 2, 2, 1))
        self.assertEqual(data["findings"][0], {"check": "maintenance", "file": "t.json", "message": "requirement stated 3000.00, expected 5000.00", "severity": "error", "where": "day"})

    def test_output_is_ascii_and_files_are_counted(self) -> None:
        odd = chr(233) + ".json"
        doc = json.dumps(day()).encode()
        self.assertEqual(run([odd, odd], {odd: doc}), (0, "files: 2, events: 0, errors: 0, warnings: 0" + NL, ""))
        self.assertEqual(run([odd], {})[2], "error: ?.json: cannot read file" + NL)


if __name__ == "__main__":
    unittest.main()

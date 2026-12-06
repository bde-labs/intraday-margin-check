import json
import unittest
from typing import Any, Dict, List

from intraday_margin_check.checks import audit
from intraday_margin_check.deadlines import deadlines
from intraday_margin_check.replay import replay
from tests.helpers import bad, day, dec, event, kinds, load, opt, read_sample, run, run_doc, sample, stock, with_positions
from tests.helpers import NL

POL = {"deposits_at_start": True, "closing_at_start": True, "spread_legs_simultaneous": True}


def buy(seq: int, qty: int, **extra: Any) -> Dict[str, Any]:
    return event("buy", seq, symbol="XYZ", qty=qty, price=100, **extra)


def deposit(seq: int, amount: int, **extra: Any) -> Dict[str, Any]:
    return event("deposit", seq, amount=amount, **extra)


def result(doc: Dict[str, Any]) -> Dict[str, Any]:
    return replay(load(doc))


def messages(doc: Dict[str, Any]) -> List[str]:
    return [f.message for f in audit(load(doc))]


class ReplayTests(unittest.TestCase):
    def test_iml_replay_two_buys(self) -> None:
        res = result(day(events=[buy(1, 300), buy(2, 200)]))
        self.assertEqual(res["imls"], {1: dec("2500"), 2: dec("-2500")})
        self.assertEqual(res["deficit"], dec("2500"))

    def test_unknown_order_worst_case(self) -> None:
        events = [buy(1, 500, order_known=False), deposit(2, 3000, order_known=False)]
        res = result(day(events=events))
        self.assertEqual(res["deficit"], dec("2500"))
        self.assertEqual(res["imls"], {1: dec("-2500"), 2: dec("500")})

    def test_known_order_is_not_reordered(self) -> None:
        res = result(day(events=[deposit(1, 3000), buy(2, 500)]))
        self.assertEqual(res["deficit"], dec("0"))
        self.assertEqual(res["imls"], {1: dec("13000"), 2: dec("500")})

    def test_unordered_block_tries_every_order_and_ties_keep_file_order(self) -> None:
        events = [buy(1, 200, order_known=False), buy(2, 300, order_known=False), deposit(3, 2000, order_known=False)]
        res = result(day(events=events))
        self.assertEqual(res["deficit"], dec("2500"))
        self.assertEqual(res["imls"], {1: dec("5000"), 2: dec("-2500"), 3: dec("-500")})

    def test_deposits_at_start_policy(self) -> None:
        events = [buy(1, 500), deposit(2, 3000)]
        self.assertEqual(result(day(events=events))["deficit"], dec("2500"))
        res = result(day(events=events, policy={"deposits_at_start": True}))
        self.assertEqual(res["deficit"], dec("0"))
        self.assertEqual(res["imls"], {1: dec("500"), 2: dec("13000")})

    def test_closing_at_start_policy(self) -> None:
        doc = with_positions([stock("XYZ", 100)], cash=-4000, events=[buy(1, 200), event("sell", 2, symbol="XYZ", qty=100, price=100)])
        plain = result(doc)
        self.assertEqual((plain["deficit"], plain["imls"][1], plain["imls"][2]), (dec("1500"), dec("-1500"), dec("1000")))
        doc["policy"] = {"closing_at_start": True}
        fixed = result(doc)
        self.assertEqual((fixed["deficit"], fixed["imls"][1], fixed["imls"][2]), (dec("0"), dec("1000"), dec("6000")))

    def test_sale_of_a_position_opened_today_is_not_closing_at_start(self) -> None:
        doc = day(events=[buy(1, 200), event("sell", 2, symbol="XYZ", qty=100, price=100)], policy={"closing_at_start": True})
        self.assertEqual(result(doc)["imls"], {1: dec("5000"), 2: dec("7500")})

    def test_spread_legs_simultaneous_policy(self) -> None:
        legs = [event("sell_option", 1, **opt("P95", "put", 95, 1, "2.00", spread_id="s")), event("buy_option", 2, **opt("P90", "put", 90, 1, "0.50", spread_id="s"))]
        plain = result(day(start={"cash": 1000, "positions": []}, events=legs))
        self.assertEqual((plain["deficit"], plain["imls"]), (dec("700"), {1: dec("-700"), 2: dec("450")}))
        merged = result(day(start={"cash": 1000, "positions": []}, events=legs, policy={"spread_legs_simultaneous": True}))
        self.assertEqual((merged["deficit"], merged["imls"]), (dec("0"), {1: dec("450"), 2: dec("450")}))

    def test_spread_open_and_close_stay_separate_steps(self) -> None:
        events = [
            event("sell_option", 1, **opt("P95", "put", 95, 1, "2.00", spread_id="s")),
            event("buy_option", 2, **opt("P90", "put", 90, 1, "0.50", spread_id="s")),
            event("buy_option", 3, **opt("P95", "put", 95, 1, "2.00", spread_id="s")),
            event("sell_option", 4, **opt("P90", "put", 90, 1, "0.50", spread_id="s")),
        ]
        res = result(day(start={"cash": 0, "positions": []}, events=events, policy={"spread_legs_simultaneous": True}))
        self.assertEqual(res["deficit"], dec("550"))
        self.assertEqual(res["imls"], {1: dec("-550"), 2: dec("-550"), 3: dec("0"), 4: dec("0")})

    def test_inherited_spread_id_groups_close_legs(self) -> None:
        positions = [
            opt("P95", "put", 95, -1, "2.00", spread_id="s"),
            opt("P90", "put", 90, 1, "0.50", spread_id="s"),
        ]
        events = [
            event("sell_option", 1, **opt("P90", "put", 90, 1, "0.50")),
            event("buy_option", 2, **opt("P95", "put", 95, 1, "2.00")),
        ]
        res = result(day(start={"cash": 1000, "positions": positions}, events=events, policy={"spread_legs_simultaneous": True}))
        self.assertEqual(res["deficit"], dec("0"))
        self.assertEqual(res["imls"][1], res["imls"][2])

    def test_extreme_decimal_exponent_is_input_error(self) -> None:
        self.assertEqual(bad(day(start={"cash": "1e9999999", "positions": []})), "start.cash: above 10^12")
        self.assertEqual(bad(day(start={"cash": "-1e9999999", "positions": []})), "start.cash: above 10^12")
        self.assertEqual(bad('{"start": {"cash": 1e10000000000000000000, "positions": []}}'), "invalid JSON")
        code, out, err = run(["bad.json", "ok.json"], {
            "bad.json": json.dumps(day(start={"cash": "1e9999999", "positions": []})).encode(),
            "ok.json": json.dumps(day()).encode(),
        })
        self.assertEqual((code, out), (2, ""))
        self.assertEqual(err, "error: bad.json: start.cash: above 10^12" + NL)

    def test_spread_open_and_reverse_order_close_stay_separate_steps(self) -> None:
        events = [
            event("sell_option", 1, **opt("P95", "put", 95, 1, "2.00", spread_id="s")),
            event("buy_option", 2, **opt("P90", "put", 90, 1, "0.50", spread_id="s")),
            event("sell_option", 3, **opt("P90", "put", 90, 1, "0.50", spread_id="s")),
            event("buy_option", 4, **opt("P95", "put", 95, 1, "2.00", spread_id="s")),
        ]
        res = result(day(start={"cash": 0, "positions": []}, events=events, policy={"spread_legs_simultaneous": True}))
        self.assertEqual(res["deficit"], dec("550"))
        self.assertEqual(res["imls"], {1: dec("-550"), 2: dec("-550"), 3: dec("0"), 4: dec("0")})

    def test_deposits_at_start_preserves_unordered_boundaries(self) -> None:
        events: List[Dict[str, Any]] = []
        seq = 1
        for _ in range(30):
            events.append(buy(seq, 10, order_known=False))
            seq += 1
            events.append(deposit(seq, 100, order_known=True))
            seq += 1
        res = result(day(events=events, policy={"deposits_at_start": True}))
        self.assertEqual(res["deficit"], dec("0"))
        self.assertEqual(res["imls"][59], dec("5500"))

    def test_closing_at_start_preserves_unordered_boundaries(self) -> None:
        events = [
            buy(1, 200, order_known=False),
            event("sell", 2, symbol="XYZ", qty=100, price=100, order_known=True),
            event("sell", 3, symbol="XYZ", qty=200, price=100, order_known=False),
        ]
        doc = with_positions([stock("XYZ", 100)], cash=-4000, events=events, policy={"closing_at_start": True})
        res = result(doc)
        self.assertEqual(res["deficit"], dec("0"))
        self.assertEqual((res["imls"][1], res["imls"][2], res["imls"][3]), (dec("1000"), dec("6000"), dec("6000")))

    def test_withdrawal_can_create_a_deficit(self) -> None:
        res = result(day(events=[event("withdraw", 1, amount=12000)]))
        self.assertEqual((res["deficit"], res["imls"]), (dec("2000"), {1: dec("-2000")}))

    def test_event_that_raises_iml_never_counts(self) -> None:
        doc = with_positions([stock("XYZ", -100)], cash=10000, events=[deposit(1, 1000)])
        res = result(doc)
        self.assertEqual((res["deficit"], res["imls"]), (dec("0"), {1: dec("-2000")}))

    def test_events_without_seq_are_replayed_but_not_reported(self) -> None:
        res = result(day(events=[buy(None, 300), buy(2, 200)]))
        self.assertEqual((res["deficit"], res["imls"]), (dec("2500"), {2: dec("-2500")}))

    def test_stated_replay_mismatches(self) -> None:
        stated = {"imls": [{"after_seq": 1, "iml": 2500}, {"after_seq": 2, "iml": -2000}], "deficit": 2000}
        found = audit(load(day(events=[buy(1, 300), buy(2, 200)], stated=stated)))
        self.assertEqual(kinds(found), [("2", "iml-replay", "error"), ("day", "iml-replay", "error")])
        self.assertEqual([f.message for f in found], ["iml stated -2000.00, expected -2500.00", "deficit stated 2000.00, expected 2500.00"])


class DeadlineTests(unittest.TestCase):
    HOLIDAYS = ["2026-12-25", "2027-01-01"]

    def test_15th_business_day_expiry_with_holiday(self) -> None:
        doc = day(date="2026-12-14", holidays=self.HOLIDAYS, stated={"expires_after": "2027-01-04"})
        self.assertEqual(messages(doc), ["expires_after stated 2027-01-04, expected 2027-01-06"])
        doc["stated"] = {"expires_after": "2027-01-06"}
        self.assertEqual(messages(doc), [])
        self.assertEqual(deadlines(load(day(date="2026-12-14")), dec("0"), dec("1"))["expires_after"].isoformat(), "2027-01-04")

    def test_freeze_test_date_is_fifth_business_day_after_date(self) -> None:
        doc = day(date="2026-12-14", stated={"freeze_test_date": "2026-12-20"})
        self.assertEqual(messages(doc), ["freeze_test_date stated 2026-12-20, expected 2026-12-21"])
        self.assertEqual(deadlines(load(day(date="2026-12-14", holidays=["2026-12-16"])), dec("0"), dec("1"))["freeze_test_date"].isoformat(), "2026-12-22")

    def test_de_minimis_lesser_of_5pct_or_1000(self) -> None:
        data = load(day())
        self.assertTrue(deadlines(data, dec("500"), dec("10000"))["de_minimis"])
        self.assertFalse(deadlines(data, dec("501"), dec("10000"))["de_minimis"])
        self.assertTrue(deadlines(data, dec("1000"), dec("100000"))["de_minimis"])
        self.assertFalse(deadlines(data, dec("1001"), dec("100000"))["de_minimis"])
        self.assertFalse(deadlines(data, dec("1"), dec("-50"))["de_minimis"])
        self.assertTrue(deadlines(data, dec("0"), dec("-50"))["de_minimis"])

    def test_freeze_needs_a_deficit_above_de_minimis_and_too_few_deposits(self) -> None:
        small = load(day())
        self.assertTrue(deadlines(small, dec("2500"), dec("10000"))["freeze"])
        self.assertFalse(deadlines(small, dec("400"), dec("10000"))["freeze"])
        self.assertFalse(deadlines(small, dec("0"), dec("10000"))["freeze"])
        funded = load(day(net_deposits_by_day5="2500"))
        self.assertFalse(deadlines(funded, dec("2500"), dec("10000"))["freeze"])
        part = load(day(net_deposits_by_day5="2499.99"))
        self.assertTrue(deadlines(part, dec("2500"), dec("10000"))["freeze"])

    def test_stated_flags_are_compared(self) -> None:
        doc = day(events=[buy(1, 300), buy(2, 200)], stated={"de_minimis": True, "freeze": False})
        self.assertEqual(messages(doc), ["de_minimis stated true, expected false", "freeze stated false, expected true"])

    def test_prior_deficit_status_lines(self) -> None:
        prior = [
            {"date": "2026-11-25", "amount": 800, "satisfied_by": 800},
            {"date": "2026-11-23", "amount": 300, "satisfied_by": 100},
            {"date": "2026-10-01", "amount": 300, "satisfied_by": 0},
        ]
        found = audit(load(day(holidays=["2026-11-26"], prior_deficits=prior)))
        self.assertEqual(kinds(found), [("2026-11-25", "deficit-deadlines", "info"), ("2026-11-23", "deficit-deadlines", "info"), ("2026-10-01", "deficit-deadlines", "info")])
        self.assertEqual(found[0].message, "deficit of 800.00: satisfied by net deposits of 800.00")
        self.assertEqual(found[1].message, "deficit of 300.00: outstanding until close of business 2026-12-15")
        self.assertEqual(found[2].message, "deficit of 300.00: expired after 2026-10-22")

    def test_one_deposit_satisfies_several_deficits(self) -> None:
        prior = [{"date": "2026-11-25", "amount": 500, "satisfied_by": 800}, {"date": "2026-11-24", "amount": 700, "satisfied_by": 800}]
        found = messages(day(holidays=["2026-11-26"], prior_deficits=prior))
        self.assertEqual(found, ["deficit of 500.00: satisfied by net deposits of 800.00", "deficit of 700.00: satisfied by net deposits of 800.00"])

    def test_prior_deficit_must_be_an_earlier_business_day(self) -> None:
        prior = [{"date": "2026-11-30", "amount": 5, "satisfied_by": 0}]
        self.assertEqual(bad(day(prior_deficits=prior)), "prior_deficits[0]: date must be an earlier business day")
        prior = [{"date": "2026-11-28", "amount": 5, "satisfied_by": 0}]
        self.assertEqual(bad(day(prior_deficits=prior)), "prior_deficits[0]: date must be an earlier business day")

    def test_legacy_pdt_house_after_removal_is_info(self) -> None:
        found = audit(load(day(regime="legacy_pdt_house")))
        self.assertEqual(kinds(found), [("day", "deficit-deadlines", "info")])
        self.assertEqual(found[0].message, "pattern day trader limits are a house rule after 2026-06-04, never a FINRA rule")
        self.assertEqual(audit(load(day(regime="legacy_pdt_house", date="2026-06-03"))), [])
        self.assertEqual(audit(load(day(regime="intraday_4210"))), [])

    def test_legacy_pdt_after_2026_06_04_warns(self) -> None:
        found = audit(load(day(stated={"rule_cited": "FINRA PDT rule"})))
        self.assertEqual(kinds(found), [("day", "deficit-deadlines", "warning")])
        self.assertEqual(found[0].message, "rule_cited names the FINRA pattern day trader rule, which has not applied since 2026-06-04")
        self.assertEqual(audit(load(day(date="2026-06-03", stated={"rule_cited": "FINRA PDT rule"}))), [])
        self.assertEqual(audit(load(day(stated={"rule_cited": "FINRA 4210(d)(2)"}))), [])


class ReplayCliTests(unittest.TestCase):
    def test_cli_replay_valid_sample_exit_0(self) -> None:
        code, out, err = sample("replay_valid.json")
        self.assertEqual((code, err), (0, ""))
        self.assertTrue(out.endswith("files: 1, events: 2, errors: 0, warnings: 0" + NL))
        self.assertIn("deficit of 800.00: satisfied by net deposits of 800.00", out)

    def test_cli_replay_fail_sample_exit_1(self) -> None:
        code, out, err = sample("replay_fail.json")
        self.assertEqual((code, err), (1, ""))
        self.assertTrue(out.endswith("files: 1, events: 2, errors: 4, warnings: 1" + NL))
        self.assertIn("replay_fail.json:2 iml-replay error: iml stated -2000.00, expected -2500.00", out)

    def test_json_output_for_replay_sample(self) -> None:
        code, out, err = run_doc(read_sample("replay_fail.json"), ["--json"])
        self.assertEqual((code, err), (1, ""))
        data = json.loads(out)
        self.assertEqual((data["errors"], data["warnings"]), (4, 1))
        self.assertEqual(sorted({r["check"] for r in data["findings"]}), ["deficit-deadlines", "iml-replay"])


if __name__ == "__main__":
    unittest.main()

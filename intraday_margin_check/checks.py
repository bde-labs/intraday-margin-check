from typing import Any, Dict, List

from .deadlines import EXPIRY_DAYS, deadlines
from .model import PDT_REMOVED, Finding, business_day_after, cents, money
from .replay import replay
from .state import final_account


def add(out: List[Finding], where: str, check: str, severity: str, message: str) -> None:
    out.append(Finding(where, check, severity, message))


def margin_findings(data: Dict[str, Any]) -> List[Finding]:
    out: List[Finding] = []
    stated = data["stated"]
    acct = final_account(data)
    want = acct.stock_requirement()
    if "requirement" in stated and cents(stated["requirement"]) != cents(want):
        add(out, "day", "maintenance", "error", "requirement stated " + money(stated["requirement"]) + ", expected " + money(want))
    warn: List[Finding] = []
    want = acct.option_requirement(warn)
    out.extend(warn)
    if "option_requirement" in stated and cents(stated["option_requirement"]) != cents(want):
        add(out, "day", "option-margin", "error", "option_requirement stated " + money(stated["option_requirement"]) + ", expected " + money(want))
    return out


def replay_findings(data: Dict[str, Any]) -> List[Finding]:
    out: List[Finding] = []
    stated = data["stated"]
    res = replay(data)
    for s in stated["imls"]:
        want = res["imls"][s["after_seq"]]
        if cents(s["iml"]) != cents(want):
            add(out, str(s["after_seq"]), "iml-replay", "error", "iml stated " + money(s["iml"]) + ", expected " + money(want))
    if "deficit" in stated and cents(stated["deficit"]) != cents(res["deficit"]):
        add(out, "day", "iml-replay", "error", "deficit stated " + money(stated["deficit"]) + ", expected " + money(res["deficit"]))
    return out


def deadline_findings(data: Dict[str, Any]) -> List[Finding]:
    out: List[Finding] = []
    stated = data["stated"]
    deficit = replay(data)["deficit"]
    want = deadlines(data, deficit, final_account(data).equity())
    for key in ("expires_after", "freeze_test_date"):
        if key in stated and stated[key] != want[key]:
            add(out, "day", "deficit-deadlines", "error", key + " stated " + stated[key].isoformat() + ", expected " + want[key].isoformat())
    for key in ("de_minimis", "freeze"):
        if key in stated and stated[key] != want[key]:
            add(out, "day", "deficit-deadlines", "error", key + " stated " + str(stated[key]).lower() + ", expected " + str(want[key]).lower())
    for p in data["prior"]:
        expiry = business_day_after(p["date"], EXPIRY_DAYS, data["holidays"])
        if p["satisfied_by"] >= p["amount"]:
            status = "satisfied by net deposits of " + money(p["satisfied_by"])
        elif data["date"] > expiry:
            status = "expired after " + expiry.isoformat()
        else:
            status = "outstanding until close of business " + expiry.isoformat()
        add(out, p["date"].isoformat(), "deficit-deadlines", "info", "deficit of " + money(p["amount"]) + ": " + status)
    after_removal = data["date"] >= PDT_REMOVED
    if data["regime"] == "legacy_pdt_house" and after_removal:
        add(out, "day", "deficit-deadlines", "info", "pattern day trader limits are a house rule after " + PDT_REMOVED.isoformat() + ", never a FINRA rule")
    if after_removal and "pdt" in stated.get("rule_cited", "").lower():
        add(out, "day", "deficit-deadlines", "warning", "rule_cited names the FINRA pattern day trader rule, which has not applied since " + PDT_REMOVED.isoformat())
    return out


def audit(data: Dict[str, Any]) -> List[Finding]:
    return margin_findings(data) + replay_findings(data) + deadline_findings(data)

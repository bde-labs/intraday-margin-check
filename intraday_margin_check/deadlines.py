from datetime import date
from decimal import Decimal
from typing import Any, Dict

from .model import business_day_after

EXPIRY_DAYS = 15
FREEZE_TEST_DAYS = 5
DE_MINIMIS_PCT = Decimal("0.05")
DE_MINIMIS_CAP = Decimal(1000)


def deadlines(data: Dict[str, Any], deficit: Decimal, equity: Decimal) -> Dict[str, Any]:
    day: date = data["date"]
    limit = max(Decimal(0), min(DE_MINIMIS_PCT * equity, DE_MINIMIS_CAP))
    de_minimis = deficit <= limit
    return {
        "expires_after": business_day_after(day, EXPIRY_DAYS, data["holidays"]),
        "freeze_test_date": business_day_after(day, FREEZE_TEST_DAYS, data["holidays"]),
        "de_minimis": de_minimis,
        "freeze": deficit > 0 and not de_minimis and data["net_deposits"] < deficit,
    }

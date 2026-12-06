# intraday-margin-check

Recheck one account-day of margin arithmetic against the FINRA Rule 4210 minimums.

[![Checks](https://github.com/bde-labs/intraday-margin-check/actions/workflows/checks.yml/badge.svg)](https://github.com/bde-labs/intraday-margin-check/actions/workflows/checks.yml) ![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-blue) ![Zero Dependencies](https://img.shields.io/badge/dependencies-none-brightgreen) ![MIT License](https://img.shields.io/badge/license-MIT-green)

## Quickstart

Run directly with `uvx` or install with `pipx` (Python 3.9+, zero dependencies):

```sh
# Run without installing. Pass a file on your machine.
uvx --from git+https://github.com/bde-labs/intraday-margin-check intraday-margin-check path/to/day.json

# Or install as a CLI command, then pass a local file
pipx install git+https://github.com/bde-labs/intraday-margin-check
intraday-margin-check path/to/day.json

# Or clone the repository and run the module
git clone https://github.com/bde-labs/intraday-margin-check.git && cd intraday-margin-check
python3 -B -m intraday_margin_check samples/valid.json
```

A clean run of `samples/valid.json` ends with:

```
files: 1, events: 2, errors: 0, warnings: 0
```

An offline tool that rechecks the arithmetic of one day of margin-account activity against the FINRA Rule 4210 minimums that replaced the pattern day trader rule on 2026-06-04 (Regulatory Notice 26-10; firms may phase in until 2027-10-20). It reads one JSON file per account-day and prints findings. It makes no network calls and writes no files.

This checks arithmetic against FINRA minimums only. A firm may require more (Rule 4210(d)(1)), and exchange option rules can be stricter. It is not advice, and it is not a margin call.

## Run

    python3 -B -m intraday_margin_check [--json] FILE...

Exit 0: no errors. Exit 1: at least one `error` finding. Exit 2: bad usage or unreadable input (message on stderr).

## Checks

- `maintenance`: stock requirement at the file's marks. Long 25% (100% if `margin_eligible` is false); short under $5: the greater of $2.50 a share or 100%; short at $5 and over: the greater of $5 a share or 30%.
- `option-margin`: uncovered short option = premium + 20% of the underlying - out-of-the-money amount, floored at premium + 10% of the underlying (calls) or of the strike (puts); short straddles at the greater side plus the other side's value; spreads (legs with the same `spread_id`) at the lesser of the uncovered requirement and the maximum potential loss, plus the longs at 100%. A spread that fails any condition (a) to (e) of 4210(f)(2)(A)(xxxii) gets one `warning` per failed condition and its shorts are margined uncovered. A long listed option with more than nine months to expiry needs 75% of its value, else 100%.
- `iml-replay`: recomputes the intraday margin level (IML = equity - stock requirement - option requirement) after every event that lowers it. The deficit is the most negative of those levels, or 0. `policy` follows 4210(d)(2)(B): `deposits_at_start` and `closing_at_start` move deposits, withdrawals and closing trades of start-of-day positions into one opening step; `spread_legs_simultaneous` merges the legs of a spread into one step. For events marked `order_known: false` (at most 6 in a row) every order is tried and the one with the highest deficit is used; ties keep file order. Stated `imls` and `deficit` that differ are an `error`.
- `deficit-deadlines`: a deficit expires after the close of business on the 15th business day after `date` (`holidays` are skipped); the freeze test date is the 5th business day; it is de minimis when at most the lesser of 5% of end-of-day equity or $1,000; a freeze is flagged when the deficit is above de minimis and `net_deposits_by_day5` is below it. Each `prior_deficits` entry gets an `info` line (satisfied when `satisfied_by` covers `amount`, else outstanding or expired). With regime `legacy_pdt_house` on or after 2026-06-04 an `info` line says pattern day trader limits are a house rule; a `rule_cited` that names PDT on or after that date is a `warning`. Stated dates and flags that differ are an `error`.

## Input

See `samples/valid.json` and `samples/replay_valid.json`. Marks value every position; event prices only move cash. A `stated` object holds the numbers under review (`requirement`, `option_requirement`, `imls`, `deficit`, `expires_after`, `freeze_test_date`, `de_minimis`, `freeze`, `rule_cited`); a difference of one cent or more is an `error`.

## Contributing

Bug reports and sanitized fixtures are welcome. Open an [issue](https://github.com/bde-labs/intraday-margin-check/issues) or start a [discussion](https://github.com/bde-labs/intraday-margin-check/discussions). Run `bash check` from the repository root to verify all tests offline.

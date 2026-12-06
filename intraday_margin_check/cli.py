import json
import sys
from typing import Any, Callable, Dict, List, Optional

from .checks import audit
from .load import load_day, read_text
from .model import MAX_BYTES, NL, InputError

USAGE = "error: expected [--json] FILE..."


def read_file(path: str) -> bytes:
    with open(path, "rb") as fh:
        return fh.read(MAX_BYTES + 1)


def ascii_text(value: str) -> str:
    return "".join(ch if 32 <= ord(ch) < 127 else "?" for ch in value)


def main(argv: List[str], read: Optional[Callable[[str], bytes]] = None) -> int:
    reader = read or read_file
    as_json = False
    paths: List[str] = []
    for a in argv:
        if a == "--json" and not as_json:
            as_json = True
        elif a.startswith("--") or a == "":
            sys.stderr.write(USAGE + NL)
            return 2
        else:
            paths.append(a)
    if not paths:
        sys.stderr.write(USAGE + NL)
        return 2
    rows: List[Dict[str, Any]] = []
    events = 0
    for p in paths:
        try:
            data = load_day(read_text(reader(p), MAX_BYTES))
        except OSError:
            sys.stderr.write("error: " + ascii_text(p) + ": cannot read file" + NL)
            return 2
        except InputError as exc:
            sys.stderr.write("error: " + ascii_text(p) + ": " + ascii_text(str(exc)) + NL)
            return 2
        events += len(data["events"])
        for f in audit(data):
            rows.append({"file": p, "where": f.where, "check": f.check, "severity": f.severity, "message": f.message})
    errors = sum(1 for r in rows if r["severity"] == "error")
    warnings = sum(1 for r in rows if r["severity"] == "warning")
    if as_json:
        print(json.dumps({"findings": rows, "files": len(paths), "events": events, "errors": errors, "warnings": warnings}, sort_keys=True))
    else:
        for r in rows:
            print(ascii_text(r["file"] + ":" + r["where"] + " " + r["check"] + " " + r["severity"] + ": " + r["message"]))
        print("files: " + str(len(paths)) + ", events: " + str(events) + ", errors: " + str(errors) + ", warnings: " + str(warnings))
    return 1 if errors else 0

def main_cli():
    import sys
    return main(sys.argv[1:])

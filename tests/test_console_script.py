"""Smoke test for the packaged console script."""
COMMAND = 'intraday-margin-check'
SPEC = 'intraday_margin_check.cli:main_cli'
SAMPLE = 'samples/valid.json'
NEEDLE = 'files: 1, events: 2, errors: 0, warnings: 0'
BAD_NEEDLE = 'error: expected [--json] FILE...'

import importlib
import inspect
import io
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def project_scripts(path):
    found = {}
    in_scripts = False
    for raw in Path(path).read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if line.startswith("[") and line.endswith("]"):
            in_scripts = line == "[project.scripts]"
            continue
        if not in_scripts or not line or line.startswith("#"):
            continue
        script_name, value = line.split("=", 1)
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        found[script_name.strip()] = value
    return found


def load_entry(spec):
    module_name, func_name = spec.split(":")
    module = importlib.import_module(module_name)
    return getattr(module, func_name)


def invoke(func, argv):
    out = io.StringIO()
    err = io.StringIO()
    saved = sys.argv
    sys.argv = list(argv)
    try:
        with redirect_stdout(out), redirect_stderr(err):
            try:
                code = func()
            except SystemExit as exc:
                code = exc.code if isinstance(exc.code, int) else 1
    finally:
        sys.argv = saved
    return code, out.getvalue(), err.getvalue()


def load_checked(command, spec):
    scripts = project_scripts(ROOT / "pyproject.toml")
    if scripts != {command: spec}:
        raise AssertionError(scripts)
    func = load_entry(spec)
    required = [
        item for item in inspect.signature(func).parameters.values()
        if item.default is inspect.Parameter.empty
        and item.kind in (
            inspect.Parameter.POSITIONAL_ONLY,
            inspect.Parameter.POSITIONAL_OR_KEYWORD,
        )
    ]
    if required:
        raise AssertionError(required)
    return func


class ConsoleScriptTest(unittest.TestCase):
    def test_packaged_command_runs_sample(self):
        func = load_checked(COMMAND, SPEC)
        sample = ROOT / SAMPLE
        prefix = []
        code, out, err = invoke(func, [COMMAND, *prefix, str(sample)])
        self.assertEqual(code, 0, err)
        self.assertIn(NEEDLE, out)
        bad, _out, err = invoke(func, [COMMAND, "--bogus"])
        self.assertEqual(bad, 2, err)
        self.assertIn(BAD_NEEDLE, err)


if __name__ == "__main__":
    unittest.main()

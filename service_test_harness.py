"""Process-per-module unittest execution for ordered inventories."""

from concurrent.futures import ThreadPoolExecutor
import contextlib
from itertools import groupby
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

MODULE = re.compile(r"test_[a-z][a-z0-9_]*\Z")
TEST_ID = re.compile(r"test_[A-Za-z0-9_]+(?:\.[A-Za-z_][A-Za-z0-9_]*)+\Z")
HOOK_ID = re.compile(
    r"(setUpClass|tearDownClass|setUpModule|tearDownModule) \(([^()]+)\)"
)
MAX_BAD_IDS = 20


class CountingResult(unittest.TestResult):
    def __init__(self):
        super().__init__()
        self.current = None
        self.skipped_started = 0

    def startTest(self, test):
        super().startTest(test)
        self.current = test

    def stopTest(self, test):
        self.current = None
        super().stopTest(test)

    def addSkip(self, test, reason):
        super().addSkip(test, reason)
        if test is self.current:
            self.skipped_started += 1


def safe_id(test, module):
    raw = test.id()
    hook = HOOK_ID.fullmatch(raw)
    if hook:
        value = f"{hook[2]}.{hook[1]}"
    else:
        value = raw.split(" (", 1)[0].split("[", 1)[0]
    return value if len(value) <= 200 and TEST_ID.fullmatch(value) else f"{module}.<id-onbeschikbaar>"


def execute_one(module, catalog):
    if not MODULE.fullmatch(module) or not (catalog / (module + ".py")).is_file():
        return {"status": "missing", "run": 0}
    # Child-only: unittest imports modules into process-wide state.
    sys.path.insert(0, str(catalog))
    loader = unittest.TestLoader()
    result = CountingResult()
    with open(os.devnull, "w", encoding="utf-8") as sink:
        with contextlib.redirect_stdout(sink), contextlib.redirect_stderr(sink):
            suite = loader.loadTestsFromName(module)
            suite.run(result)

    bad = [("failure", test) for test, _ in result.failures]
    bad += [("error", test) for test, _ in result.errors]
    bad += [("unexpected_success", test) for test in result.unexpectedSuccesses]
    ok = not loader.errors and result.testsRun > result.skipped_started and result.wasSuccessful()
    return {
        "status": "success" if ok else "failure",
        "run": result.testsRun,
        "skipped": result.skipped_started,
        "failures": len(result.failures),
        "errors": len(result.errors),
        "load_errors": len(loader.errors),
        "bad_tests": [
            {"kind": kind, "id": safe_id(test, module)}
            for kind, test in bad[:MAX_BAD_IDS]
        ],
        "bad_tests_omitted": max(0, len(bad) - MAX_BAD_IDS),
    }


def child_result(module, catalog, seconds, *, state=None):
    env = None
    if state is not None:
        env = os.environ.copy()
        for key in ("HOME", "TMPDIR", "TMP", "TEMP", "XDG_CACHE_HOME", "XDG_CONFIG_HOME",
                    "XDG_DATA_HOME", "XDG_STATE_HOME", "XDG_RUNTIME_DIR"):
            env[key] = str(state)
    command = [
        sys.executable, "-B", str(Path(__file__).resolve()),
        str(catalog), module,
    ]
    with tempfile.TemporaryFile() as output:
        try:
            child = subprocess.run(
                command, cwd=state or catalog, env=env, stdout=output, stderr=subprocess.DEVNULL,
                timeout=seconds, check=False,
            )
        except subprocess.TimeoutExpired:
            return {"status": "timeout", "run": 0}
        except OSError:
            return {"status": "child_error", "run": 0}
        output.seek(0, os.SEEK_END)
        output.seek(max(0, output.tell() - 16384))
        lines = output.read().splitlines()
    try:
        row = json.loads(lines[-1])
        if (not isinstance(row, dict)
                or row.get("status") not in {"success", "failure", "missing"}
                or type(row.get("run")) is not int
                or (child.returncode == 0) != (row["status"] == "success")
                or (row["status"] == "success" and row["run"] <= row.get("skipped", 0))):
            raise ValueError("invalid child result")
        return row
    except (ValueError, IndexError, TypeError):
        return {"status": "child_error", "run": 0}


def run_inventory(names, catalog, seconds=180, *, workers=1, isolated=()):
    """Execute every entry. Unreviewed suites are exclusive barriers."""
    catalog = Path(catalog).resolve()
    names = tuple(names)
    if type(workers) is not int or not 1 <= workers <= 8:
        raise ValueError("workers must be an integer from 1 to 8")
    if type(seconds) is not int or not 1 <= seconds <= 600:
        raise ValueError("timeout must be an integer from 1 to 600 seconds")
    if not names or not all(isinstance(n, str) and MODULE.fullmatch(n) for n in names):
        raise ValueError("expected a nonempty inventory of test module names")
    allowed = frozenset(isolated) if workers > 1 else frozenset()

    def run(name, state=None):
        return {"suite": name, **child_result(name, catalog, seconds, state=state)}

    def fresh(name):
        with tempfile.TemporaryDirectory() as directory:
            return run(name, Path(directory).resolve())

    rows = []
    for separate, group in groupby(names, allowed.__contains__):
        if separate:
            with ThreadPoolExecutor(max_workers=workers) as pool:
                rows.extend(pool.map(fresh, group))
        else:
            rows.extend(map(run, group))
    return rows


if __name__ == "__main__":
    result = execute_one(sys.argv[2], Path(sys.argv[1]))
    print(json.dumps(result, separators=(",", ":")))
    raise SystemExit(0 if result["status"] == "success" else 1)

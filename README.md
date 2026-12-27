# service-test-harness

Run an ordered list of trusted `unittest` modules, each in a fresh interpreter.
Python 3.12+, standard library only at runtime.

```python
from service_test_harness import run_inventory

rows = run_inventory(["test_parse", "test_format", "test_storage"], "tests",
                     seconds=60, workers=2, isolated={"test_parse", "test_format"})
if any(row["status"] != "success" for row in rows):
    raise SystemExit(1)
```

Pass top-level module names (`test_` followed by a lowercase letter and then
lowercase letters, digits or underscores), not paths. Empty inventories and
invalid limits raise `ValueError`. The timeout is per child (1–600 seconds,
default 180). Rows retain input order and include suite, status and run count.
Failures, loader errors, unexpected successes, empty and fully skipped suites
fail the gate. Missing files, timeouts and invalid child output return `missing`,
`timeout` and `child_error` respectively. Other suites still run. Diagnostics
include at most 20 filtered test IDs, not assertion messages or tracebacks.

Serial by default (workers 1–8). Only adjacent entries explicitly reviewed by
the caller and listed in `isolated` may overlap when workers > 1. Each gets a
private working directory, home, temporary and XDG paths. Other entries run
alone in the source directory. This is not a sandbox: source, network and
other environment variables remain shared. Never opt in tests using shared
services, fixed paths, persistent subprocesses or mutable source trees.

Build and test from the repository root:

```sh
python3.12 -m pip wheel --no-deps . -w dist
python3.12 -m pip install --no-deps dist/*.whl
python3.12 -I -m unittest discover -s tests
```

MIT · meneerkrabs

#!/usr/bin/env bash
set -euo pipefail
python3 -m unittest discover -s tests
python3 -m pip wheel --no-deps -w "$OUT" .

#!/usr/bin/env bash
set -euo pipefail

for requirements in images/runtime-security/requirements-*.txt; do
    printf 'Checking %s for Python 3.12\n' "$requirements"
    if grep -Eiq '^[[:space:]]*pip([[:space:]<>=!~;]|\[|$)' "$requirements"; then
        echo "$requirements must use the shared patched pip wheel, not an upstream pip requirement" >&2
        exit 1
    fi
    python3.12 -m pip install --dry-run --ignore-installed --no-deps \
        --only-binary=:all: --python-version 3.12 -r "$requirements"
done

#!/usr/bin/env bash
# Workflow-equivalent portable WSD commands. Run from any directory after
# installing Lua 5.1 (the same apt package used by .github/workflows/check.yml).
set -euo pipefail

root="$(cd "$(dirname "$0")/.." && pwd)"
cd "$root"

lua="${LUA:-}"
if [[ -z "$lua" ]]; then
    lua="$(command -v lua5.1 || command -v lua || true)"
fi
if [[ -z "$lua" ]]; then
    printf 'Lua 5.1 is required for portable WSD suites; set LUA or install lua5.1\n' >&2
    exit 2
fi

python3 -m py_compile tests/wsd_ci.py tests/wsd_ci_selftest.py
python3 tests/wsd_ci_selftest.py
LUA="$lua" python3 tests/wsd_ci.py
#!/usr/bin/env python3
"""Execute the portable synthetic WSD suites used by CI.

Requirements: Python 3's standard library and Lua 5.1. No third-party
packages, network access, private books, credentials, teacher output, or final
labels are needed or read. Set LUA to override the Lua 5.1 executable.

KOReader-native suites are listed separately and are never executed here:
github-hosted runners have no KOReader LuaJIT/setupkoenv runtime, and the
real-book probes additionally require private books and locked manifests.
"""

import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# Verified portable synthetic v2 suites. Keep native-dependent suites out;
# add them to NATIVE_RUNTIME_SUITES instead so they are reported separately.
V2_PORTABLE_LUA_SUITES = (
    "wsd_dispatch_v2",
)
V2_PORTABLE_PYTHON_SUITES = (
    "wsd_study_v2.py",
    "wsd_annotate_v2.py",
    "wsd_evaluate_v2.py",
    "wsd_identity_v2.py",
    "wsd_inventory_v2.py",
    "wsd_weights_v2.py",
    "wsd_coverage_v2.py",
    "wsd_score_v2.py",
    "wsd_native_summary_v2.py",
)

# Run through tests/run.lua so each suite gets the project package path and the
# same temporary LEXIREAD_TEST_DB handling as the normal Lua test runner.
PORTABLE_LUA_SUITES = (
    "lesk",
    "lesk_observer",
    "wsd_tokens",
    "wsd_observer",
    "wsd_inventory",
    "wsd_idf",
    "wsd_signature_idf",
    "wsd_weighted",
    "wsd_policy",
    "wsd_bm25",
    "wsd_cosine",
    "wsd_lexical_data",
    "wsd_collocation",
    "wsd_pos",
    "wsd_native_adapter",
) + V2_PORTABLE_LUA_SUITES

# Pure stdlib/synthetic tests. wsd_score_native.py is deliberately absent.
PORTABLE_PYTHON_SUITES = (
    "test_native_wsd_fixture.py",
    "lesk_evaluate.py",
    "lesk_percentiles.py",
    "lesk_review.py",
    "lesk_sample.py",
    "wsd_ablate.py",
    "wsd_annotate.py",
    "wsd_assemble.py",
    "wsd_compare.py",
    "wsd_corpus.py",
    "wsd_disagreements.py",
    "wsd_export_curves.py",
    "wsd_extra_reserve.py",
    "wsd_final.py",
    "wsd_idf.py",
    "wsd_inventory_guard.py",
    "wsd_lexical.py",
    "wsd_native_summary.py",
    "wsd_realized_split.py",
    "wsd_refresh_reviews.py",
    "wsd_reserve.py",
    "wsd_score.py",
    "wsd_sensitivity.py",
    "wsd_signature_idf.py",
    "wsd_tune.py",
    "wsd_validate_answers.py",
    "wsd_verify_locked_reviews.py",
) + V2_PORTABLE_PYTHON_SUITES

# Native-only suites. These need a configured KOReader LuaJIT runtime
# (setupkoenv); the real-book probes also need private books and locked
# manifests. Run them on the configured native test host, never as portable
# CI passes. wsd_score_v2.py skips its native batch/native parity test unless
# LEXIREAD_KOREADER_RUNTIME points at that runtime.
NATIVE_RUNTIME_SUITES = (
    "tests/lesk_baseline.lua",
    "tests/lesk_native.lua",
    "tests/lesk_stress.lua",
    "tests/wsd_score_native.py",
    "tests/wsd_page_v2.lua",
    "tests/wsd_native_render_v2.lua",
    "tests/wsd_capture_v2.lua",
)


def native_path(value):
    """Translate an MSYS path for native Windows Python, if possible."""
    if os.name != "nt" or not value.startswith("/"):
        return value
    converter = shutil.which("cygpath")
    if converter:
        converted = subprocess.run(
            [converter, "-w", value],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            check=False,
        )
        native = converted.stdout.strip()
        if converted.returncode == 0 and native:
            return native
    # Git Bash and MSYS also expose drive-absolute paths as /c/... .
    if len(value) > 3 and value[0] == "/" and value[1].isalpha() and value[2] == "/":
        candidate = value[1].upper() + ":/" + value[3:]
        if Path(candidate).exists():
            return candidate
    return value


def windows_search_path():
    """Return PATH in the native Windows form (Git Bash uses ``:`` and ``/c``)."""
    value = os.environ.get("PATH", "")
    if not value:
        return value
    converter = shutil.which("cygpath")
    if converter:
        converted = subprocess.run(
            [converter, "-wp", value],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            check=False,
        )
        if converted.returncode == 0 and converted.stdout.strip():
            return converted.stdout.strip()
    entries = []
    for entry in value.split(os.pathsep):
        if not entry:
            continue
        if entry.startswith("/") and ":" in entry:
            entries.extend(part for part in entry.split(":") if part)
        else:
            entries.append(entry)
    return os.pathsep.join(native_path(entry) for entry in entries)


def native_executable(value):
    """Resolve a launcher path for the Python platform.

    Git Bash and MSYS expose Windows executables as ``/c/...`` paths.  Native
    Windows Python cannot spawn those paths, so translate them with cygpath
    before handing the executable to ``subprocess``.
    """
    if os.name != "nt":
        return value
    if Path(value).is_file():
        return value
    resolved = shutil.which(value)
    if resolved:
        return resolved
    resolved = shutil.which(value, path=windows_search_path())
    if resolved:
        return resolved
    native = native_path(value)
    if native != value and Path(native).is_file():
        return native
    return value


def find_lua():
    configured = os.environ.get("LUA")
    if configured:
        return native_executable(configured)
    names = ("lua5.1", "lua")
    for name in names:
        executable = shutil.which(name)
        if executable:
            return executable
    if os.name == "nt":
        # A Git Bash PATH can contain MSYS directories that native Windows
        # Python cannot search.  Search their Windows-native equivalents too.
        search = windows_search_path()
        for name in names:
            executable = shutil.which(name, path=search)
            if executable:
                return executable
    raise SystemExit("Lua 5.1 is required for portable WSD suites; set LUA or install lua5.1")


def selected_suites(variable, default):
    """Select registered portable suites, rejecting native or unknown names."""
    value = os.environ.get(variable)
    if value is None:
        return tuple(default)
    selected = tuple(name.strip() for name in value.split(",") if name.strip())
    allowed = set(default)
    unknown = [name for name in selected if name not in allowed]
    if unknown:
        raise SystemExit(
            "%s contains non-portable or unknown suites: %s"
            % (variable, ", ".join(unknown))
        )
    return selected


def portable_environment(lua):
    """Give child Python suites the resolved Lua launcher and native PATH."""
    if os.name != "nt" or not lua:
        return None
    env = os.environ.copy()
    env["LUA"] = str(lua)
    env["PATH"] = os.pathsep.join(
        [str(Path(lua).parent), windows_search_path()])
    return env


def run(command, *, env=None):
    command = [str(part) for part in command]
    print("+ " + " ".join(command), flush=True)
    subprocess.run(command, cwd=ROOT, check=True, env=env)


def run_lua_suite(lua, suite):
    run([lua, ROOT / "tests" / "run.lua", ROOT, suite],
        env=portable_environment(lua))


def run_python_file(path, lua=None):
    run([sys.executable, path], env=portable_environment(lua))


def require_files(paths):
    missing = [str(path) for path in paths if not path.is_file()]
    if missing:
        raise SystemExit("Missing WSD suite files: " + ", ".join(missing))


def main():
    lua_suites = selected_suites("LEXIREAD_WSD_LUA_SUITES", PORTABLE_LUA_SUITES)
    python_suites = selected_suites("LEXIREAD_WSD_PYTHON_SUITES", PORTABLE_PYTHON_SUITES)
    if not lua_suites and not python_suites:
        raise SystemExit("No WSD suites selected; refusing to report a pass")
    lua = find_lua() if lua_suites or python_suites else None

    print("Native-only suites excluded from this portable job:", flush=True)
    for name in NATIVE_RUNTIME_SUITES:
        print("  " + name, flush=True)

    if lua_suites:
        require_files([ROOT / "tests" / "run.lua"])
        require_files(ROOT / "tests" / (suite + ".lua") for suite in lua_suites)
    if python_suites:
        require_files(ROOT / "tests" / name for name in python_suites)

    print("Portable Lua suites: " + ", ".join(lua_suites), flush=True)
    print("Portable Python suites: " + ", ".join(python_suites), flush=True)
    try:
        for suite in lua_suites:
            run_lua_suite(lua, suite)
        for name in python_suites:
            run_python_file(ROOT / "tests" / name, lua)
    except subprocess.CalledProcessError as error:
        print(
            "FAIL: command exited %d: %s" % (error.returncode, " ".join(map(str, error.cmd))),
            file=sys.stderr,
        )
        return error.returncode if error.returncode and error.returncode > 0 else 1

    print(
        "PASS: %d Lua and %d Python portable synthetic suites"
        % (len(lua_suites), len(python_suites)),
        flush=True,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
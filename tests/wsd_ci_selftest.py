#!/usr/bin/env python3
"""Prove that the WSD CI entrypoint propagates real scorer assertion failures.

For both Lua and Python, this copies a real portable scorer suite to an
isolated temporary root and invokes the production CLI (python tests/wsd_ci.py)
with scoped environment overrides. An unmodified control must exit zero. After
a deliberate scorer assertion is appended, the CLI must exit nonzero and emit
the assertion diagnostic. No tracked test is modified and no private data read.
"""

import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
DIAGNOSTIC = "deliberate scorer assertion failure"

LUA_SUITES_REQUIRED = (
    "wsd_tokens",
    "wsd_policy",
    "wsd_weighted",
    "wsd_bm25",
    "wsd_cosine",
    "wsd_dispatch_v2",
)
PYTHON_SUITES_REQUIRED = (
    "test_native_wsd_fixture.py",
    "wsd_annotate.py",
    "wsd_score.py",
    "wsd_corpus.py",
    "wsd_compare.py",
    "wsd_final.py",
    "wsd_tune.py",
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


def load_runner():
    spec = importlib.util.spec_from_file_location("wsd_ci", HERE / "wsd_ci.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def require_zero(status, label):
    if status != 0:
        raise AssertionError("%s failed with exit %s" % (label, status))


def require_nonzero(status, label):
    if status == 0:
        raise AssertionError(label + " unexpectedly passed")


def check_contract(runner):
    missing_lua = [name for name in LUA_SUITES_REQUIRED if name not in runner.PORTABLE_LUA_SUITES]
    missing_python = [
        name for name in PYTHON_SUITES_REQUIRED if name not in runner.PORTABLE_PYTHON_SUITES
    ]
    if missing_lua or missing_python:
        raise AssertionError(
            "portable suite list is incomplete: lua=%r python=%r" % (missing_lua, missing_python)
        )
    expected_native = {
        "tests/wsd_score_native.py",
        "tests/lesk_baseline.lua",
        "tests/lesk_native.lua",
        "tests/lesk_stress.lua",
        "tests/wsd_page_v2.lua",
        "tests/wsd_native_render_v2.lua",
        "tests/wsd_capture_v2.lua",
    }
    missing_native = sorted(expected_native - set(runner.NATIVE_RUNTIME_SUITES))
    if missing_native:
        raise AssertionError("native suites missing from exclusion list: " + ", ".join(missing_native))
    leaked = sorted(
        {"wsd_score_native.py"} & set(runner.PORTABLE_PYTHON_SUITES)
    )
    leaked += sorted(
        {"lesk_baseline", "lesk_native", "lesk_stress", "wsd_page_v2",
         "wsd_native_render_v2", "wsd_capture_v2"} & set(runner.PORTABLE_LUA_SUITES)
    )
    if leaked:
        raise AssertionError("native-only suites counted as portable: " + ", ".join(leaked))
    print("PASS: portable suite contract and native separation")


def scoped_environment(lua_suites, python_suites):
    env = os.environ.copy()
    env["LEXIREAD_WSD_LUA_SUITES"] = ",".join(lua_suites)
    env["LEXIREAD_WSD_PYTHON_SUITES"] = ",".join(python_suites)
    return env


def run_cli(root, lua_suites, python_suites):
    """Invoke the same script the CI job runs, with an isolated root."""
    env = scoped_environment(lua_suites, python_suites)
    return subprocess.run(
        [sys.executable, str(root / "tests" / "wsd_ci.py")],
        cwd=root,
        env=env,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )


def copy_runner(root):
    shutil.copy2(HERE / "wsd_ci.py", root / "tests" / "wsd_ci.py")


def copy_lua_fixture(root):
    tests = root / "tests"
    module_dir = root / "lexiread.koplugin" / "lexiread" / "wsd"
    module_dir.mkdir(parents=True)
    tests.mkdir()
    copy_runner(root)
    shutil.copy2(HERE / "run.lua", tests / "run.lua")
    shutil.copy2(HERE / "wsd_policy.lua", tests / "wsd_policy.lua")
    shutil.copy2(
        REPO / "lexiread.koplugin" / "lexiread" / "wsd" / "policy.lua",
        module_dir / "policy.lua",
    )
    return tests / "wsd_policy.lua"


def copy_python_fixture(root):
    tests = root / "tests"
    tests.mkdir()
    copy_runner(root)
    shutil.copytree(
        REPO / "tools",
        root / "tools",
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
    )
    shutil.copy2(HERE / "wsd_tune.py", tests / "wsd_tune.py")
    return tests / "wsd_tune.py"


def check_lua_failure():
    with tempfile.TemporaryDirectory(prefix="wsd-ci-selftest-lua-") as directory:
        root = Path(directory)
        suite = copy_lua_fixture(root)
        control = run_cli(root, ("wsd_policy",), ())
        require_zero(control.returncode, "unmodified Lua scorer control")
        with suite.open("a", encoding="utf-8") as stream:
            stream.write(
                '\nlocal injected = Policy.select({\n'
                '    { sense_id = "a", score = 1 },\n'
                '    { sense_id = "b", score = 1 },\n'
                '}, { min_score = 0, min_margin = 0 })\n'
                'assert(injected.status == "selected", "deliberate scorer assertion failure")\n'
            )
        mutated = run_cli(root, ("wsd_policy",), ())
        require_nonzero(mutated.returncode, "injected Lua scorer failure")
        if DIAGNOSTIC not in mutated.stdout:
            raise AssertionError("Lua CLI did not emit the deliberate assertion diagnostic")
    print("PASS: Lua control passed and CLI exit/diagnostic propagated")


def check_python_failure():
    injected = '''

class InjectedScorerFailure(unittest.TestCase):
    def test_deliberate_scorer_assertion_failure(self):
        metrics = evaluate(
            [case("injected", True, "gold")],
            [prediction("injected", "wrong", "different gloss", 3)],
            {"min_score": 1, "min_margin": 1},
        )
        self.assertEqual(metrics["right_to_wrong"], 0, "deliberate scorer assertion failure")
'''
    marker = '\nif __name__ == "__main__":\n    unittest.main()\n'
    with tempfile.TemporaryDirectory(prefix="wsd-ci-selftest-python-") as directory:
        root = Path(directory)
        suite = copy_python_fixture(root)
        control = run_cli(root, (), ("wsd_tune.py",))
        require_zero(control.returncode, "unmodified Python scorer control")
        text = suite.read_text(encoding="utf-8")
        if marker not in text:
            raise AssertionError("wsd_tune.py unittest entry point changed; update the self-test")
        suite.write_text(text.replace(marker, injected + marker), encoding="utf-8")
        mutated = run_cli(root, (), ("wsd_tune.py",))
        require_nonzero(mutated.returncode, "injected Python scorer failure")
        if DIAGNOSTIC not in mutated.stdout:
            raise AssertionError("Python CLI did not emit the deliberate assertion diagnostic")
    print("PASS: Python control passed and CLI exit/diagnostic propagated")


def check_windows_lua_propagation(runner):
    if os.name != "nt":
        print("SKIP: Windows Lua path propagation")
        return
    search = runner.windows_search_path()
    if not search or any(part.startswith("/") for part in search.split(os.pathsep)):
        raise AssertionError("Windows PATH was not converted to native form")
    lua = runner.find_lua()
    env = runner.portable_environment(lua)
    if not env or env.get("LUA") != str(lua):
        raise AssertionError("resolved Lua launcher was not passed to child Python")
    if env["PATH"].split(os.pathsep)[0] != str(Path(lua).parent):
        raise AssertionError("child Python PATH does not prefer the resolved Lua")
    print("PASS: Windows Lua path conversion and child propagation")


def check_scoped_selection(runner):
    original = {key: os.environ.get(key) for key in (
        "LEXIREAD_WSD_LUA_SUITES", "LEXIREAD_WSD_PYTHON_SUITES"
    )}
    try:
        os.environ["LEXIREAD_WSD_LUA_SUITES"] = "wsd_tokens,wsd_policy"
        os.environ["LEXIREAD_WSD_PYTHON_SUITES"] = "wsd_score.py"
        if runner.selected_suites("LEXIREAD_WSD_LUA_SUITES", runner.PORTABLE_LUA_SUITES) != (
            "wsd_tokens", "wsd_policy"
        ):
            raise AssertionError("registered Lua subset was not preserved")
        os.environ["LEXIREAD_WSD_LUA_SUITES"] = "lesk_native"
        try:
            runner.selected_suites("LEXIREAD_WSD_LUA_SUITES", runner.PORTABLE_LUA_SUITES)
        except SystemExit as error:
            if "non-portable or unknown" not in str(error):
                raise
        else:
            raise AssertionError("native suite was accepted as portable")
        os.environ["LEXIREAD_WSD_LUA_SUITES"] = ""
        os.environ["LEXIREAD_WSD_PYTHON_SUITES"] = ""
        try:
            runner.main()
        except SystemExit as error:
            if "No WSD suites selected" not in str(error):
                raise
        else:
            raise AssertionError("empty selection reported a pass")
    finally:
        for key, value in original.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
    print("PASS: scoped selection rejects native suites and empty runs")


def main():
    runner = load_runner()
    check_contract(runner)
    check_scoped_selection(runner)
    check_windows_lua_propagation(runner)
    check_lua_failure()
    check_python_failure()
    return 0


if __name__ == "__main__":
    sys.exit(main())
#!/usr/bin/env bash
set -euo pipefail

root="$(cd "$(dirname "$0")/../.." && pwd)"
scratch="$(mktemp -d)"
trap 'rm -rf -- "$scratch"' EXIT

fail() {
    printf 'Harness storage regression: %s\n' "$*" >&2
    exit 1
}

primary="$scratch/primary"
checkout="$scratch/worktree"
git init -q "$primary"
git -C "$primary" -c user.name=Test -c user.email=test@example.invalid commit -q --allow-empty -m initial
git -C "$primary" worktree add -q --detach "$checkout"

export LEXIREAD_TEST_ROOT="$scratch/host"
unset LEXIREAD_TEST_DICTIONARY LEXIREAD_KEEP_PROFILE LEXIREAD_QUALITY_HOST LEXIREAD_QUALITY_PACKAGE
runtime="$LEXIREAD_TEST_ROOT/install/lib/koreader"
dictionary="$primary/.lexiread-local/dicts/en-en/en-en"
fixtures="$checkout/.lexiread-local/fixtures"
mkdir -p "$runtime" "$dictionary" "$fixtures/dictionary" "$checkout"/{tests/quality,tools,lexiread.koplugin}
cp "$root"/tests/{harness.sh,windows.sh,native_probe.lua,showcase_probe.lua} "$checkout/tests/"
cp "$root"/tests/quality/{run.sh,lookups.lua} "$checkout/tests/quality/"
cp "$root/tools/fetch_dictionary.py" "$checkout/tools/"
touch "$fixtures/first.epub" "$fixtures/dictionary/mock.ifo"
touch "$dictionary"/en-en.{ifo,idx,syn,dict.dz,idx.oft}

cat > "$runtime/reader.lua" <<'MOCK'
#!/usr/bin/env bash
set -euo pipefail
printf '%s\n' "$KO_HOME" > "$LEXIREAD_TEST_ROOT/current-profile"
if [[ -n "${LEXIREAD_SHOWCASE:-}" ]]; then
    touch "$LEXIREAD_NATIVE_SCREENSHOTS/frame.png"
    printf 'LEXIREAD SHOWCASE PASS\n'
elif [[ "${LEXIREAD_NATIVE_PROBE_DICT:-}" == en-en ]]; then
    [[ -f "$KO_HOME/data/dict/en-en/en-en.ifo" && ! -L "$KO_HOME/data/dict/en-en/en-en.ifo" ]] || exit 41
    for ext in idx syn dict.dz; do
        [[ -L "$KO_HOME/data/dict/en-en/en-en.$ext" ]] || exit 42
        [[ -f "$KO_HOME/data/dict/en-en/en-en.$ext" ]] || exit 42
    done
    [[ ! -e "$KO_HOME/data/dict/en-en/en-en.idx.oft" ]] || exit 43
    touch "$LEXIREAD_NATIVE_SCREENSHOTS/frame.png"
    printf 'LEXIREAD NATIVE PASS\n'
else
    touch "$LEXIREAD_QUALITY_OUTPUT/frame.png"
    printf 'LEXIREAD QUALITY PASS\n'
fi
exit "${LEXIREAD_MOCK_EXIT:-0}"
MOCK
chmod +x "$runtime/reader.lua"

profile_is_removed() {
    local profile
    profile="$(cat "$LEXIREAD_TEST_ROOT/current-profile")"
    [[ ! -e "$profile" ]] || fail "profile remains at $profile"
}

quality=(bash "$checkout/tests/quality/run.sh" lookups "$fixtures/first.epub" "$scratch/evidence" 430 620 "$runtime")
"${quality[@]}"
profile_is_removed
frames=("$scratch/evidence"/lookups.*/frame.png)
[[ -f "${frames[0]}" ]] || fail 'quality screenshots should survive teardown'
if LEXIREAD_MOCK_EXIT=1 "${quality[@]}"; then fail 'the failing reader must report failure'; fi
profile_is_removed
logs=("$scratch/evidence"/lookups.*/probe.log)
[[ "${#logs[@]}" == 2 ]] || fail 'both quality runs should retain their logs'

if [[ "$(python3 "$checkout/tools/fetch_dictionary.py" --directory)" != "$dictionary" ]]; then
    fail 'a linked worktree should resolve the primary checkout dictionary'
fi
mkdir "$scratch/bin"
cat > "$scratch/bin/wslpath" <<'MOCK'
#!/usr/bin/env bash
[[ "$1" == -u && "$2" == C:/primary/.git/worktrees/worktree ]] || exit 1
printf '%s\n' "$LEXIREAD_MOCK_WINDOWS_GITDIR"
MOCK
chmod +x "$scratch/bin/wslpath"
printf 'gitdir: C:/primary/.git/worktrees/worktree\n' > "$checkout/.git"
if [[ "$(PATH="$scratch/bin:$PATH" LEXIREAD_MOCK_WINDOWS_GITDIR="$primary/.git/worktrees/worktree" \
    python3 "$checkout/tools/fetch_dictionary.py" --directory)" != "$dictionary" ]]; then
    fail 'WSL should resolve a linked worktree created by Windows Git'
fi
printf 'gitdir: %s\n' "$primary/.git/worktrees/worktree" > "$checkout/.git"
override="$scratch/manual dictionary"
if [[ "$(LEXIREAD_TEST_DICTIONARY="$override" python3 "$checkout/tools/fetch_dictionary.py" --directory)" \
    != "$override/en-en" ]]; then
    fail 'an explicit dictionary path should take precedence'
fi
mkdir "$override"
mkdir "$scratch/.manual dictionary.lock"
if LEXIREAD_TEST_DICTIONARY="$override" python3 "$checkout/tools/fetch_dictionary.py" --force \
    >"$scratch/fetch.log" 2>&1; then
    fail 'a second fetch should fail while the cache is locked'
fi
grep -q 'Dictionary install is locked' "$scratch/fetch.log" || fail 'fetch should report the lock'

native=(bash "$checkout/tests/windows.sh" probe stock en-en)
"${native[@]}"
profile_is_removed
frames=("$checkout"/.lexiread-local/ux/stock-probe.*/frame.png)
[[ -f "${frames[0]}" ]] || fail 'native screenshots should survive teardown'
LEXIREAD_KEEP_PROFILE=1 "${native[@]}"
retained="$(cat "$LEXIREAD_TEST_ROOT/current-profile")"
[[ -d "$retained" ]] || fail 'opt-in should retain the profile'
bash "$checkout/tests/windows.sh" showcase-populated
[[ "$(cat "$LEXIREAD_TEST_ROOT/current-profile")" == "$retained" ]] || fail 'showcase should reuse the retained profile'

printf 'Harness storage checks passed\n'

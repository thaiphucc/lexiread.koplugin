#!/usr/bin/env bash
set -euo pipefail
root="$(cd "$(dirname "$0")/../.." && pwd)"
source "$root/tests/harness.sh"
app="$test_root/install/lib/koreader"
action="${1:-}"
book_name="${2:-}"
book_path="${3:-}"
output="${4:-$root/.lexiread-local/lesk/$action/$book_name}"
if [[ "$action" != baseline && "$action" != observe && "$action" != benchmark && "$action" != stress ]] \
    || [[ -z "$book_name" || -z "$book_path" ]]; then
    printf 'Usage: %s baseline|observe|benchmark|stress <origin|philosophy> <book.epub> [output-dir]\n' "$0" >&2
    exit 2
fi
phase="${LEXIREAD_LESK_SPLIT:-all}"
patch_file="$root/tests/lesk_native.lua"
manifest_file="corpus-locked.json"
marker="LEXIREAD LESK OBSERVE PASS"
report_name="$action-$book_name-$phase.json"
log_name="probe-$book_name-$phase.log"
if [[ "$action" == baseline ]]; then
    patch_file="$root/tests/lesk_baseline.lua"
    manifest_file="candidates.json"
    marker="LEXIREAD LESK BASELINE PASS"
    report_name="baseline-$book_name.json"
    log_name="probe-$book_name.log"
elif [[ "$action" == stress ]]; then
    patch_file="$root/tests/lesk_stress.lua"
    manifest_file="inventory.json"
    marker="LEXIREAD LESK STRESS PASS"
fi
book_path="$(realpath "$book_path")"
[[ -f "$book_path" ]] || { printf 'Missing EPUB: %s\n' "$book_path" >&2; exit 2; }
[[ -x "$app/reader.lua" && -x "$app/luajit" ]] || { printf 'Missing KOReader runtime: %s\n' "$app" >&2; exit 2; }
mkdir -p "$output"
output="$(realpath "$output")"
en_en="$(python3 "$root/tools/fetch_dictionary.py" --directory)"
harness_new_profile "lesk-$action-$book_name"
mkdir -p "$KO_HOME"/{patches,plugins,data/dict,books,settings} "$output/screenshots"
cp "$root/tests/real_book_driver.lua" "$KO_HOME/patches/"
cp "$patch_file" "$KO_HOME/patches/2-lexiread-lesk.lua"
harness_link_en_en "$en_en" "$KO_HOME/data/dict/en-en"
cp "$book_path" "$KO_HOME/books/$book_name.epub"
ln -sfn "$root/lexiread.koplugin" "$KO_HOME/plugins/lexiread.koplugin"
printf 'return { sdl_window = { width = 430, height = 620 }, color_rendering = false }\n' > "$KO_HOME/settings.reader.lua"
export KO_HOME
export EMULATE_READER=1
export LEXIREAD_REAL_BOOK_MODE="lesk-$action"
export LEXIREAD_REAL_BOOK_NAME="$book_name"
export LEXIREAD_REAL_BOOK_OUTPUT="$output/$report_name"
export LEXIREAD_REAL_BOOK_AUTO_MIN_BAND=5
export LEXIREAD_REAL_BOOK_FONT_SIZE=28
export LEXIREAD_REAL_BOOK_LINE_SPACING=175
export LEXIREAD_LESK_MANIFEST="$(realpath "${LEXIREAD_LESK_MANIFEST_PATH:-$root/.lexiread-local/lesk/$manifest_file}")"
export LEXIREAD_NATIVE_PROBE_DICT=en-en
export LEXIREAD_NATIVE_SCREENSHOTS="$output/screenshots"
cd "$app"
log="$output/$log_name"
printf 'Native %s: book=%s split=%s profile=%s output=%s manifest=%s\n' \
    "$action" "$book_name" "$phase" "$KO_HOME" "$output" "$LEXIREAD_LESK_MANIFEST"
if timeout "${LEXIREAD_LESK_TIMEOUT_SECONDS:-1800}s" ./reader.lua "$KO_HOME/books/$book_name.epub" >"$log" 2>&1; then
    grep "$marker" "$log"
else
    status=$?
    tail -n 80 "$log" >&2
    exit "$status"
fi

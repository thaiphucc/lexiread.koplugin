#!/usr/bin/env bash
# Produce v2 baseline-painted occurrence captures with the stock native
# overlay. This is observation only: it never scores or replaces a hint.
#
# Real captures contain book text and stay under .lexiread-local/wsd-v2/.
# The caller must supply an owner-approved study config and explicit source
# books. No source list, quota or split is invented here.
set -euo pipefail

root="$(cd "$(dirname "$0")/../.." && pwd)"
usage() {
    printf 'Usage: %s [--config study-config.json] <new-capture-name> <book> [book ...]\n' "$0" >&2
    printf 'Env: LEXIREAD_WSD_STUDY_CONFIG, LEXIREAD_WSD_CAPTURE_PHASE,\n' >&2
    printf '     LEXIREAD_WSD_CAPTURE_MODE_LABEL, LEXIREAD_WSD_CAPTURE_ROLE=pilot|reserve|final,\n' >&2
    printf '     LEXIREAD_WSD_CAPTURE_DRY_RUN=1, LEXIREAD_TEST_ROOT,\n' >&2
    printf '     LEXIREAD_WSD_CAPTURE_TIMEOUT_SECONDS\n' >&2
}

config="${LEXIREAD_WSD_STUDY_CONFIG:-}"
if [[ "${1:-}" == "--config" ]]; then
    [[ $# -ge 2 ]] || { usage; exit 2; }
    config="$2"
    shift 2
fi
if [[ $# -lt 2 ]]; then
    usage
    exit 2
fi
run="$1"
shift
if [[ -z "$config" ]]; then
    printf 'Missing owner-approved study config.\n' >&2
    usage
    exit 2
fi
case "$run" in *[!A-Za-z0-9_-]*|'') printf 'Invalid capture name: %s\n' "$run" >&2; exit 2;; esac
config="$(realpath "$config")"
[[ -f "$config" ]] || { printf 'Missing study config: %s\n' "$config" >&2; exit 2; }
for book in "$@"; do
    case "$book" in *[!A-Za-z0-9_-]*|'') printf 'Invalid book name: %s\n' "$book" >&2; exit 2;; esac
done

if [[ -n "${LEXIREAD_WSD_CAPTURE_PAGES:-}" ]]; then
    printf 'Page-filtered diagnostics cannot be accepted as census capture; unset LEXIREAD_WSD_CAPTURE_PAGES.\n' >&2
    exit 2
fi
out="$root/.lexiread-local/wsd-v2/captures/$run"
if [[ -e "$out" ]]; then
    printf 'Refusing to overwrite capture: %s\n' "$out" >&2
    exit 2
fi
# Validate the owner-approved config, its frozen hash, rights, source list and
# exact EPUB digests before starting the native runtime or creating output.
book_args=()
for book in "$@"; do book_args+=(--book "$book"); done
python3 "$root/tools/wsd/study_v2.py" validate-capture --config "$config" \
    --books-dir "$root/.lexiread-local/books" "${book_args[@]}" >/dev/null

source "$root/tests/harness.sh"
app="$test_root/install/lib/koreader"
[[ -x "$app/reader.lua" && -x "$app/luajit" ]] || {
    printf 'Missing KOReader runtime: %s\n' "$app" >&2
    exit 2
}
en_en="$(python3 "$root/tools/fetch_dictionary.py" --directory)"
[[ -f "$en_en/en-en.ifo" ]] || {
    printf 'Missing en-en dictionary: %s\n' "$en_en" >&2
    exit 2
}
identity_json="$(python3 "$root/tools/wsd/study_v2.py" capture-identity --config "$config")"
config_sha="$(python3 -c 'import json,sys; print(json.loads(sys.argv[1])["capture_identity_sha256"])' "$identity_json")"
source_sha="$(python3 -c 'import json,sys; print(json.loads(sys.argv[1])["source_sha256"])' "$identity_json")"
[[ "$config_sha" =~ ^[0-9a-f]{64}$ && "$source_sha" =~ ^[0-9a-f]{64}$ ]] || {
    printf 'Could not derive capture identity hashes\n' >&2
    exit 2
}
mkdir -p "$out"
printf 'V2 capture: name=%s identity=%s source=%s books=%s output=%s dry_run=%s\n' \
    "$run" "$config_sha" "$source_sha" "$*" "$out" "${LEXIREAD_WSD_CAPTURE_DRY_RUN:-0}"

# One profile for the whole batch, matching tests/windows.sh sweep-real's
# patch seam. The probe returns immediately unless its native mode is set, so
# a silent wrong-mode run cannot be mistaken for a captured pass.
harness_new_profile "wsd-capture-v2-$run"
mkdir -p "$KO_HOME"/{patches,plugins,data/dict,books,settings}
cp "$root/tests/real_book_driver.lua" "$KO_HOME/patches/"
cp "$root/tests/wsd_capture_v2.lua" "$KO_HOME/patches/2-lexiread-wsd-capture-v2.lua"
harness_link_en_en "$en_en" "$KO_HOME/data/dict/en-en"
ln -sfn "$root/lexiread.koplugin" "$KO_HOME/plugins/lexiread.koplugin"
printf 'return { sdl_window = { width = 430, height = 620 }, color_rendering = false }\n' \
    > "$KO_HOME/settings.reader.lua"
export KO_HOME
export EMULATE_READER=1
export LEXIREAD_REAL_BOOK_MODE=wsd-capture-v2
export LEXIREAD_REAL_BOOK_AUTO_MIN_BAND=5
export LEXIREAD_REAL_BOOK_FONT_SIZE=28
export LEXIREAD_REAL_BOOK_LINE_SPACING=175
export LEXIREAD_NATIVE_PROBE_DICT=en-en
export LEXIREAD_WSD_STUDY_CONFIG="$config"
export LEXIREAD_WSD_STUDY_CONFIG_SHA256="$config_sha"
export LEXIREAD_WSD_SOURCE_SHA256="$source_sha"
export LEXIREAD_WSD_CAPTURE_ROLE="${LEXIREAD_WSD_CAPTURE_ROLE:-pilot}"
export LEXIREAD_WSD_CAPTURE_PHASE="${LEXIREAD_WSD_CAPTURE_PHASE:-}"
cd "$app"

for book in "$@"; do
    book_path="$(realpath "$root/.lexiread-local/books/$book.epub")"
    book_out="$out/$book"
    mkdir -p "$book_out/screenshots"
    cp "$book_path" "$KO_HOME/books/$book.epub"
    export LEXIREAD_REAL_BOOK_NAME="$book"
    export LEXIREAD_REAL_BOOK_OUTPUT="$book_out/capture-$book.json"
    export LEXIREAD_NATIVE_SCREENSHOTS="$book_out/screenshots"
    log="$book_out/capture-$book.log"
    printf 'Native v2 capture: book=%s output=%s\n' "$book" "$book_out"
    if timeout "${LEXIREAD_WSD_CAPTURE_TIMEOUT_SECONDS:-1800}s" \
        ./reader.lua "$KO_HOME/books/$book.epub" >"$log" 2>&1 \
        && grep -q 'LEXIREAD WSD CAPTURE V2 PASS' "$log"; then
        grep 'LEXIREAD WSD CAPTURE V2 PASS' "$log"
    else
        status=$?
        tail -n 80 "$log" >&2
        exit "$status"
    fi
    # The marker alone is not evidence: require a complete passing report for
    # the requested mode, with matching book and painted IDs.
    python3 - "$LEXIREAD_REAL_BOOK_OUTPUT" "$book" "$config" "$config_sha" \
        "$source_sha" "${LEXIREAD_WSD_CAPTURE_ROLE:-pilot}" \
        "${LEXIREAD_WSD_CAPTURE_PHASE:-}" "$root" <<'PY'
import json
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[8])
from tools.wsd.study_v2 import source_identity_sha256
path = Path(sys.argv[1])
book = sys.argv[2]
config = json.loads(Path(sys.argv[3]).read_text(encoding="utf-8"))
expected_config = sys.argv[4]
expected_sources = sys.argv[5]
expected_role = sys.argv[6]
expected_phase = int(sys.argv[7]) if sys.argv[7] else int(config.get("phase", 1))
report = json.loads(path.read_text(encoding="utf-8"))
assert report["schema"] == "lexiread-wsd-capture-v2", report.get("schema")
assert report["status"] == "pass", report.get("status")
assert report["book"] == book, (report.get("book"), book)
assert report["complete"] is True, "capture did not cover the whole book"
assert report["capture_mode"] in {"capture", "dry-run"}, report.get("capture_mode")
assert report["role"] == expected_role, (report.get("role"), expected_role)
assert report["phase"] == expected_phase, (report.get("phase"), expected_phase)
assert report["config_sha256"] == expected_config, "capture config identity mismatch"
assert report["source_sha256"] == expected_sources, "capture source identity mismatch"
assert report["source_sha256"] == source_identity_sha256(config), "source identity drift"
assert report["final_page_count"] == report["census"]["page_count"], "census page count"
assert report["census"]["painted_total"] == len(report["observations"]), "census rows"
ids = report["painted_occurrence_ids"]
assert len(ids) == len(set(ids)), "duplicate painted occurrence IDs"
assert ids == report["observed_occurrence_ids"], "observed IDs differ from painted IDs"
assert report["painted_occurrences"] == len(ids), "painted count mismatch"
print(f"V2 CAPTURE VERIFIED book={book} painted={len(ids)} "
      f"missing_context={report['context_missing']} mode={report['capture_mode']}")
PY
done
printf 'V2 CAPTURE COMPLETE name=%s books=%s\n' "$run" "$*"
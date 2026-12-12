#!/usr/bin/env bash
# Run the separate real-KOReader render/placement probe on a deterministic
# synthetic EPUB with 16 production-eligible automatic-hint candidates.
#
# This launcher does not modify selection or production files. It never writes
# first.epub/second.epub, never reuses an output directory, and never installs
# dependencies. Real-render evidence remains desktop-only.
set -euo pipefail

root="$(cd "$(dirname "$0")/../.." && pwd)"
if [[ $# -ne 1 ]]; then
    printf 'Usage: %s <new-output-directory>\n' "$0" >&2
    exit 2
fi
out="$1"
parent="$(dirname "$out")"
mkdir -p "$parent"
if ! mkdir "$out" 2>/dev/null; then
    printf 'Refusing to reuse native render v2 output: %s\n' "$out" >&2
    exit 2
fi
out="$(cd "$out" && pwd)"
claimed=1
cleanup() {
    local status=$?
    if (( status != 0 && claimed == 1 )); then
        rm -rf -- "$out"
    fi
    exit "$status"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

python_bin="${PYTHON:-python3}"
"$python_bin" "$root/tests/native_wsd_fixture.py" "$out/fixture"
manifest="$out/fixture/manifest.json"
eval "$("$python_bin" - "$manifest" <<'PY'
import json
import shlex
import sys

with open(sys.argv[1], encoding="utf-8") as stream:
    value = json.load(stream)
exports = {
    "FIXTURE_BOOK": value["book"],
    "FIXTURE_EPUB": value["epub"],
    "FIXTURE_TARGET": value["target"],
    "FIXTURE_NEIGHBOR": value["neighbor"],
    "FIXTURE_CANDIDATE": value["candidate"],
    "FIXTURE_FONT_SIZE": value["layout"]["font_size"],
    "FIXTURE_LINE_SPACING": value["layout"]["line_spacing"],
    "FIXTURE_MIN_BAND": value["layout"]["auto_min_band"],
}
for key, item in exports.items():
    print(f"{key}={shlex.quote(str(item))}")
PY
)"

source "$root/tests/harness.sh"
app="$test_root/install/lib/koreader"
[[ -x "$app/reader.lua" && -x "$app/luajit" ]] || {
    printf 'Missing KOReader runtime: %s\n' "$app" >&2
    exit 2
}
en_en="$("$python_bin" "$root/tools/fetch_dictionary.py" --directory)"
[[ -f "$en_en/en-en.ifo" ]] || {
    printf 'Missing en-en dictionary: %s\n' "$en_en" >&2
    exit 2
}

harness_new_profile "wsd-native-render-v2"
mkdir -p "$KO_HOME"/{patches,plugins,data/dict,books,settings}
cp "$root/tests/real_book_driver.lua" "$KO_HOME/patches/"
cp "$root/tests/wsd_native_render_v2.lua" \
    "$KO_HOME/patches/2-lexiread-wsd-native-render-v2.lua"
harness_link_en_en "$en_en" "$KO_HOME/data/dict/en-en"
ln -sfn "$root/lexiread.koplugin" "$KO_HOME/plugins/lexiread.koplugin"
cp "$out/fixture/$FIXTURE_EPUB" "$KO_HOME/books/$FIXTURE_EPUB"
printf 'return { sdl_window = { width = 430, height = 620 }, color_rendering = false }\n' \
    > "$KO_HOME/settings.reader.lua"
mkdir -p "$out/screenshots"
export KO_HOME EMULATE_READER=1
export LEXIREAD_REAL_BOOK_MODE=wsd-native-render-v2
export LEXIREAD_REAL_BOOK_NAME="$FIXTURE_BOOK"
export LEXIREAD_REAL_BOOK_OUTPUT="$out/native-render.json"
export LEXIREAD_REAL_BOOK_AUTO_MIN_BAND="$FIXTURE_MIN_BAND"
export LEXIREAD_REAL_BOOK_FONT_SIZE="$FIXTURE_FONT_SIZE"
export LEXIREAD_REAL_BOOK_LINE_SPACING="$FIXTURE_LINE_SPACING"
export LEXIREAD_NATIVE_PROBE_DICT=en-en
export LEXIREAD_NATIVE_SCREENSHOTS="$out/screenshots"
export LEXIREAD_WSD_RENDER_TARGET="$FIXTURE_TARGET"
export LEXIREAD_WSD_RENDER_NEIGHBOR="$FIXTURE_NEIGHBOR"
export LEXIREAD_WSD_RENDER_CANDIDATE="$FIXTURE_CANDIDATE"

cd "$app"
log="$out/native-render.log"
if timeout "${LEXIREAD_WSD_NATIVE_RENDER_TIMEOUT_SECONDS:-300}s" \
    ./reader.lua "$KO_HOME/books/$FIXTURE_EPUB" >"$log" 2>&1 \
    && grep -q 'LEXIREAD WSD NATIVE RENDER V2 OBSERVED' "$log"; then
    grep 'LEXIREAD WSD NATIVE RENDER V2 OBSERVED' "$log"
else
    status=$?
    tail -n 80 "$log" >&2
    exit "$status"
fi
"$python_bin" - "$LEXIREAD_REAL_BOOK_OUTPUT" "$FIXTURE_BOOK" \
    "$FIXTURE_TARGET" "$FIXTURE_NEIGHBOR" <<'PY'
import json
import sys
from pathlib import Path

path = Path(sys.argv[1])
book, target, neighbor = sys.argv[2:5]
report = json.loads(path.read_text(encoding="utf-8"))
assert report["schema"] == "lexiread-wsd-native-render-v2", report.get("schema")
assert report["status"] == "observation_only", report.get("status")
assert report["book"] == book, (report.get("book"), book)
assert report["target"] == target, (report.get("target"), target)
assert report["neighbor"] == neighbor, (report.get("neighbor"), neighbor)
environment = report["environment"]
assert environment["native_render"] is True
assert environment["render_path"] == "production_overlay"
assert environment["measurement_evidence"] == "native_render"
assert environment["physical"] is False
assert environment["target_isa_parity"] is False
assert report["cap"] == 12
assert report["baseline"]["count"] >= 13, report["baseline"]["count"]
assert report["baseline"]["admitted"] == 12
assert report["context"]["admitted_only"] == 12
assert report["context"]["overflow_skipped"] == report["baseline"]["count"] - 12
assert report["context"]["target_bytes_valid"] is True
assert report["candidate_bytes"] <= report["max_hint_bytes"] == 160
assert report["candidate_bytes"] > len(report["baseline"]["target_gloss"].encode("utf-8"))
assert report["baseline"]["painted_ids"] == report["restored_painted_ids"]
assert report["fit"]["baseline_restored"] is True
assert report["baseline"]["lookup_counts"] == report["baseline"]["lookup_counts_after"]
if report["fit"]["fallback_required"]:
    assert (
        report["fit"]["changed_painted_ids"]
        or not report["variant"]["target_survived"]
        or not report["variant"]["candidate_painted"]
        or (
            report["neighbor"] is not None
            and not report["variant"]["neighbor_survived"]
        )
    ), "fit fallback needs an observed real-renderer placement failure"
else:
    assert not report["fit"]["changed_painted_ids"]
    assert report["variant"]["candidate_painted"] is True
    assert report["variant"]["target_survived"] is True
print(
    "WSD NATIVE RENDER V2 OBSERVATION VERIFIED "
    f"book={book} page={report['page']} baseline={report['baseline']['count']} "
    f"admitted={report['baseline']['admitted']} "
    f"fallback_required={report['fit']['fallback_required']}"
)
PY
claimed=0
printf 'WSD NATIVE RENDER V2 OBSERVATION COMPLETE output=%s\n' "$out"

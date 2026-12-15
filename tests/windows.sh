#!/usr/bin/env bash
set -euo pipefail

root="$(cd "$(dirname "$0")/.." && pwd)"
source "$root/tests/harness.sh"
app="$test_root/install/lib/koreader"
fixtures="$root/.lexiread-local/fixtures"
action=test
profile=stock
book=first
if (( $# > 0 )); then action="$1"; shift; fi

if [[ "$action" == test ]]; then
    cd "$app"
    exec ./luajit -l setupkoenv "$root/tests/run.lua" "$root" "$@"
fi
en_en="$(python3 "$root/tools/fetch_dictionary.py" --directory)"
if [[ "$action" == dictionaries ]]; then
    cd "$app"
    names=("LexiRead Test English" "LexiRead Test HTML" "GNU GCIDE Test" "Princeton WordNet Test")
    folders=(dictionary dictionary-html dictionary-gcide dictionary-wn)
    if [[ -f "$en_en/en-en.ifo" ]]; then
        names+=("en-en")
        folders+=("$en_en")
    else
        printf 'SKIP en-en: run python tools/fetch_dictionary.py\n' >&2
    fi
    tmp="$(mktemp)"
    trap 'rm -f "$tmp"' EXIT
    for index in "${!names[@]}"; do
        name="${names[index]}"
        folder="${folders[index]}"
        [[ "$folder" = /* ]] || folder="$fixtures/$folder"
        for target in conundrum ostensibly ubiquitous; do
            ./sdcv --utf8-input --utf8-output --json-output --non-interactive --exact-search \
                --data-dir "$folder" -u "$name" -- "$target" > "$tmp"
            LEXIREAD_PATH="$root/lexiread.koplugin" ./luajit -l setupkoenv -e \
                'package.path = os.getenv("LEXIREAD_PATH") .. "/?.lua;" .. package.path' \
                "$root/tests/dictionaries.lua" "$tmp" "$name" "$target"
        done
    done
    exit 0
fi
if [[ "$action" == real-world ]]; then
    cd "$app"
    python3 "$root/tests/real_world.py" "$root/.lexiread-local/books"
    python3 "$root/tests/make_fixtures.py" "$fixtures" \
        --dictd-directory /usr/share/dictd --words "$root/.lexiread-local/books/real_words.txt"
    if [[ ! -f "$en_en/en-en.ifo" ]]; then
        printf 'Missing en-en; run python tools/fetch_dictionary.py\n' >&2
        exit 2
    fi
    names=("en-en" "GNU GCIDE Test" "Princeton WordNet Test")
    folders=("$en_en" "$fixtures/dictionary-gcide" "$fixtures/dictionary-wn")
    tmp="$(mktemp)"
    trap 'rm -f "$tmp"' EXIT
    checks=0
    while IFS= read -r word; do
        [[ -z "$word" ]] && continue
        for index in "${!names[@]}"; do
            name="${names[index]}"
            folder="${folders[index]}"
            ./sdcv --utf8-input --utf8-output --json-output --non-interactive --exact-search \
                --data-dir "$folder" -u "$name" -- "$word" > "$tmp"
            LEXIREAD_PATH="$root/lexiread.koplugin" ./luajit -l setupkoenv -e \
                'package.path = os.getenv("LEXIREAD_PATH") .. "/?.lua;" .. package.path' \
                "$root/tests/dictionaries.lua" "$tmp" "$name" "$word"
            checks=$((checks + 1))
        done
    done < "$root/.lexiread-local/books/real_words.txt"
    while IFS= read -r word; do
        [[ -z "$word" ]] && continue
        ./sdcv --utf8-input --utf8-output --json-output --non-interactive --exact-search \
            --data-dir "$en_en" -u en-en -- "$word" > "$tmp"
        LEXIREAD_PATH="$root/lexiread.koplugin" ./luajit -l setupkoenv -e \
            'package.path = os.getenv("LEXIREAD_PATH") .. "/?.lua;" .. package.path' \
            "$root/tests/dictionaries.lua" "$tmp" en-en "$word"
        checks=$((checks + 1))
    done < "$root/.lexiread-local/books/real_inflected.txt"
    printf 'REAL WORLD PASS: %s checks\n' "$checks"
    exit 0
fi
if [[ "$action" == showcase-empty || "$action" == showcase-populated ]]; then
    cd "$app"
    if [[ "$action" == showcase-empty ]]; then
        harness_new_profile showcase-empty
        mkdir -p "$KO_HOME"/{patches,plugins,data/dict,books}
        cp -a "$root/lexiread.koplugin" "$KO_HOME/plugins/"
        cp -a "$root/.lexiread-local/fixtures/dictionary" "$KO_HOME/data/dict/dictionary"
        harness_link_en_en "$en_en" "$KO_HOME/data/dict/en-en"
        cp "$root/.lexiread-local/fixtures/"*.epub "$KO_HOME/books/"
        mode=empty
    else
        KO_HOME=""
        for candidate in "$test_root/profiles"/stock-probe.*; do
            if [[ -d "$candidate" && ( -z "$KO_HOME" || "$candidate" -nt "$KO_HOME" ) ]]; then
                KO_HOME="$candidate"
            fi
        done
        [[ -n "$KO_HOME" ]] || {
            printf 'No retained stock-probe profile found. Run LEXIREAD_KEEP_PROFILE=1 bash tests/windows.sh probe stock first.\n' >&2
            exit 2
        }
        rm -rf "$KO_HOME/plugins/lexiread.koplugin"
        cp -a "$root/lexiread.koplugin" "$KO_HOME/plugins/"
        mode=populated
    fi
    export KO_HOME
    export LEXIREAD_SHOWCASE="$mode"
    export LEXIREAD_NATIVE_SCREENSHOTS="$root/.lexiread-local/ux/showcase-$mode"
    rm -rf "$LEXIREAD_NATIVE_SCREENSHOTS"
    mkdir -p "$LEXIREAD_NATIVE_SCREENSHOTS" "$KO_HOME/patches"
    log="$LEXIREAD_NATIVE_SCREENSHOTS/probe.log"
    cp "$root/tests/showcase_probe.lua" "$KO_HOME/patches/2-lexiread-showcase.lua"
    export KO_HOME
    if ./reader.lua "$KO_HOME/books/first.epub" > "$log" 2>&1; then
        grep -E 'LEXIREAD SHOWCASE PASS' "$log"
    else
        tail -n 65 "$log" >&2
        exit 1
    fi
    exit 0
fi
if [[ "$action" == probe-real ]]; then
    profile=stock
    if (( $# > 0 )) && [[ "$1" == stock || "$1" == zenos || "$1" == simpleui ]]; then
        profile="$1"
        shift
    fi
    book_path="${1:?usage: windows.sh probe-real [profile] <book.epub> <word> | probe-real-multi <book> [word] | sweep-real <book>}"
    word="${2:?usage: windows.sh probe-real [profile] <book.epub> <word> | probe-real-multi <book> [word] | sweep-real <book>}"
    book_path="$(realpath "$book_path")"
    [[ -f "$book_path" ]] || { printf 'Missing book: %s\n' "$book_path" >&2; exit 2; }
    case "$profile" in
        stock) companion= ;;
        zenos) companion=zenos ;;
        simpleui) companion=simpleui ;;
        *) printf 'Unknown profile: %s\n' "$profile" >&2; exit 2 ;;
    esac
    harness_new_profile "$profile-real"
    mkdir -p "$KO_HOME"/{patches,plugins,data/dict,books}
    cp "$root/tests/real_book_showcase.lua" "$KO_HOME/patches/2-lexiread-real-book-probe.lua"
    harness_link_en_en "$en_en" "$KO_HOME/data/dict/en-en"
    cp "$book_path" "$KO_HOME/books/$(basename "$book_path")"
    ln -sfn "${LEXIREAD_PLUGIN_SOURCE:-$root/lexiread.koplugin}" "$KO_HOME/plugins/lexiread.koplugin"
    companion_zip="$root/.lexiread-local/$companion.koplugin.zip"
    if [[ "$companion" == zenos && -n "${LEXIREAD_ZENOS_ZIP:-}" ]]; then
        companion_zip="$LEXIREAD_ZENOS_ZIP"
    fi
    if [[ -n "$companion" && ! -d "$KO_HOME/plugins/$companion.koplugin" ]]; then
        python3 -m zipfile -e "$companion_zip" "$KO_HOME/plugins"
    fi
    if [[ "$profile" == zenos ]]; then
        mkdir -p "$KO_HOME/settings/ZenOS"
        printf '%s\n' 'return { _meta = { quickstart_shown_for_version = "4.4.1", quickstart_completed = true } }' \
            > "$KO_HOME/settings/ZenOS/config.lua"
    elif [[ "$profile" == simpleui ]]; then
        mkdir -p "$KO_HOME/settings/simpleui"
        printf '%s\n' 'return { simpleui_onboarding_done = true }' > "$KO_HOME/settings/simpleui/sui_settings.lua"
    fi
    export KO_HOME
    export LEXIREAD_REAL_BOOK_PROBE=1
    export LEXIREAD_REAL_BOOK_WORD="$word"
    export LEXIREAD_NATIVE_PROBE_DICT=en-en
    export LEXIREAD_NATIVE_SCREENSHOTS="$root/.lexiread-local/ux/$(basename "$KO_HOME")"
    mkdir -p "$LEXIREAD_NATIVE_SCREENSHOTS"
    cd "$app"
    log="$LEXIREAD_NATIVE_SCREENSHOTS/probe.log"
    if ./reader.lua "$KO_HOME/books/$(basename "$book_path")" > "$log" 2>&1; then
        grep -E 'LEXIREAD REAL BOOK PASS' "$log"
    else
        tail -n 65 "$log" >&2
        exit 1
    fi
    exit 0
fi
real_book_setup() {
    local profile_dir="$1"
    mkdir -p "$profile_dir"/{patches,plugins,data/dict,books}
    cp "$root/tests/real_book_driver.lua" "$profile_dir/patches/"
    harness_link_en_en "$en_en" "$profile_dir/data/dict/en-en"
    cp "$book_path" "$profile_dir/books/"
    ln -sfn "${LEXIREAD_PLUGIN_SOURCE:-$root/lexiread.koplugin}" \
        "$profile_dir/plugins/lexiread.koplugin"
    if [[ "$host" != stock ]]; then
        local companion_zip="$root/.lexiread-local/$host.koplugin.zip"
        [[ -f "$companion_zip" ]] || { printf 'Missing host archive: %s\n' "$companion_zip" >&2; exit 2; }
        python3 -m zipfile -e "$companion_zip" "$profile_dir/plugins"
        if [[ "$host" == zenos ]]; then
            mkdir -p "$profile_dir/settings/ZenOS"
            printf '%s\n' 'return { _meta = { quickstart_shown_for_version = "4.4.1", quickstart_completed = true } }' \
                > "$profile_dir/settings/ZenOS/config.lua"
        elif [[ "$host" == simpleui ]]; then
            mkdir -p "$profile_dir/settings/simpleui"
            printf '%s\n' 'return { simpleui_onboarding_done = true }' \
                > "$profile_dir/settings/simpleui/sui_settings.lua"
        fi
    fi
    printf 'return { color_rendering = false }\n' > "$profile_dir/settings.reader.lua"
}

run_real_book_once() (
    local mode="$1" target="$2" output="$3" marker="$4"
    local profile_dir
    harness_new_profile "$host-real-$book_name" || return
    profile_dir="$KO_HOME"
    real_book_setup "$profile_dir" || return
    cp "$root/tests/real_book_probe.lua" "$profile_dir/patches/2-lexiread-real-book-probe.lua"
    mkdir -p "$output/screenshots"
    (
        export KO_HOME="$profile_dir"
        export LEXIREAD_REAL_BOOK_MODE=target
        export LEXIREAD_REAL_BOOK_TARGET_MODE="$mode"
        export LEXIREAD_REAL_BOOK_NAME="$book_name"
        export LEXIREAD_REAL_BOOK_TARGET="$target"
        export LEXIREAD_REAL_BOOK_TSV="$root/tests/fixtures/real_book_words.tsv"
        export LEXIREAD_REAL_BOOK_OUTPUT="$output"
        export LEXIREAD_REAL_BOOK_AUTO_MIN_BAND="${LEXIREAD_REAL_BOOK_AUTO_MIN_BAND:-5}"
        export LEXIREAD_REAL_BOOK_LINE_SPACING="${LEXIREAD_REAL_BOOK_LINE_SPACING:-175}"
        export LEXIREAD_REAL_BOOK_FONT_SIZE="${LEXIREAD_REAL_BOOK_FONT_SIZE:-}"
        export LEXIREAD_NATIVE_PROBE_DICT=en-en
        export LEXIREAD_NATIVE_SCREENSHOTS="$output/screenshots"
        cd "$app"
        timeout 300s ./reader.lua "$profile_dir/books/$book_name.epub" \
            > "$output/probe.log" 2>&1
    )
    local status=$?
    if (( status == 0 )) && grep -q "$marker" "$output/probe.log"; then
        return 0
    fi
    tail -n 60 "$output/probe.log" >&2
    return 1
)

if [[ "$action" == eval-hints ]]; then
    book_name="${1:?usage: windows.sh eval-hints <book> <policy> [profile] [targets]}"
    policy="${2:-advanced}"
    profile="${3:-}"
    targets="${4:-$root/.lexiread-local/word-hint/eval/targets-$book_name.json}"
    host="${LEXIREAD_REAL_BOOK_HOST:-stock}"
    book_path="$root/.lexiread-local/books/$book_name.epub"
    [[ -f "$book_path" ]] || { printf 'Missing book: %s\n' "$book_path" >&2; exit 2; }
    [[ -f "$targets" ]] || { printf 'Missing evaluation targets: %s\n' "$targets" >&2; exit 2; }
    if [[ "$policy" == "logistic_l2" ]]; then
        [[ -n "$profile" && -f "$profile" ]] || { printf 'Missing profile for logistic_l2\n' >&2; exit 2; }
    fi
    harness_new_profile "eval-hints-$book_name"
    real_book_setup "$KO_HOME"
    cp "$root/tests/hint_selection_eval.lua" "$KO_HOME/patches/2-lexiread-hint-eval.lua"
    output="$root/.lexiread-local/word-hint/eval"
    mkdir -p "$output"
    export KO_HOME
    export LEXIREAD_REAL_BOOK_MODE=eval
    export LEXIREAD_REAL_BOOK_NAME="$book_name"
    export LEXIREAD_REAL_BOOK_OUTPUT="$output"
    export LEXIREAD_REAL_BOOK_TSV="$root/tests/fixtures/real_book_words.tsv"
    export LEXIREAD_REAL_BOOK_AUTO_MIN_BAND=5
    export LEXIREAD_REAL_BOOK_LINE_SPACING="${LEXIREAD_REAL_BOOK_LINE_SPACING:-175}"
    export LEXIREAD_HINT_EVAL_TARGETS="$(realpath "$targets")"
    export LEXIREAD_HINT_EVAL_OUTPUT="$output"
    export LEXIREAD_HINT_POLICY="$policy"
    export LEXIREAD_HINT_PROFILE="${profile:+$(realpath "$profile")}"
    export LEXIREAD_NATIVE_PROBE_DICT=en-en
    cd "$app"
    log="$output/eval-$book_name-$policy.log"
    if timeout 600s ./reader.lua "$KO_HOME/books/$book_name.epub" > "$log" 2>&1 \
        && grep -q 'LEXIREAD HINT EVAL PASS' "$log"; then
        grep -E 'LEXIREAD HINT EVAL PASS' "$log"
        exit 0
    fi
    tail -n 80 "$log" >&2
    exit 1
fi
if [[ "$action" == capture-hints ]]; then
    book_name="${1:?usage: windows.sh capture-hints <book>}"
    host="${LEXIREAD_REAL_BOOK_HOST:-stock}"
    book_path="$root/.lexiread-local/books/$book_name.epub"
    [[ -f "$book_path" ]] || { printf 'Missing book: %s\n' "$book_path" >&2; exit 2; }
    harness_new_profile "capture-hints-$book_name"
    real_book_setup "$KO_HOME"
    cp "$root/tests/hint_selection_capture.lua" "$KO_HOME/patches/2-lexiread-hint-capture.lua"
    output="$root/.lexiread-local/word-hint/captures"
    mkdir -p "$output"
    export KO_HOME
    export LEXIREAD_REAL_BOOK_MODE=capture
    export LEXIREAD_REAL_BOOK_NAME="$book_name"
    export LEXIREAD_REAL_BOOK_OUTPUT="$output"
    export LEXIREAD_REAL_BOOK_TSV="$root/tests/fixtures/real_book_words.tsv"
    export LEXIREAD_REAL_BOOK_AUTO_MIN_BAND=5
    export LEXIREAD_REAL_BOOK_LINE_SPACING="${LEXIREAD_REAL_BOOK_LINE_SPACING:-175}"
    export LEXIREAD_HINT_CAPTURE_SHA256="$(sha256sum "$book_path" | cut -d' ' -f1)"
    export LEXIREAD_NATIVE_PROBE_DICT=en-en
    cd "$app"
    log="$output/capture-$book_name.log"
    if timeout 1200s ./reader.lua "$KO_HOME/books/$book_name.epub" > "$log" 2>&1 \
        && grep -q 'LEXIREAD HINT CAPTURE PASS' "$log"; then
        grep -E 'LEXIREAD HINT CAPTURE PASS' "$log"
        exit 0
    fi
    tail -n 80 "$log" >&2
    exit 1
fi
if [[ "$action" == probe-real-multi || "$action" == sweep-real ]]; then
    book_name="${1:?usage: windows.sh probe-real-multi|sweep-real <book> [target]}"
    target_word="${2:-}"
    host="${LEXIREAD_REAL_BOOK_HOST:-stock}"
    case "$host" in
        stock|zenos|simpleui) ;;
        *) printf 'Unknown host: %s\n' "$host" >&2; exit 2 ;;
    esac
    book_path="$root/.lexiread-local/books/$book_name.epub"
    [[ -f "$book_path" ]] || { printf 'Missing book: %s\n' "$book_path" >&2; exit 2; }
    if [[ "$action" == sweep-real ]]; then
        harness_new_profile "$host-real-$book_name"
        real_book_setup "$KO_HOME"
        cp "$root/tests/real_book_sweep.lua" "$KO_HOME/patches/2-lexiread-real-book-probe.lua"
        export KO_HOME
        export LEXIREAD_REAL_BOOK_MODE=sweep
        export LEXIREAD_REAL_BOOK_TARGET_MODE=both
        export LEXIREAD_REAL_BOOK_NAME="$book_name"
        export LEXIREAD_REAL_BOOK_TARGET=""
        export LEXIREAD_REAL_BOOK_TSV="$root/tests/fixtures/real_book_words.tsv"
        export LEXIREAD_REAL_BOOK_OUTPUT="$root/.lexiread-local/word-labels/real-books/$book_name${LEXIREAD_REAL_BOOK_OUTPUT_SUFFIX:-}"
        export LEXIREAD_REAL_BOOK_AUTO_MIN_BAND="${LEXIREAD_REAL_BOOK_AUTO_MIN_BAND:-5}"
        export LEXIREAD_REAL_BOOK_LINE_SPACING="${LEXIREAD_REAL_BOOK_LINE_SPACING:-175}"
        export LEXIREAD_REAL_BOOK_FONT_SIZE="${LEXIREAD_REAL_BOOK_FONT_SIZE:-}"
        export LEXIREAD_NATIVE_PROBE_DICT=en-en
        export LEXIREAD_NATIVE_SCREENSHOTS="$LEXIREAD_REAL_BOOK_OUTPUT/screenshots"
        rm -rf "$LEXIREAD_REAL_BOOK_OUTPUT"
        mkdir -p "$LEXIREAD_REAL_BOOK_OUTPUT" "$LEXIREAD_NATIVE_SCREENSHOTS"
        cd "$app"
        log="$LEXIREAD_REAL_BOOK_OUTPUT/probe.log"
        if timeout 300s ./reader.lua "$KO_HOME/books/$book_name.epub" > "$log" 2>&1 \
            && grep -q 'LEXIREAD REAL BOOK SWEEP PASS' "$log"; then
            grep -E 'LEXIREAD REAL BOOK SWEEP PASS' "$log"
        else
            tail -n 80 "$log" >&2
            exit 1
        fi
        exit 0
    fi
    output="$root/.lexiread-local/word-labels/real-books/$book_name${LEXIREAD_REAL_BOOK_OUTPUT_SUFFIX:-}"
    rm -rf "$output"
    mkdir -p "$output"
    mapfile -t targets < <(awk -F '\t' -v book="$book_name" \
        'NR > 1 && $1 == book { gsub(/\r/, "", $2); print $2 }' \
        "$root/tests/fixtures/real_book_words.tsv")
    (( ${#targets[@]} > 0 )) || { printf 'No targets for %s\n' "$book_name" >&2; exit 2; }
    layouts=("${LEXIREAD_REAL_BOOK_FONT_SIZE:-}")
    if [[ -z "${LEXIREAD_REAL_BOOK_FONT_SIZE:-}" ]]; then
        layouts=(22 24 26 28 30 32 36)
    fi
    for target in "${targets[@]}"; do
        if [[ -n "$target_word" && "$target" != "$target_word" ]]; then continue; fi
        attempt_log="$output/$target-layout-attempts.log"
        rm -f "$attempt_log"
        target_ok=1
        for layout in "${layouts[@]}"; do
            export LEXIREAD_REAL_BOOK_FONT_SIZE="$layout"
            attempt="$output/.attempt-$target"
            rm -rf "$attempt"
            mkdir -p "$attempt"
            auto_ok=0; manual_ok=0
            run_real_book_once auto "$target" "$attempt/auto" \
                'LEXIREAD REAL BOOK PASS' || auto_ok=$?
            if (( auto_ok == 0 )); then
                run_real_book_once manual "$target" "$attempt/manual" \
                    'LEXIREAD REAL BOOK PASS' || manual_ok=$?
            fi
            if (( auto_ok == 0 && manual_ok == 0 )); then
                rm -rf "$output/$target-auto" "$output/$target-manual"
                mv "$attempt/auto" "$output/$target-auto"
                mv "$attempt/manual" "$output/$target-manual"
                rmdir "$attempt"
                printf 'LAYOUT DONE %s %s font=%s line_spacing=%s\n' \
                    "$book_name" "$target" "$layout" \
                    "${LEXIREAD_REAL_BOOK_LINE_SPACING:-175}" | tee -a "$attempt_log"
                target_ok=0
                break
            fi
            {
                printf 'LAYOUT MISS %s %s font=%s auto=%s manual=%s\n' \
                    "$book_name" "$target" "$layout" "$auto_ok" "$manual_ok"
                for mode_log in "$attempt"/*/probe.log; do
                    [[ -f "$mode_log" ]] || continue
                    printf '%s\n' "--- $mode_log"
                    tail -n 12 "$mode_log"
                done
            } | tee -a "$attempt_log"
            rm -rf "$attempt"
        done
        unset LEXIREAD_REAL_BOOK_FONT_SIZE
        if (( target_ok != 0 )); then
            printf 'No supported layout passed for %s/%s\n' "$book_name" "$target" >&2
            exit 1
        fi
        printf 'TARGET DONE %s %s\n' "$book_name" "$target"
        python3 -c 'import json,sys; row=json.load(open(sys.argv[1]))["targets"][0]; print("TARGET RESULT", row["word"], "auto="+str(row.get("auto")), "missed="+str(row.get("missed")))' \
            "$output/$target-auto/target-report.json"
    done
    python3 - "$book_name" "$output" <<'PY2'
import json, sys
from pathlib import Path
book, output = sys.argv[1], Path(sys.argv[2])
targets = []
for auto_path in sorted(output.glob("*-auto/target-report.json")):
    manual_name = auto_path.parent.name[:-5] + "-manual"
    manual_path = output / manual_name / "target-report.json"
    auto = json.loads(auto_path.read_text())
    manual = json.loads(manual_path.read_text())
    assert auto["book"] == book and manual["book"] == book
    assert auto["status"] == "pass" and manual["status"] == "pass"
    auto_target = auto["targets"][0]
    manual_target = manual["targets"][0]
    assert auto_target["word"] == manual_target["word"]
    assert auto_target.get("font_size") == manual_target.get("font_size"), \
        "auto/manual layouts differ"
    auto_target["manual"] = manual_target["manual"]
    auto_target["manual_tap"] = manual_target["tap"]
    auto_target["manual_hint"] = manual_target["hint"]
    auto_target["manual_hint_position"] = manual_target.get("hint_position")
    auto_target["layout"] = {
        "font_size": auto_target.get("font_size"),
        "line_spacing": auto_target.get("line_spacing"),
    }
    auto_target["status"] = "pass"
    targets.append(auto_target)
assert targets, f"No target reports for {book}"
report = {"book": book, "mode": "target", "status": "pass",
          "passed": len(targets), "targets": targets}
(output / "target-report.json").write_text(json.dumps(report, indent=2) + "\n")
print(f"LEXIREAD REAL BOOK PASS {book} targets {len(targets)} auto-or-recorded-miss + manual")
PY2
    grep -q 'LEXIREAD REAL BOOK PASS' "$output"/*/probe.log
    exit 0
fi
if (( $# > 0 )); then profile="$1"; shift; fi
if [[ "$action" == probe ]]; then
    dictionary_name="LexiRead Test English"
    if (( $# > 0 )); then
        case "$1" in
            html) dictionary_name="LexiRead Test HTML" ;;
            gcide) dictionary_name="GNU GCIDE Test" ;;
            wordnet) dictionary_name="Princeton WordNet Test" ;;
            bundled) dictionary_name="lexiread-hints" ;;
            *) dictionary_name="$1" ;;
        esac
        shift
    fi
elif (( $# > 0 )); then
    book="$1"
    shift
fi

case "$profile" in
    stock) companion= ;;
    zenos) companion=zenos ;;
    simpleui) companion=simpleui ;;
    *) printf 'Unknown profile: %s\n' "$profile" >&2; exit 2 ;;
esac
companion_zip="$root/.lexiread-local/$companion.koplugin.zip"
if [[ "$companion" == zenos && -n "${LEXIREAD_ZENOS_ZIP:-}" ]]; then
    companion_zip="$LEXIREAD_ZENOS_ZIP"
fi

case "$book" in
    first|second) book_source="$fixtures/$book.epub" ;;
    alice|sherlock) book_source="$root/.lexiread-local/books/$book.epub" ;;
    *) printf 'Choose first, second, alice, or sherlock.\n' >&2; exit 2 ;;
esac
if [[ ! -f "$book_source" ]]; then
    printf 'Missing %s. Generate the fixtures or run python tools/fetch_test_books.py.\n' "$book_source" >&2
    exit 2
fi

export KO_HOME="$test_root/profiles/$profile"
if [[ "$action" == launch && ( "$book" == alice || "$book" == sherlock ) ]]; then
    KO_HOME="$test_root/profiles/$profile-real-books"
fi
if [[ "$action" == probe ]]; then
    harness_new_profile "$profile-probe"
    mkdir -p "$KO_HOME/patches"
    cp "$root/tests/native_probe.lua" "$KO_HOME/patches/2-lexiread-native-probe.lua"
    export LEXIREAD_NATIVE_PROBE=1
    export LEXIREAD_NATIVE_PROBE_DICT="$dictionary_name"
    if [[ "$dictionary_name" == "en-en" ]]; then
        export LEXIREAD_NATIVE_PROBE_DEFINITION="A difficult question or riddle"
        export LEXIREAD_NATIVE_PROBE_HINT="A difficult question or riddle"
    fi
    if [[ "$dictionary_name" == "lexiread-hints" ]]; then
        export LEXIREAD_NATIVE_PROBE_DEFINITION="confusing problem or puzzle"
        export LEXIREAD_NATIVE_PROBE_HINT="confusing problem or puzzle"
    fi
    export LEXIREAD_NATIVE_SCREENSHOTS="$root/.lexiread-local/ux/$(basename "$KO_HOME")"
    mkdir -p "$LEXIREAD_NATIVE_SCREENSHOTS"
    if [[ "$profile" == zenos ]]; then
        mkdir -p "$KO_HOME/settings/ZenOS"
        printf '%s\n' 'return { _meta = { quickstart_shown_for_version = "4.4.1", quickstart_completed = true } }' \
            > "$KO_HOME/settings/ZenOS/config.lua"
    elif [[ "$profile" == simpleui ]]; then
        mkdir -p "$KO_HOME/settings/simpleui"
        printf '%s\n' 'return { simpleui_onboarding_done = true }' > "$KO_HOME/settings/simpleui/sui_settings.lua"
    fi
fi
mkdir -p "$KO_HOME"/{plugins,data/dict,books}
for dictionary in "$fixtures"/dictionary*; do
    cp -a "$dictionary" "$KO_HOME/data/dict/"
done
if [[ "${dictionary_name:-}" == "en-en" || "$action" == launch ]] \
    && [[ -f "$en_en/en-en.ifo" ]]; then
    harness_link_en_en "$en_en" "$KO_HOME/data/dict/en-en"
fi
cp "$fixtures/"*.epub "$KO_HOME/books/"
if [[ "$book" == alice || "$book" == sherlock ]]; then
    cp "$book_source" "$KO_HOME/books/"
fi
plugin_source="${LEXIREAD_PLUGIN_SOURCE:-$root/lexiread.koplugin}"
cp -a "$plugin_source" "$KO_HOME/plugins/"
if [[ -n "$companion" && ! -d "$KO_HOME/plugins/$companion.koplugin" ]]; then
    python3 -m zipfile -e "$companion_zip" "$KO_HOME/plugins"
fi

case "$action" in
    launch)
        cd "$app"
        exec ./reader.lua "$KO_HOME/books/$book.epub" ;;
    probe)
        cd "$app"
        log="$LEXIREAD_NATIVE_SCREENSHOTS/probe.log"
        if ./reader.lua "$KO_HOME/books/$book.epub" > "$log" 2>&1; then
            grep -E 'LEXIREAD NATIVE PASS' "$log"
        else
            tail -n 65 "$log" >&2
            exit 1
        fi ;;
    *)
        printf 'Usage: %s [test [suite] | dictionaries | real-world | showcase-empty | showcase-populated | launch [profile] [book] | probe [profile] [dictionary] | probe-real [profile] <book.epub> <word> | probe-real-multi <book> [word] | sweep-real <book> | capture-hints <book> | eval-hints <book> <policy> [profile] [targets]\n' "$0" >&2
        exit 2 ;;
esac

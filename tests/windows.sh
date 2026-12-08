#!/usr/bin/env bash
set -euo pipefail

root="$(cd "$(dirname "$0")/.." && pwd)"
app="$HOME/lexiread-test/install/lib/koreader"
fixtures="$root/.lexiread-local/fixtures"
action=test
profile=stock
book=first
if (( $# > 0 )); then action="$1"; shift; fi

if [[ "$action" == test ]]; then
    cd "$app"
    exec ./luajit -l setupkoenv "$root/tests/run.lua" "$root" "$@"
fi
if [[ "$action" == dictionaries ]]; then
    cd "$app"
    names=("LexiRead Test English" "LexiRead Test HTML" "GNU GCIDE Test" "Princeton WordNet Test")
    folders=(dictionary dictionary-html dictionary-gcide dictionary-wn)
    en_en="$root/.lexiread-local/dicts/en-en/en-en"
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
if (( $# > 0 )); then profile="$1"; shift; fi
if [[ "$action" == probe ]]; then
    dictionary_name="LexiRead Test English"
    if (( $# > 0 )); then
        case "$1" in
            html) dictionary_name="LexiRead Test HTML" ;;
            gcide) dictionary_name="GNU GCIDE Test" ;;
            wordnet) dictionary_name="Princeton WordNet Test" ;;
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

if [[ "$book" != first && "$book" != second ]]; then
    printf 'Choose first or second EPUB.\n' >&2
    exit 2
fi

export KO_HOME="$HOME/lexiread-test/profiles/$profile"
if [[ "$action" == probe ]]; then
    mkdir -p "$HOME/lexiread-test/profiles"
    KO_HOME="$(mktemp -d "$HOME/lexiread-test/profiles/$profile-probe.XXXXXXXX")"
    mkdir -p "$KO_HOME/patches"
    cp "$root/tests/native_probe.lua" "$KO_HOME/patches/2-lexiread-native-probe.lua"
    export LEXIREAD_NATIVE_PROBE=1
    export LEXIREAD_NATIVE_PROBE_DICT="$dictionary_name"
    if [[ "$dictionary_name" == "en-en" ]]; then
        export LEXIREAD_NATIVE_PROBE_DEFINITION="A difficult question or riddle"
        export LEXIREAD_NATIVE_PROBE_HINT="A difficult question or riddle"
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
    && [[ -d "$root/.lexiread-local/dicts/en-en/en-en" ]]; then
    cp -a "$root/.lexiread-local/dicts/en-en/en-en" "$KO_HOME/data/dict/en-en"
fi
cp "$fixtures/"*.epub "$KO_HOME/books/"
plugin_source="${LEXIREAD_PLUGIN_SOURCE:-$root/lexiread.koplugin}"
cp -a "$plugin_source" "$KO_HOME/plugins/"
if [[ -n "$companion" && ! -d "$KO_HOME/plugins/$companion.koplugin" ]]; then
    python3 -m zipfile -e "$root/.lexiread-local/$companion.koplugin.zip" "$KO_HOME/plugins"
fi

case "$action" in
    launch)
        cd "$app"
        exec ./reader.lua "$KO_HOME/books/$book.epub" ;;
    probe)
        cd "$app"
        log="$LEXIREAD_NATIVE_SCREENSHOTS/probe.log"
        if ./reader.lua "$KO_HOME/books/$book.epub" > "$log" 2>&1; then
            grep -E 'LEXIREAD NATIVE (CHECK|PASS)' "$log"
        else
            tail -n 65 "$log" >&2
            exit 1
        fi ;;
    *)
        printf 'Usage: %s [test [suite] | dictionaries | launch [profile] [book] | probe [profile] [dictionary]]\n' "$0" >&2
        exit 2 ;;
esac

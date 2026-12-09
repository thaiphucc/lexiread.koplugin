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
if [[ "$action" == real-world ]]; then
    cd "$app"
    python3 "$root/tests/real_world.py" "$root/.lexiread-local/books"
    python3 "$root/tests/make_fixtures.py" "$fixtures" \
        --dictd-directory /usr/share/dictd --words "$root/.lexiread-local/books/real_words.txt"
    en_en="$root/.lexiread-local/dicts/en-en/en-en"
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
        mkdir -p "$HOME/lexiread-test/profiles"
        KO_HOME="$(mktemp -d "$HOME/lexiread-test/profiles/showcase-empty.XXXXXXXX")"
        mkdir -p "$KO_HOME"/{patches,plugins,data/dict,books}
        cp -a "$root/lexiread.koplugin" "$KO_HOME/plugins/"
        cp -a "$root/.lexiread-local/fixtures/dictionary" "$KO_HOME/data/dict/dictionary"
        cp -a "$root/.lexiread-local/dicts/en-en/en-en" "$KO_HOME/data/dict/en-en"
        cp "$root/.lexiread-local/fixtures/"*.epub "$KO_HOME/books/"
        mode=empty
    else
        KO_HOME="$(ls -dt "$HOME/lexiread-test/profiles/stock-probe."* 2>/dev/null | head -1)"
        [[ -n "$KO_HOME" ]] || { printf 'No populated stock-probe profile found\n' >&2; exit 2; }
        rm -rf "$KO_HOME/plugins/lexiread.koplugin"
        cp -a "$root/lexiread.koplugin" "$KO_HOME/plugins/"
        mode=populated
    fi
    mkdir -p "$KO_HOME/patches"
    cp "$root/tests/showcase_probe.lua" "$KO_HOME/patches/2-lexiread-showcase.lua"
    export KO_HOME
    export LEXIREAD_SHOWCASE="$mode"
    export LEXIREAD_NATIVE_SCREENSHOTS="$root/.lexiread-local/ux/showcase-$mode"
    rm -rf "$LEXIREAD_NATIVE_SCREENSHOTS"
    mkdir -p "$LEXIREAD_NATIVE_SCREENSHOTS"
    log="$LEXIREAD_NATIVE_SCREENSHOTS/probe.log"
    if ./reader.lua "$KO_HOME/books/first.epub" > "$log" 2>&1; then
        grep -E 'LEXIREAD SHOWCASE' "$log"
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
    book_path="${1:?usage: windows.sh probe-real [profile] <book.epub> <word>}"
    word="${2:?usage: windows.sh probe-real [profile] <book.epub> <word>}"
    book_path="$(realpath "$book_path")"
    [[ -f "$book_path" ]] || { printf 'Missing book: %s\n' "$book_path" >&2; exit 2; }
    case "$profile" in
        stock) companion= ;;
        zenos) companion=zenos ;;
        simpleui) companion=simpleui ;;
        *) printf 'Unknown profile: %s\n' "$profile" >&2; exit 2 ;;
    esac
    mkdir -p "$HOME/lexiread-test/profiles"
    KO_HOME="$(mktemp -d "$HOME/lexiread-test/profiles/$profile-real.XXXXXXXX")"
    mkdir -p "$KO_HOME"/{patches,plugins,data/dict,books}
    cp "$root/tests/real_book_probe.lua" "$KO_HOME/patches/2-lexiread-real-book-probe.lua"
    cp -a "$root/.lexiread-local/dicts/en-en/en-en" "$KO_HOME/data/dict/en-en"
    cp "$book_path" "$KO_HOME/books/$(basename "$book_path")"
    cp -a "${LEXIREAD_PLUGIN_SOURCE:-$root/lexiread.koplugin}" "$KO_HOME/plugins/"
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
        grep -E 'LEXIREAD REAL BOOK (CHECK|PASS)' "$log"
    else
        tail -n 65 "$log" >&2
        exit 1
    fi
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

export KO_HOME="$HOME/lexiread-test/profiles/$profile"
if [[ "$action" == launch && ( "$book" == alice || "$book" == sherlock ) ]]; then
    KO_HOME="$HOME/lexiread-test/profiles/$profile-real-books"
fi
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
    && [[ -d "$root/.lexiread-local/dicts/en-en/en-en" ]]; then
    cp -a "$root/.lexiread-local/dicts/en-en/en-en" "$KO_HOME/data/dict/en-en"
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
            grep -E 'LEXIREAD NATIVE (CHECK|PASS)' "$log"
        else
            tail -n 65 "$log" >&2
            exit 1
        fi ;;
    *)
        printf 'Usage: %s [test [suite] | dictionaries | real-world | showcase-empty | showcase-populated | launch [profile] [book] | probe [profile] [dictionary] | probe-real [profile] <book.epub> <word>\n' "$0" >&2
        exit 2 ;;
esac

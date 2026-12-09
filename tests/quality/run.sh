#!/usr/bin/env bash
set -euo pipefail

root="$(cd "$(dirname "$0")/../.." && pwd)"
default_runtime="${HOME:-$root/.lexiread-local/koreader-runtime}/lexiread-test/install/lib/koreader"

case "${1:-}" in
    test)
        runtime="${2:-$default_runtime}"
        if [[ -x "$runtime/luajit" ]]; then
            lua="$runtime/luajit"
        else
            lua="$(command -v luajit || command -v lua5.1 || command -v lua || true)"
            [[ -n "$lua" ]] || { printf 'Lua is unavailable. Provide the KOReader runtime directory.\n' >&2; exit 2; }
        fi
        "$lua" "$root/tests/quality/context.lua" "$root"
        "$lua" "$root/tests/quality/context_anchored.lua" "$root"
        ;;
    lookups)
        book="$(realpath "${2:?pass a real EPUB, such as .lexiread-local/books/alice.epub}")"
        out="${3:?pass a directory for screenshots and the log}"
        width="${4:-430}"
        height="${5:-620}"
        runtime="${6:-$default_runtime}"
        [[ -f "$book" && -x "$runtime/reader.lua" ]] || { printf 'EPUB or KOReader runtime not found.\n' >&2; exit 2; }
        [[ "$width" =~ ^[1-9][0-9]*$ && "$height" =~ ^[1-9][0-9]*$ ]] || { printf 'Viewport must be in pixels.\n' >&2; exit 2; }
        host="${LEXIREAD_QUALITY_HOST:-stock}"
        case "$host" in
            stock|zenos|simpleui) ;;
            *) printf 'Unknown UI host: %s\n' "$host" >&2; exit 2 ;;
        esac
        mkdir -p "$out"
        export LEXIREAD_QUALITY_OUTPUT
        LEXIREAD_QUALITY_OUTPUT="$(mktemp -d "$(realpath "$out")/lookups.XXXXXXXX")"
        mkdir -p "$HOME/lexiread-test/profiles"
        export KO_HOME
        KO_HOME="$(mktemp -d "$HOME/lexiread-test/profiles/quality-lookups.XXXXXXXX")"
        export EMULATE_READER=1
        export LEXIREAD_QUALITY_HOST="$host"
        export LEXIREAD_QUALITY_COLOR="${LEXIREAD_QUALITY_COLOR:-0}"
        export LEXIREAD_QUALITY_NIGHT="${LEXIREAD_QUALITY_NIGHT:-0}"
        mkdir -p "$KO_HOME"/{books,patches,plugins,settings}
        cp "$book" "$KO_HOME/books/"
        if [[ -n "${LEXIREAD_QUALITY_PACKAGE:-}" ]]; then
            python3 -m zipfile -e "$LEXIREAD_QUALITY_PACKAGE" "$KO_HOME/plugins"
        else
            cp -a "$root/lexiread.koplugin" "$KO_HOME/plugins/"
        fi
        if [[ "$host" != stock ]]; then
            companion="$root/.lexiread-local/$host.koplugin.zip"
            if [[ ! -f "$companion" ]]; then
                printf 'LEXIREAD QUALITY SKIP host=%s missing=%s\n' "$host" "$companion"
                printf 'Host %s unavailable; install its companion archive in .lexiread-local.\n' "$host" >&2
                exit 3
            fi
            python3 -m zipfile -e "$companion" "$KO_HOME/plugins"
        fi
        if [[ "$host" == zenos ]]; then
            mkdir -p "$KO_HOME/settings/ZenOS"
            printf 'return { _meta = { quickstart_shown_for_version = "4.4.1", quickstart_completed = true } }\n' \
                > "$KO_HOME/settings/ZenOS/config.lua"
        elif [[ "$host" == simpleui ]]; then
            mkdir -p "$KO_HOME/settings/simpleui"
            printf 'return { simpleui_onboarding_done = true }\n' > "$KO_HOME/settings/simpleui/sui_settings.lua"
        fi
        cp "$root/tests/quality/lookups.lua" "$KO_HOME/patches/2-lexiread-quality.lua"
        color=false
        if [[ "$LEXIREAD_QUALITY_COLOR" == "1" ]]; then color=true; fi
        printf 'return { sdl_window = { width = %s, height = %s }, color_rendering = %s }\n' \
            "$width" "$height" "$color" > "$KO_HOME/settings.reader.lua"
        printf 'Host: %s\nColor: %s\nNight: %s\nViewport: %sx%s\nEvidence directory: %s\nTest profile: %s\n' \
            "$host" "$color" "$LEXIREAD_QUALITY_NIGHT" "$width" "$height" \
            "$LEXIREAD_QUALITY_OUTPUT" "$KO_HOME"
        cd "$runtime"
        log="$LEXIREAD_QUALITY_OUTPUT/probe.log"
        if timeout 90s ./reader.lua "$KO_HOME/books/$(basename "$book")" >"$log" 2>&1; then
            if grep 'LEXIREAD QUALITY SKIP' "$log"; then
                printf 'The quality probe skipped a required surface; see the evidence log.\n' >&2
                exit 3
            elif grep 'LEXIREAD QUALITY PASS' "$log"; then
                :
            else
                printf 'The quality probe exited without a result.\n' >&2
                tail -35 "$log" >&2
                exit 1
            fi
        else
            tail -35 "$log" >&2
            exit 1
        fi
        ;;
    *)
        printf 'Usage: %s test [koreader-runtime]\n       %s lookups <epub> <output-dir> [width height] [koreader-runtime]\n' "$0" "$0" >&2
        printf 'Environment: LEXIREAD_QUALITY_HOST=stock|zenos|simpleui, LEXIREAD_QUALITY_COLOR=1, LEXIREAD_QUALITY_NIGHT=1\n' >&2
        exit 2
        ;;
esac

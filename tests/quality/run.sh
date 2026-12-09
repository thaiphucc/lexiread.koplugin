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
        exec "$lua" "$root/tests/quality/context.lua" "$root"
        ;;
    lookups)
        book="$(realpath "${2:?pass a real EPUB, such as .lexiread-local/books/alice.epub}")"
        out="${3:?pass a directory for screenshots and the log}"
        width="${4:-430}"
        height="${5:-620}"
        runtime="${6:-$default_runtime}"
        [[ -f "$book" && -x "$runtime/reader.lua" ]] || { printf 'EPUB or KOReader runtime not found.\n' >&2; exit 2; }
        [[ "$width" =~ ^[1-9][0-9]*$ && "$height" =~ ^[1-9][0-9]*$ ]] || { printf 'Viewport must be in pixels.\n' >&2; exit 2; }
        mkdir -p "$out"
        export LEXIREAD_QUALITY_OUTPUT
        LEXIREAD_QUALITY_OUTPUT="$(mktemp -d "$(realpath "$out")/lookups.XXXXXXXX")"
        mkdir -p "$HOME/lexiread-test/profiles"
        export KO_HOME
        KO_HOME="$(mktemp -d "$HOME/lexiread-test/profiles/quality-lookups.XXXXXXXX")"
        export EMULATE_READER=1
        mkdir -p "$KO_HOME"/{books,patches,plugins}
        cp "$book" "$KO_HOME/books/"
        if [[ -n "${LEXIREAD_QUALITY_PACKAGE:-}" ]]; then
            python3 -m zipfile -e "$LEXIREAD_QUALITY_PACKAGE" "$KO_HOME/plugins"
        else
            cp -a "$root/lexiread.koplugin" "$KO_HOME/plugins/"
        fi
        cp "$root/tests/quality/lookups.lua" "$KO_HOME/patches/2-lexiread-quality.lua"
        color=false
        if [[ "${LEXIREAD_QUALITY_COLOR:-0}" == "1" ]]; then color=true; fi
        printf 'return { sdl_window = { width = %s, height = %s }, color_rendering = %s }\n' \
            "$width" "$height" "$color" > "$KO_HOME/settings.reader.lua"
        printf 'Evidence directory: %s\nTest profile: %s\n' "$LEXIREAD_QUALITY_OUTPUT" "$KO_HOME"
        cd "$runtime"
        log="$LEXIREAD_QUALITY_OUTPUT/probe.log"
        if timeout 90s ./reader.lua "$KO_HOME/books/$(basename "$book")" >"$log" 2>&1; then
            if grep 'LEXIREAD QUALITY PASS' "$log"; then
                :
            elif grep 'LEXIREAD QUALITY SKIP' "$log"; then
                grep 'LEXIREAD QUALITY SKIP' "$log"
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
        exit 2
        ;;
esac

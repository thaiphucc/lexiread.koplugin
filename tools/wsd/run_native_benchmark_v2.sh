#!/usr/bin/env bash
# Run the synthetic WSD v2 page benchmark on the configured KOReader runtime.
#
# This is a desktop/native-runtime launcher. It does not install a runtime,
# emulator, target firmware or dependencies. The output directory is claimed
# atomically with mkdir and removed only if this launcher created it and then
# failed, so concurrent launches cannot overwrite each other's reports.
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
    printf 'Refusing to reuse native v2 benchmark output: %s\n' "$out" >&2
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

export LEXIREAD_WSD_PAGE_V2_REPORTS="$out"
export LEXIREAD_WSD_PAGE_V2_WARM="${LEXIREAD_WSD_PAGE_V2_WARM:-200}"

# One policy per process so first-use timing is not warmed by the other policy.
for policy in confidence top_score; do
    LEXIREAD_WSD_PAGE_V2_POLICY="$policy" \
        bash "$root/tests/windows.sh" test wsd_page_v2
    [[ -s "$out/$policy.json" ]] || {
        printf 'Missing report for policy %s\n' "$policy" >&2
        exit 1
    }
done
python3 "$root/tools/wsd/native_summary_v2.py" \
    --report "$out/confidence.json" \
    --report "$out/top_score.json" \
    --out "$out/summary.json"
claimed=0
printf 'WSD NATIVE V2 BENCHMARK COMPLETE output=%s\n' "$out"
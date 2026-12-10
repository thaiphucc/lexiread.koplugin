#!/usr/bin/env bash

# Canonicalize once so cleanup can prove it is deleting only this run's
# profile, including when the test root is relative or contains spaces.
test_root="${LEXIREAD_TEST_ROOT:-${HOME:-$root/.lexiread-local/koreader-runtime}/lexiread-test}"

harness_new_profile() {
    local profile_parent="$test_root/profiles"
    mkdir -p -- "$profile_parent" || return
    harness_profile_parent="$(realpath -m -- "$profile_parent")" || return
    harness_profile="$(mktemp -d "$harness_profile_parent/$1.XXXXXXXX")" || return
    harness_profile="$(realpath -m -- "$harness_profile")" || return
    export KO_HOME="$harness_profile"
    trap 'harness_finish_profile "$?"' EXIT
    trap 'exit 130' INT
    trap 'exit 143' TERM
}

harness_finish_profile() {
    local status="$1"
    if [[ "${LEXIREAD_KEEP_PROFILE:-0}" == 1 ]]; then
        printf 'Retained test profile: %s\n' "$harness_profile"
    elif [[ -z "${harness_profile:-}" || -z "${harness_profile_parent:-}" \
        || "${harness_profile%/*}" != "$harness_profile_parent" ]] \
        || [[ -L "$harness_profile" ]] \
        || [[ "$(realpath -m -- "$harness_profile")" != "$harness_profile" ]] \
        || ! rm -rf -- "$harness_profile"; then
        printf 'Could not remove test profile: %s\n' "${harness_profile:-unknown}" >&2
        if (( status == 0 )); then status=1; fi
    fi
    exit "$status"
}

harness_link_en_en() {
    local source="$1" destination="$2" file
    [[ -f "$source/en-en.ifo" ]] || {
        printf 'Missing en-en. Run python tools/fetch_dictionary.py.\n' >&2
        return 2
    }
    mkdir -p "$destination"
    # KOReader's discovery needs a regular .ifo file in this profile.
    cp -- "$source/en-en.ifo" "$destination/"
    # sdcv writes its generated offset caches inside the profile.
    for file in "$source"/en-en.{idx,idx.gz,dict,dict.dz,syn}; do
        if [[ -f "$file" ]]; then ln -s -- "$file" "$destination/${file##*/}"; fi
    done
}

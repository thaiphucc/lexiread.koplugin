# In-app updates

LexiRead can check for a newer stable release, download it over Wi-Fi, verify it, and install it without a computer or an external plugin marketplace. The updater is part of LexiRead; App Store is not required.

## Upgrading to v0.7.3

Versions v0.6.0 through v0.7.2 require a one-time manual upgrade. Their
in-app installers expect the older index, which v0.7.3 replaces with a new
word-label database. The old installer can offer the update and then reject
the ZIP during verification.

Close KOReader. Move the existing LexiRead plugin folder outside the plugins
directory so you can restore it if needed. Extract the new
[LexiRead ZIP](https://github.com/thaiphucc/lexiread.koplugin/releases/tag/v0.7.3)
into the plugins directory and restart KOReader. Keep the KOReader settings
directory in place to preserve your vocabulary, lookup history and review
progress. Once v0.7.3 is running, use the in-app updater for later stable
releases.

## User workflow

Open **Tools > LexiRead > About and updates**.

- **Check for updates** starts a manual check and shows the result. Connect KOReader to the internet before checking.
- **Check on book open (once a day)** is off by default. With it enabled, opening a book while online can trigger a check at most once every 24 hours. It asks before downloading or installing an update.
- **Installed version** shows the version read from `_meta.lua`.

If no update is available, LexiRead reports that the installed version is current. If an update is available, the review sheet shows the installed version, available version, release date, download size, release notes, **Download and install**, and **Later**. Nothing is downloaded without that action.

## Trusted source

The updater uses only:

`https://api.github.com/repos/thaiphucc/lexiread.koplugin/releases/latest`

Accepted release assets are:

- `lexiread.koplugin.zip`
- `lexiread.koplugin.zip.sha256`

The JSON parser requires a published stable release, a valid semantic version tag, and both assets for an update. Drafts, prereleases, invalid tags, missing assets, and non-GitHub download URLs are rejected. The URL must point to `github.com/thaiphucc/lexiread.koplugin/releases/download/`.

The release workflow attaches both files to the draft release. Installing an update never executes code from the archive before validation.

## Network behavior

Network access happens only after the user opens the updater, or when the optional automatic check is enabled.

- HTTPS is required.
- Network transfers run in KOReader's native `Trapper:dismissableRunInSubprocess`, so a slow request does not block the UI coroutine. Verification and installation stay serialized after the transfer.
- The GitHub API request sends a `User-Agent` and `Accept: application/vnd.github+json`.
- ETag data and the last successful response are stored in LexiRead's settings database. A `304 Not Modified` response reuses the cached metadata.
- LuaSec `ssl.https` provides TLS transport; `socketutil` provides connection and total-download timeouts.
- HTTPS redirects are followed by LexiRead, one hop at a time, with a five-hop limit and rejection of any downgrade to HTTP.
- Offline, DNS failure, HTTP errors, malformed JSON, and rate-limit responses produce distinct messages.
- No GitHub token or account is required.
- Vocabulary, lookup history, book paths, and reading data are never uploaded.

## Verification before installation

The updater treats SHA-256 as an integrity check, not an independent signature. The archive comes from the official release, and the checksum asset is checked against the downloaded file.

`lexiread/update/package.lua` then verifies the archive:

- One root: `lexiread.koplugin`.
- Required files: `main.lua`, `_meta.lua`, `LICENSE`, `HINTS-LICENSE.md`, `lexiread-hints.db`, `lexiread-word-labels.db`, `lexiread/reference-licenses/WORD-LABELS-PROVENANCE.md`, `lexiread/hints.lua`, `lexiread/hint_quality.lua`, `lexiread/word_labels.lua`, `lexiread/auto_hints.lua`, `lexiread/store.lua`, `lexiread/overlay.lua`, and `lexiread/library.lua`.
- `.lua` files, the two bundled `.db` files (hint glossary and label index), and the plugin/glossary/provenance notices are allowed. Other file types are rejected.
- Absolute paths, Windows-style paths, `..` segments, duplicate paths, empty paths, symlinks, and unexpected file types are rejected.
- The `_meta.lua` version must match the release tag.

The archive is read with `ffi/archiver`. The updater does not call `require` or `dofile` on any downloaded file.

## Staging, installation, and rollback

The updater resolves the loaded plugin directory from `debug.getinfo(1, "S").source` in `main.lua`, rather than assuming `DataStorage:getDataDir() .. "/plugins"`.

1. Extract the verified archive to `lexiread.koplugin.update-<timestamp>` beside the installed plugin.
2. Confirm extraction produced the expected files.
3. Back up the vocabulary database with SQLite `VACUUM INTO`.
4. Rename the installed plugin to `lexiread.koplugin.backup-<timestamp>`.
5. Rename the staging directory into the installed path.
6. If replacement fails, rename the backup back.
7. Record the pending version and recovery paths.
8. Show the restart choice.

If the installed directory cannot be identified, installation is refused. A failure never intentionally leaves a partially overwritten plugin.

The database backup is written under `DataStorage:getSettingsDir()` with a versioned, timestamped name. The updater keeps the two most recent database backups and does not delete the only valid copy.

## Restart and recovery

LexiRead asks before restarting.

- **Restart now** uses `UIManager:restartKOReader()` when the device supports it; on unsupported devices it exits so the user can reopen KOReader.
- **Restart later** leaves the old code running and records the pending version. LexiRead explains that the new files are installed but not active.

On the next plugin start:

- If the running version matches the pending version, LexiRead removes the plugin recovery backup and clears the pending state.
- If the running version is still older, LexiRead reminds the user that a restart is required.

The running process never reports the new version as active merely because files were copied.

## Failure states

The UI distinguishes checking, up to date, update available, downloading, verifying, installing, installed with restart required, download failure, checksum/archive verification failure, installation failure, offline, and GitHub rate limiting. Download failures and verification failures remove the temporary archive. Installation failures restore the previous plugin directory when the platform permits it.

## Limitations

- Physical device replacement and rollback behavior has only been exercised on the Linux/WSLg test host. Kobo, Kindle, Android, and other filesystems need device verification before relying on rollback.
- The downloaded archive is verified with the published checksum, not a cryptographic signature. A compromised GitHub account could replace both files.
- The downloader shows the release size and a status message, not a byte-accurate progress bar.
- Automatic checking is optional and disabled by default; there is no continuous polling.
- A plugin release must include both assets before the updater can install it. Older releases without the checksum asset are still reported as current, but cannot be installed through this updater.

## Verification

The development harness covers semantic version comparison, release
filtering, HTTPS and ETag behavior, rate limits, offline failures, archive
path and type checks, checksum verification, extraction, installation,
rollback, and database preservation. Native checks cover the normal reading
workflow with the updater loaded and the About and updates menu. They do not
download a public update.

The development harness is not included in the public source distribution.

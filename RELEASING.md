# Releasing a new version

A short checklist so every release is safe to auto-update into.

## Before you publish

1. **Bump the version** in `main.py` (`VERSION = "1.5"`), add the changelog entry
   in `strings.py` (`cl_vXX`) and wire it into the bell list, `CHANGELOG` in `main.py`.
2. **Run the tests:** `python -m unittest discover -s tests` — all green. They also open
   every page once.
3. **Check the versions** in `requirements-release.txt`. The release is built with exactly
   these, and yt-dlp should be the newest one.
4. **Build:** `build_exe.bat`. At the end it prints the **SHA256** of
   `dist\Multitool.exe` and writes `dist\Multitool.exe.sha256`.

## Publishing the GitHub release

**Automatic (recommended):** add `.github/release-notes/<tag>.md` (with `{SHA256}` where the hash
belongs), push, then *Actions → release → Run workflow* and enter the tag. GitHub runs the tests, builds the exe with
`build_exe.bat`, starts the exe once and publishes the release with its checksum as **Latest**.

**By hand:**

1. Create the release for the new tag (e.g. `v1.5`).
2. If you ship the prebuilt `.exe` as an asset, you **must** also publish its
   checksum, or the one-click updater will refuse to install it:
   - attach `Multitool.exe.sha256` (or a `SHA256SUMS` file), **or**
   - paste a line into the release notes like:
     ```
     SHA256  Multitool.exe  <64-hex-hash>
     ```
   The updater looks for a `Multitool.exe.sha256` / `SHA256SUMS` / `checksums.txt` asset
   first, then scans the release notes for the hash next to `Multitool.exe`. The exe itself
   has to be called `Multitool.exe`.
3. Mark it **Latest**.

## Why the checksum matters

`do_update()` downloads the new `.exe`, computes its SHA256 and compares it to
the published value **before** replacing the running program. A corrupted or
tampered download never runs; without a checksum it won't auto-install at all
and the user is sent to the release page instead.

> ⚠️ **Important:** a SHA256 published **in the same release** only protects
> against a corrupted or truncated download — it does **not** protect against a
> hijacked GitHub account, since an attacker who controls the release would
> simply publish a matching hash for their own file. The real defence against
> that is account security (2FA), below.

The checksum protects the download path. The account itself is protected by:

## Account hygiene (do this once)

- **Enable 2FA** on the GitHub account. A self-updater means a hijacked account
  could otherwise push an update to every user — 2FA is the main defence.
- Keep the repo's release permissions tight; don't add write access you don't need.
- Consider code-signing the `.exe` later to remove SmartScreen/AV false
  positives (needs a paid certificate).

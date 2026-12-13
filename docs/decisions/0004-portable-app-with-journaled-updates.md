# 0004. A portable app, updated by a journaled script

- Status: Accepted
- Date: 2026-12-13

## Context

DesktopNote should run without an installer or administrator rights, and an update must never
leave a broken app, even if the computer loses power halfway.

## Decision

The release is a folder built with PyInstaller, shipped as a zip with its SHA-256 checksum. The
updater (`updates.py`) downloads a release, checks the checksum and unpacks it into an update folder in the app folder.
After the app quits, a hidden PowerShell script swaps the files listed in the release's manifest
and starts the new version, which must confirm that it started. If the swap fails or the new
version doesn't confirm, the old files come back. A journal records each step, so an update cut
short is undone, or finished if the new version had started, at the next start or login. An
update never changes the notes.

## Alternatives considered

- An installer (MSI or similar): needs installation rights and an uninstaller, and the app has
  nothing to install outside its folder.
- Replacing files from the running app: Windows locks the files of a running program.

## Consequences

Updates need a release build; from source, the updater opens the release page. The script, the
journal and the manifest must stay compatible between consecutive versions.

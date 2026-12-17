# Releasing

Releases are portable folder apps for 64-bit Windows 10 and 11, published as GitHub Releases.

Changes go to `dev` as they are made. `main` holds the latest release and moves up to `dev` when
one is published; between releases it also takes changes to documentation and repository settings
(such as Dependabot's), but no code.

## Build locally

```powershell
.\.venv\Scripts\pip install -r scripts\release-requirements.txt
.\.venv\Scripts\python scripts\build.py
```

This writes `dist\DesktopNote\` and `dist\DesktopNote-<version>-win64.zip` with a `.sha256` file.
The build packs only the Qt modules the app uses and leaves out unused Qt plugins and standard
library modules (see the lists at the top of `scripts/build.py`).

## Check before a release

- Unit tests pass, and `tools/align_audit.py` reports every pair within 1 px.
- The built `DesktopNote.exe` starts, shows its notes and hides at an edge; a second launch shows
  the running app's notes. `tools/startup_perf.py` stays near its last numbers.
- In the built app, a note shows a PNG, JPEG, GIF and WebP picture.
- After a Qt update, `licenses/Qt-third-party.txt` matches the `qt_attribution.json` files in that
  version's source.
- Explorer shows the exe's version and icon (Properties > Details).
- `desktopnote-cli.exe list` prints the notes as JSON, and `desktopnote-cli.exe add todo test`
  shows the item at once in the running app.
- After publishing: in the previous release, install the new one with About > Check for Updates
  and check that it restarts with the notes unchanged.

## Publish

1. On `dev`, set the version in `pyproject.toml` and `desktopnote/__init__.py`.
2. In `CHANGELOG.md`, rename `[Unreleased]` to the version with today's date, and update the links.
3. Commit, bring `main` up to `dev`, tag `vX.Y.Z` on it and push:

   ```powershell
   git switch main
   git merge --ff-only dev
   git tag -a vX.Y.Z -m "DesktopNote X.Y.Z"
   git push origin main dev vX.Y.Z
   git switch dev
   ```

The `Release` workflow then checks that the tag matches the version, runs the tests, builds the zip
with the pinned tools and publishes the GitHub Release with the changelog section as its notes.
Tags such as `v1.0.0rc1` are published as pre-releases.

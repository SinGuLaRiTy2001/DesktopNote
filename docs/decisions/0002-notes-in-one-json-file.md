# 0002. Notes and settings live in one JSON file

- Status: Accepted
- Date: 2026-12-13

## Context

A user has tens, perhaps hundreds, of short notes. Every keystroke is saved, a crash must never
lose or corrupt them, and users should be able to back them up and move them by hand.

## Decision

All notes and settings are one file, `%APPDATA%\DesktopNote\notes.json` (`storage.py`). Each
save writes a temporary file, keeps the previous file as `notes.json.bak` and the first file of
each day in `backups\`, then atomically replaces the original. A file that can't be read is set
aside, never overwritten. A lock file keeps the app and the command line from writing at once.

## Alternatives considered

- A database such as SQLite: more than the data needs, and harder to read, copy or restore by hand.
- One file per note: a change across notes, such as a restore, would no longer be one atomic step.

## Consequences

Every save rewrites the whole file, which stays small. The data model (`models.py`) must stay
serialisable to plain JSON, and unknown keys are kept so that older versions don't lose data.

# 0003. One instance per user, which also carries the command line

- Status: Accepted
- Date: 2026-12-13

## Context

The running app holds every note in memory and saves it as it changes. The command line
(`desktopnote-cli`) changes the same notes, for scripts and AI agents, and a change should show at
once in an open note.

## Decision

One DesktopNote runs per user and data folder (`instance.py`). It listens on a local server; a
second launch asks it to show its notes and then exits. The command line sends its commands to
that server while the app runs, and the app applies them to its open notes. When the app isn't
running, the command line takes the data file's lock and changes the file itself. Both paths run
the same operations (`commands.py`) on plain `Note` objects.

## Alternatives considered

- The command line always writes the file: the running app would not see the change, and its next
  save would overwrite it.
- Several instances, each with some notes: notes could be edited in two places at once.

## Consequences

`instance.py` imports only QtCore and QtNetwork, so a second launch hands over before loading the
app. Every command must work both inside the app and on the file alone.

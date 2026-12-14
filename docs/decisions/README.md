# Design decisions

One record per decision that is costly to reverse, spans several modules or adds a dependency.
An accepted record is not edited: a new record supersedes it.

Records 0001–0005 were written on 2026-12-13 for decisions made earlier; their alternatives are
reconstructed from the code and its documentation.

| Record | Decision |
| --- | --- |
| [0001](0001-system-acrylic-glass.md) | Notes use the system acrylic under a painted tint |
| [0002](0002-notes-in-one-json-file.md) | Notes and settings live in one JSON file |
| [0003](0003-single-instance-carries-the-cli.md) | One instance per user, which also carries the command line |
| [0004](0004-portable-app-with-journaled-updates.md) | A portable app, updated by a journaled script |
| [0005](0005-item-panels-share-the-item.md) | An item panel shows the note's own item (superseded by 0007) |
| [0006](0006-images-as-files-beside-the-notes.md) | Pictures are files beside the notes |
| [0007](0007-item-panels-act-as-notes.md) | An item panel shows the note's own item and acts as a note |

## Template

```markdown
# NNNN. Short title

- Status: Proposed | Accepted | Superseded by NNNN
- Date: YYYY-MM-DD

## Context

The problem, and the constraints that matter.

## Decision

What we chose.

## Alternatives considered

Each option, and why it was not chosen.

## Consequences

What gets easier, what gets harder, and follow-up work.
```

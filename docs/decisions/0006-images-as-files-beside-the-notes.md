# 0006. Pictures are files beside the notes

- Status: Accepted
- Date: 2026-12-14

## Context

Text items can show pictures, pasted from the clipboard, from a file or added with a button. All
notes are one JSON file that is saved and backed up after every edit (0002), and item text is
plain Markdown that search, undo and the command line work on.

## Decision

A picture is stored once in the data folder's `images` folder, named after a hash of its content
(`images.py`). The item refers to it with a Markdown line, `![](images/<name>.png)`, which the
editor hides while the item is not edited and draws the picture under. At start-up, before
anything can be edited, pictures that neither the notes nor any backup use are deleted.

## Alternatives considered

- Pictures inside `notes.json` as Base64: every save and every backup would grow by megabytes.
- Pictures as objects in the editor's document: the item text would no longer be plain Markdown,
  and search, undo and the command line would have to handle them.
- Deleting a picture as soon as its line is removed: undo, or restoring a backup, would bring
  back a line without its picture.

## Consequences

Copying the data folder copies the pictures; copying only `notes.json` does not. A picture taken
out of a note stays on disk until the next start, and as long as a daily backup uses it.

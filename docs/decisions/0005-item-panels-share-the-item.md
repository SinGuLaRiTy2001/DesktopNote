# 0005. An item panel shows the note's own item

- Status: Superseded by [0007](0007-item-panels-act-as-notes.md)
- Date: 2026-12-13

## Context

An item can be dragged out of its note into a panel of its own. The panel must look and work like
a note (glass, tint, scrolling, find, undo), and the item must stay part of its note: in the tray
menu, in search, in the command line and when merged back.

## Decision

`ItemPanel` is a `NoteWindow` showing a stand-in note that holds the very same `Item` object as
the owner note (`item_panel.py`). The panel's position and size are stored on the item
(`Item.panel`), so panels reopen after a restart. While the panel is open, the note shows a link
row in the item's place, and changes on either side are shown on the other.

## Alternatives considered

- Moving the item into a new note: it would leave its note's list, search and order, and merging
  back would have to restore them.
- A separate panel widget: it would repeat the note's glass, scrolling, find and undo.

## Consequences

`NoteWindow` has hooks that panels override (buttons, title, empty items, edge hiding). Code that
changes an item must refresh both the note and its panel.

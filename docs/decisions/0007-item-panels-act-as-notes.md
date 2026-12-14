# 0007. An item panel shows the note's own item and acts as a note

- Status: Accepted
- Date: 2026-12-14
- Supersedes: [0005](0005-item-panels-share-the-item.md)

## Context

An item can be dragged out of its note into a panel of its own. The panel must look and work like
a note (glass, tint, scrolling, find, undo, snapping, hiding at a screen edge), and the item must
stay part of its note: in the tray menu, in search, in the command line and when merged back.
0005 kept panels from hiding at screen edges; in use, a panel is placed and tucked away like a note.

## Decision

`ItemPanel` is a `NoteWindow` showing a stand-in note that holds the very same `Item` object as
the owner note (`item_panel.py`). The panel's position, size and the edge it hides at are stored
on the item (`Item.panel`, `Item.panel_dock`), so panels reopen as they were after a restart.
While the panel is open, the note shows a link row in the item's place, and changes on either side
are shown on the other.

## Alternatives considered

- Moving the item into a new note: it would leave its note's list, search and order, and merging
  back would have to restore them.
- A separate panel widget: it would repeat the note's glass, scrolling, find, undo and docking.
- Panels that never hide (0005): they stay in the way where notes beside them tuck away.

## Consequences

`NoteWindow` has hooks that panels override (buttons, title, empty items). Code that changes an
item must refresh both the note and its panel; code that reveals hidden notes reveals panels too.

# Changelog

All notable changes to DesktopNote. The format follows [Keep a Changelog](https://keepachangelog.com/),
and versions follow [Semantic Versioning](https://semver.org/).

## [Unreleased]

## [1.2.0] - 2026-12-21

### Added

- Copying and pasting between notes and apps such as Word, email and browsers keeps bold, italic,
  strikethrough, links, headings, lists, quotes and code. `Ctrl+Shift+V` pastes the text alone.
- Text copied while a note is not being edited is what you see, without Markdown marks.
- To-dos and reminders copied together with other items keep their state, as ☐ or ☑, or as `- [ ]`
  or `- [x]` while editing.

### Fixed

- Code on the same line as its ` ``` ` no longer disappears: it shows in the code block's box, and
  the text after the block stays outside it.
- A code block typed with `Shift+Enter` gets its box at once, not only after a restart.
- A note hidden at a screen edge shows what is behind it as it slides and while it is out, instead
  of a still picture that moved along with it.
- Notes that stay on top, or hide at an edge, go behind a full-screen or borderless game or video on
  their screen, and come back when you leave it.

## [1.1.0] - 2026-12-16

### Added

- Markdown in items, styled as you type; the marks ease in while the item is edited and out after.
  Text items also take headings, lists, quotes and code blocks, shaded and coloured by language.
  `Ctrl+B`, `Ctrl+I`, `Ctrl+Shift+X` and `Ctrl+K` format the selection.
- Item panels: drag an item out of its note to open it in a panel of its own, with buttons that
  format the text and add code blocks and pictures while editing. The note keeps a link to the
  panel, and panels reopen after a restart. Panels hide at a screen edge like notes.
- Pictures in text items: paste one, paste or drop a picture file, or add it from a panel. It
  fits the item's width; click it to see it larger, then drag, resize or scroll to zoom.
  Right-click it to copy, save or close it; it stays on top while its note does, snaps like a
  note and hides at a screen edge.
- A long item shows its first ten lines in a note; click it to unfold the rest in place.
- The tray menu shows how much of a note's to-dos and reminders is done, as a ring beside its
  name.

### Changed

- The scroll bar shortens against the edge while a list bounces at its top or end, and a note
  whose items all fit bounces too.
- The scroll bar sits closer to the note's edge, clear of the items.

### Fixed

- At 125 % or 150 % display scaling, the language and text-size controls in Settings could show
  an arrow instead of a hand when the pointer came from above.
- After you delete an item, "Deleted" is as heavy as "Undo" and "Done", so in Chinese it no
  longer looks smaller.
- At 125 % display scaling, some menu separators looked thicker than others and ran over the
  menu's border; they are now all alike, as in the tray menu.
- The calendar icon beside a reminder's date was cut off at the bottom at some text sizes, and
  could sit lower than the date.
- At 125 % display scaling, a thin gap showed between a menu separator and the highlight of the
  option below it.
- At 125 % or 150 % display scaling, the pencil in an empty note's hint looked distorted.
- An item's hover highlight keeps as far from the note's right edge as from its left.
- Dragging a note or panel onto a monitor with another display scale no longer makes it flicker
  between the two sizes.

## [1.0.0] - 2026-12-12

The first stable release. It holds everything in the release candidates below.

### Fixed

- A reminder whose due time was brought back with `Ctrl+Z` did not notify at that time.

## [1.0.0rc8] - 2026-12-12

### Added

- Keyboard shortcuts: `Ctrl+E` starts or finishes editing, `Tab` and `Shift+Tab` move
  between items (`Tab` on the last item adds one), and `Ctrl+Enter` adds an item below.
- A right-click on text opens a menu to cut, copy, paste and select all.
- Text can be selected across items, by dragging or with `Shift` and the arrow keys. Deleting it
  joins the first and last items, as in one text; `Ctrl+Z` brings it back.
- `Ctrl+Z` and `Ctrl+Y` undo and redo every change in a note, up to 200 steps: typing, the
  title, added, deleted and moved items, ticks and due times.
- `Ctrl+F` finds text in a note, or in all notes, with the matches grouped by note in an area that
  rises above the find bar.
- A long title wraps onto more lines, and the title area grows and shrinks smoothly with it.
  Items scrolled up show through it as frosted glass.
- A long note scrolls along while you type, keeping the caret in view, and bounces softly when
  scrolled past its top or end (unless Windows' animation effects are off).
- Ticking an item off animates: its icon gives way to a grey tick, and a line sweeps through the
  text; unticking plays it back.

### Changed

- An item is deleted by holding its **×** until a ring closes around it, instead of clicking
  **×** and then **Delete**. **Undo** in the bottom bar, or `Ctrl+Z`, brings it back.
- Selected text is highlighted in grey instead of blue, and a selection left in another item
  clears.
- A finished reminder is struck through, like a ticked to-do.
- An item's icon gets a round hover, evenly inset in the item. The overdue warning has a cut-out
  exclamation mark and darkens on hover instead.
- The find bar's arrows stay clickable with no text or no matches.

### Fixed

- An item could stay highlighted after scrolling, or after items were added or removed, while the
  cursor stood still.
- Items shook slightly while a list bounced, and their text shifted after the bounce.
- A held item's text shook as it rose, and its shadow was too dark.
- A reminder's date box touched the edge of the item's highlight.
- An item's **×** sat above or below its text at the smallest and largest text sizes.
- In the About window, the version and **Check for Updates** sat at slightly different heights.

## [1.0.0rc7] - 2026-11-05

### Changed

- The About window shows each step of an update in turn: downloading, verifying, preparing and
  installing.

### Fixed

- Closing the About window with its close button or Esc could bring another app's window in front
  of the notes.

## [1.0.0rc6] - 2026-11-05

### Added

- A note let go while snapped to a note tucked away at an edge tucks away at that edge too.

### Changed

- More space between a note's title and its items.
- Buttons in notes and in the date and colour pickers have the same corners when hovered and when
  pressed, and the date picker's month arrows show a press.
- The time in the date picker fades its highlight in and out, like the other buttons.
- Cancel and Delete in a note's delete confirmation are spaced alike; the narrowest a note can be
  is 12 px wider.

### Fixed

- A note being edited tucked away as soon as it was let go at an edge; it now stays out until
  editing ends.
- The date and colour pickers opened without fading in.
- New Note in a note's menu had the icon of Show All Notes.

## [1.0.0rc5] - 2026-11-04

### Changed

- A notes file that cannot be read is kept as `notes-unreadable-<time>.json` instead of being
  replaced, the notes come from the backup if possible, and the tray icon says so.
- One copy of the notes per day is kept for the last week, in the data folder's `backups`.
- The tray icon says so when the notes cannot be saved; saving is retried.
- If an updated version does not start, the installed version comes back.
- An update cut short, for example by a power cut, is undone at the next login or start of
  DesktopNote, or finished if the new version had already started. These safeguards apply to
  updates installed from this version on.
- On the first start, the language follows Windows.
- Notes tucked away at an edge use far less power while the cursor is elsewhere.

### Fixed

- Reminders whose text contains quotation marks such as ’ or ‘’ showed no notification.
- Text in a reminder could run as a command when its notification was shown.
- Memory use grew while hovering over notes and with each opening of a note's menu.
- A notes file with unexpected content could keep DesktopNote from starting, and values a newer
  version added were lost on saving.
- Command-line calls run at the same time could fail without a JSON answer.
- DesktopNote could read the notes while a command-line call was still changing them, if both
  started at the same moment. It now waits until the notes are free, and after 10 seconds asks
  whether to keep waiting.
- Checking for or downloading an update could hang without an end.
- An update could leave files half moved when one of them was in use.
- A note whose top bar was off every screen could not be moved; notes now also come back on
  screen after a change of resolution, scaling or taskbar, and when a monitor is plugged in.
- New notes made from a note at a screen edge opened partly off the screen.
- A note could change size when dragged to a monitor with a different scale.
- Deleting an item while another item was being dragged, or right after a drop, could leave the
  note's rows unable to move.

## [1.0.0rc4] - 2026-11-03

### Changed

- Notes stick to the edges of every monitor, so a note can sit flush against an edge. To tuck a
  note away, push it on into the edge until it turns see-through and let go. This works on an
  edge between two monitors too; push further there to move the note across.
- Switching an empty note to editing is one movement: the title opens while the hint glides
  down and fades into its editing text.
- A tucked-away note always stays above other windows and shows the pin mark; Keep on Top is
  unavailable for it.
- The bar at the top of a note is translucent and takes on the note's colour.

### Fixed

- Choosing Keep on Top or Don't Keep on Top no longer makes the note flash.

## [1.0.0rc3] - 2026-11-02

### Added

- Check for Updates in the About window; one click downloads and installs an update and restarts
  the app. Notes and settings are kept.

### Changed

- Reminder notifications show the note's title and the reminder under DesktopNote's name and icon.

## [1.0.0rc2] - 2026-11-02

### Added

- An About window in the tray menu, with the version and developer.
- Items can be reordered: click and hold one until it lifts, then drag it.
- A command line for scripts and AI agents, `desktopnote-cli`: look at notes, make notes, and add,
  change, tick or delete items. Changes show at once in the running app.

### Changed

- Deleting an item takes two clicks: the **×** stretches into **Delete**, which removes the item,
  so a stray click cannot. A deleted item fades while the items below move up over it.
- Switching between viewing and editing is animated: the pencil's button stretches into **Done**
  and back, and the add buttons rise into place one after another.
- Scrolling a note glides smoothly: the wheel, a click on the scroll track and a new row coming into view.
- A note made from another note's menu starts fresh, with the default size and no colour tag;
  it still opens next to that note.

## [1.0.0rc1] - 2026-10-31

### Added

- Windows release: a portable folder app (`DesktopNote.exe`) in a zip, with a SHA-256 checksum.
- Warnings and errors are logged to `desktopnote.log` in the data folder.

### Changed

- A second launch hands over to the running app about a quarter faster.
- Switching between light and dark mode is about a third faster.
- Start at login follows the app when its folder is moved.

### Fixed

- Starting the app several times at once no longer opens more than one copy.

## [0.3.0] - 2026-10-31

### Added

- Dock to edge: drag a note against the left, right or top edge of the screen to tuck it away; it
  slides out when the cursor comes to it and is remembered across restarts.

### Fixed

- The delete confirmation is no longer cut off in narrow notes.
- To-do and reminder icons line up with text items and with their own text.

## [0.2.0] - 2026-10-30

### Added

- Snap to align: a note dragged close to another snaps next to it, edges aligned.

## [0.1.0] - 2026-10-30

### Added

- Frosted-glass notes with text, to-do and reminder items, titles and colour tags.
- Reminder notifications, keep-on-top, and a tray menu listing every note.
- Settings for theme, language (English and Simplified Chinese), text size and start at login.

[Unreleased]: https://github.com/SinGuLaRiTy2001/DesktopNote/compare/v1.2.0...HEAD
[1.2.0]: https://github.com/SinGuLaRiTy2001/DesktopNote/compare/v1.1.0...v1.2.0
[1.1.0]: https://github.com/SinGuLaRiTy2001/DesktopNote/compare/v1.0.0...v1.1.0
[1.0.0]: https://github.com/SinGuLaRiTy2001/DesktopNote/compare/v1.0.0rc8...v1.0.0
[1.0.0rc8]: https://github.com/SinGuLaRiTy2001/DesktopNote/compare/v1.0.0rc7...v1.0.0rc8
[1.0.0rc7]: https://github.com/SinGuLaRiTy2001/DesktopNote/compare/v1.0.0rc6...v1.0.0rc7
[1.0.0rc6]: https://github.com/SinGuLaRiTy2001/DesktopNote/compare/v1.0.0rc5...v1.0.0rc6
[1.0.0rc5]: https://github.com/SinGuLaRiTy2001/DesktopNote/compare/v1.0.0rc4...v1.0.0rc5
[1.0.0rc4]: https://github.com/SinGuLaRiTy2001/DesktopNote/compare/v1.0.0rc3...v1.0.0rc4
[1.0.0rc3]: https://github.com/SinGuLaRiTy2001/DesktopNote/compare/v1.0.0rc2...v1.0.0rc3
[1.0.0rc2]: https://github.com/SinGuLaRiTy2001/DesktopNote/compare/v1.0.0rc1...v1.0.0rc2
[1.0.0rc1]: https://github.com/SinGuLaRiTy2001/DesktopNote/compare/v0.3.0...v1.0.0rc1
[0.3.0]: https://github.com/SinGuLaRiTy2001/DesktopNote/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/SinGuLaRiTy2001/DesktopNote/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/SinGuLaRiTy2001/DesktopNote/releases/tag/v0.1.0

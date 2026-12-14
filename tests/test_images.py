"""Image tests: storing pictures, image lines in text items, pasting, clicking and cleaning up.

Each test runs against a temporary data folder (DESKTOPNOTE_HOME), never the user's notes.
"""
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import shiboken6  # noqa: E402
from PySide6.QtCore import QMimeData, QPoint, QPointF, QRectF, Qt, QUrl  # noqa: E402
from PySide6.QtGui import QColor, QContextMenuEvent, QImage, QWheelEvent  # noqa: E402
from PySide6.QtTest import QSignalSpy, QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from desktopnote import (  # noqa: E402
    image_view,
    images,
    markdown,
    md_edit,
    motion,
    note_window,
)
from desktopnote.i18n import tr  # noqa: E402
from desktopnote.items import CODE_GAP, DOC_MARGIN  # noqa: E402
from desktopnote.models import Item, Note  # noqa: E402
from desktopnote.note_window import NoteWindow  # noqa: E402
from desktopnote.theme import LIGHT  # noqa: E402

app = QApplication.instance() or QApplication([])


def picture(width=200, height=100, color="#7aa6d8") -> QImage:
    """Returns a plain picture of the given size."""
    image = QImage(width, height, QImage.Format_RGB32)
    image.fill(QColor(color))
    return image


class StoreTest(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp(prefix="desktopnote-images-test-"))
        self.env = mock.patch.dict(os.environ, {"DESKTOPNOTE_HOME": str(self.home)})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        shutil.rmtree(self.home, ignore_errors=True)

    def test_a_picture_is_stored_once_under_its_hash(self):
        first = images.store_image(picture())
        self.assertRegex(first, r"^images/[0-9a-f]{16}\.png$")
        self.assertEqual(images.store_image(picture()), first, "the same picture keeps one file")
        self.assertNotEqual(images.store_image(picture(color="#f2b8a0")), first)
        self.assertEqual(len(list((self.home / "images").iterdir())), 2)

    def test_files_keep_their_format_and_others_are_refused(self):
        photo = self.home / "Photo.JPEG"
        picture().save(str(photo), "JPG")
        self.assertRegex(images.store_file(photo), r"^images/[0-9a-f]{16}\.jpg$")
        text = self.home / "notes.txt"
        text.write_text("not a picture", encoding="utf-8")
        self.assertIsNone(images.store_file(text))
        fake = self.home / "fake.png"
        fake.write_text("not a picture either", encoding="utf-8")
        self.assertIsNone(images.store_file(fake))

    def test_clean_keeps_what_the_notes_or_a_backup_use(self):
        in_note, in_backup, unused = (images.store_image(picture(color=c)) for c in ("#111111", "#222222", "#333333"))
        (self.home / "notes.json").write_text(f'{{"text": "![]({in_note})"}}', encoding="utf-8")
        (self.home / "backups").mkdir()
        (self.home / "backups" / "notes-2026-12-01.json").write_text(f'"![]({in_backup})"', encoding="utf-8")
        removed = images.clean(self.home)
        self.assertEqual([path.name for path in removed], [Path(unused).name])
        self.assertTrue(images.resolve(in_note).exists() and images.resolve(in_backup).exists())


class MarkdownTest(unittest.TestCase):
    def test_an_image_stands_alone_on_its_line(self):
        self.assertEqual(markdown.image_source("![](images/a.png)"), "images/a.png")
        self.assertEqual(markdown.image_source("  ![A cat](C:/pics/cat.jpg) "), "C:/pics/cat.jpg")
        self.assertIsNone(markdown.image_source("See ![](images/a.png)"))
        self.assertEqual(markdown.line_spans("![](images/a.png)")[0], [markdown.Span(0, 17, "mark")])
        self.assertEqual(markdown.plain("Hi\n![](images/a.png)"), "Hi\n")
        self.assertIsNone(markdown.link_at("![](https://example.com/a.png)", 5), "the picture is no link")


class EditorTest(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp(prefix="desktopnote-images-test-"))
        self.env = mock.patch.dict(os.environ, {"DESKTOPNOTE_HOME": str(self.home)})
        self.env.start()
        self.source = images.store_image(picture(400, 200))
        self.note = Note(w=300, h=600, items=[Item(type="text", text=f"Above\n![]({self.source})\nBelow"),
                                              Item(type="todo", text="Task")])
        self.win = NoteWindow(self.note, LIGHT, 60, 1.0)
        self.win.show()
        QTest.qWait(50)

    def tearDown(self):
        self.win.close()
        self.win.deleteLater()
        QTest.qWait(10)
        self.env.stop()
        shutil.rmtree(self.home, ignore_errors=True)

    def test_the_picture_is_as_wide_as_a_code_box_with_room_around_it(self):
        row = self.win.rows[0]
        editor = row.editor
        ((source, box),) = editor.image_boxes()
        self.assertEqual(source, self.source)
        left = editor.x() + DOC_MARGIN
        self.assertEqual((box.left() + editor.x(), box.width()), (left, row.width() - 2 * left))
        self.assertAlmostEqual(box.height(), box.width() / 2, places=3, msg="it keeps its proportions")
        layout = editor.document().documentLayout()
        block = editor.document().findBlockByNumber
        self.assertEqual(box.top() - layout.blockBoundingRect(block(0)).bottom(), CODE_GAP)
        self.assertAlmostEqual(layout.blockBoundingRect(block(2)).top() - box.bottom(), CODE_GAP, places=3)

    def test_a_right_click_on_the_picture_asks_for_its_menu(self):
        editor = self.win.rows[0].editor
        asked, text_asked = [], []
        editor.imageMenuRequested.connect(lambda source, _pos: asked.append(source))
        editor.menuRequested.connect(lambda *_: text_asked.append(True))
        box = editor.image_boxes()[0][1]
        for at in (box.center().toPoint(), QPoint(round(box.center().x()), 4)):
            QApplication.sendEvent(editor.viewport(), QContextMenuEvent(QContextMenuEvent.Mouse, at, editor.viewport()
                                                             .mapToGlobal(at)))
        self.assertEqual(asked, [self.source])
        self.assertEqual(len(text_asked), 1, "elsewhere the text's menu opens")

    def test_the_menu_copies_and_saves_the_picture(self):
        def labels(menu):
            return [a.text() for a in menu.actions() if not a.isSeparator()]
        menu = image_view.image_menu(LIGHT, self.source, self.win)
        self.assertEqual(labels(menu), [tr("image.copy"), tr("image.save")], "no Close beside a note")
        in_view = image_view.image_menu(LIGHT, self.source, self.win, on_close=lambda: None)
        self.assertIn(tr("image.close"), labels(in_view))
        menu.actions()[0].trigger()
        self.assertEqual(QApplication.clipboard().image().size(), picture(400, 200).size())
        same, other = self.home / "out.png", self.home / "out.jpg"
        for target in (same, other):
            with mock.patch.object(image_view.QFileDialog, "getSaveFileName", return_value=(str(target), "")):
                image_view.save_image(self.source, self.win)
        self.assertEqual(same.read_bytes(), images.resolve(self.source).read_bytes(), "its own type is copied")
        self.assertFalse(QImage(str(other)).isNull(), "another type is converted")

    def test_the_picture_follows_the_width(self):
        editor = self.win.rows[0].editor
        before = editor.image_boxes()[0][1].width()
        self.win.resize(self.win.width() + 60, self.win.height())
        QTest.qWait(50)
        self.assertEqual(editor.image_boxes()[0][1].width(), before + 60)

    def test_a_tall_picture_folds_like_text(self):
        self.win.rows[0].editor.setPlainText("Above\n" + f"![]({images.store_image(picture(100, 1000))})")
        QTest.qWait(50)
        self.assertTrue(self.win.rows[0].editor.clamped)

    def test_a_click_on_the_picture_asks_to_enlarge_it(self):
        editor = self.win.rows[0].editor
        spy = QSignalSpy(editor.imageClicked)
        with mock.patch("desktopnote.items.ImageView") as view:
            QTest.mouseClick(editor.viewport(), Qt.LeftButton, pos=editor.image_boxes()[0][1].center().toPoint())
        self.assertEqual(spy.count(), 1)
        self.assertEqual(spy.at(0), [self.source])
        view.assert_called_once()
        view.return_value.show_on.assert_called_once()

    def test_pasted_pictures_and_files_become_images_on_their_own_lines(self):
        self.win.set_editing(True)
        row = self.win.rows[0]
        row.editor.setPlainText("ab")
        row.focus_editor()
        cursor = row.editor.textCursor()
        cursor.setPosition(1)
        row.editor.setTextCursor(cursor)
        clip = QMimeData()
        clip.setImageData(picture(color="#abcdef"))
        row.editor.insertFromMimeData(clip)
        stored = images.store_image(picture(color="#abcdef"))
        self.assertEqual(row.item.text, f"a\n![]({stored})\nb")
        photo = self.home / "photo.png"
        picture(color="#fedcba").save(str(photo))
        files = QMimeData()
        files.setUrls([QUrl.fromLocalFile(str(photo))])
        row.editor.insertFromMimeData(files)
        self.assertIn(f"![]({images.store_image(picture(color='#fedcba'))})", row.item.text)

    def test_text_with_a_picture_of_it_pastes_as_text(self):
        self.win.set_editing(True)
        row = self.win.rows[0]
        row.editor.setPlainText("")
        row.focus_editor()
        clip = QMimeData()
        clip.setText("Copied from Word")
        clip.setImageData(picture())
        row.editor.insertFromMimeData(clip)
        self.assertEqual(row.item.text, "Copied from Word")

    def test_a_to_do_takes_no_pictures(self):
        clip = QMimeData()
        clip.setImageData(picture())
        self.assertFalse(self.win.rows[1].editor.canInsertFromMimeData(clip))

    def test_insert_images_keeps_the_text_around_on_its_lines(self):
        self.win.set_editing(True)
        editor = self.win.rows[0].editor
        editor.setPlainText("one two")
        cursor = editor.textCursor()
        cursor.setPosition(3)
        cursor.setPosition(4, cursor.MoveMode.KeepAnchor)
        editor.setTextCursor(cursor)
        md_edit.insert_images(editor, ["images/a.png", "images/b.png"])
        self.assertEqual(editor.toPlainText(), "one\n![](images/a.png)\n![](images/b.png)\ntwo")
        self.assertEqual(editor.textCursor().block().text(), "![](images/b.png)")

    def test_enter_after_a_picture_starts_one_new_line(self):
        self.win.set_editing(True)
        row = self.win.rows[0]
        row.editor.setPlainText(f"![]({self.source})")
        row.focus_editor()
        cursor = row.editor.textCursor()
        cursor.movePosition(cursor.MoveOperation.End)
        row.editor.setTextCursor(cursor)
        QTest.keyClick(row.editor, Qt.Key_Return)
        QTest.keyClick(row.editor, Qt.Key_Return)
        self.assertEqual(row.item.text, f"![]({self.source})\n\n")


class ViewTest(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp(prefix="desktopnote-images-test-"))
        self.env = mock.patch.dict(os.environ, {"DESKTOPNOTE_HOME": str(self.home)})
        self.env.start()
        self.anchor = NoteWindow(Note(), LIGHT, 60, 1.0)
        self.view = image_view.ImageView(LIGHT, images.store_image(picture(400, 200)), self.anchor)
        self.view.show_on(self.anchor)
        QTest.qWait(motion.POP_IN_MS + 50)  # Until it has glided into place.

    def tearDown(self):
        for window in (self.view, self.anchor):
            if shiboken6.isValid(window):  # A test may have closed it for good.
                window.close()
        QTest.qWait(10)
        self.env.stop()
        shutil.rmtree(self.home, ignore_errors=True)

    def wheel(self, notches: float, at: QPoint) -> None:
        """Turns the wheel by notches over a point of the view."""
        local = QPointF(at)
        event = QWheelEvent(local, QPointF(self.view.mapToGlobal(at)), QPoint(), QPoint(0, round(120 * notches)),
                            Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False)
        QApplication.sendEvent(self.view, event)

    def test_it_opens_at_the_pictures_own_size(self):
        dpr = self.view.screen().devicePixelRatio()
        self.assertAlmostEqual(self.view.picture_rect().width(), 400 / dpr, delta=1)

    def test_the_wheel_resizes_it_around_the_pointer(self):
        before = self.view.picture_rect()
        at = (before.topLeft() + QPointF(before.width() / 4, before.height() / 4)).toPoint()
        fixed = self.view.mapToGlobal(at)
        self.wheel(1, at)
        QTest.qWait(image_view.ZOOM_MS + 100)  # It glides to the new size.
        after = self.view.picture_rect()
        self.assertAlmostEqual(after.width() / before.width(), image_view.ZOOM_STEP, places=2)
        self.assertAlmostEqual(after.width() / after.height(), 2.0, places=1)
        moved = self.view.mapToGlobal((after.topLeft() + QPointF(after.width() / 4, after.height() / 4)).toPoint()) \
            - fixed
        self.assertLessEqual(moved.manhattanLength(), 2, "the point under the pointer stays")
        self.wheel(-100, self.view.picture_rect().center().toPoint())
        QTest.qWait(image_view.ZOOM_MS + 100)
        self.assertAlmostEqual(self.view.picture_rect().height(), image_view.MIN_SIDE, delta=1,
                               msg="no smaller than the minimum")

    def test_a_dragged_picture_comes_back_where_it_was_let_go(self):
        carried = self.view.picture_rect().translated(30, 20)
        self.view._carry(carried)
        carrier = self.view._carrier
        self.assertTrue(self.view._carried, "the carrier shows it, not the view")
        self.assertEqual(carrier.picture.translated(QPointF(carrier.pos())),
                         carried.translated(QPointF(self.view.pos())))
        self.view._drop()
        self.assertFalse(self.view._carried)
        after = self.view.picture_rect()
        self.assertLessEqual(abs(after.x() - carried.x()) + abs(after.y() - carried.y()), 1)
        self.assertTrue(carrier.picture.isEmpty(), "the carrier is empty again")

    def test_it_stays_on_top_while_its_note_does_and_closes_with_it(self):
        with mock.patch.object(image_view.win_effects, "set_topmost") as topmost:
            self.anchor.set_pinned(True)
            self.anchor.set_pinned(False)
        own = [call.args[1] for call in topmost.call_args_list if call.args[0] == int(self.view.winId())]
        self.assertEqual(own, [True, False])
        self.assertIsNone(self.view.parentWidget(), "not owned, so it stacks freely among windows")
        self.anchor.deleteLater()
        QTest.qWait(50)
        self.assertNotIn(self.view, image_view.ImageView._open)

    def test_let_go_in_a_screen_edge_it_hides_there(self):
        view = self.view
        view._carry(view.picture_rect())
        view._drop("right")
        QTest.qWait(image_view.docking.SLIDE_IN_MS + 100)
        picture = view.picture_rect()
        self.assertEqual(view.dock_edge, "right")
        self.assertAlmostEqual(picture.left(), view.width() - image_view.docking.PEEK, delta=1, msg="PEEK px show")
        self.assertAlmostEqual(view._opacity(), image_view.docking.HIDDEN_OPACITY, places=2)
        view._carry(picture)  # Dragged out again.
        self.assertEqual(view.dock_edge, "")

    def test_a_click_on_a_shown_picture_leaves_its_note_behind(self):
        note = NoteWindow(Note(items=[Item(text=f"![]({self.view.source})")]), LIGHT, 60, 1.0)
        note.show()
        QTest.qWait(50)
        editor = note.rows[0].editor
        on_picture = editor.viewport().mapToGlobal(editor.image_boxes()[0][1].center().toPoint())
        with mock.patch.object(note_window.QCursor, "pos", return_value=on_picture):
            self.assertFalse(note._click_shows_other_window(), "no view of it yet: the note comes forward")
            view = image_view.ImageView(LIGHT, self.view.source, note)
            view.show_on(note)
            self.assertTrue(note._click_shows_other_window(), "its view is shown: the note stays behind")
        view.close()
        note.close()

    def test_resizing_keeps_the_proportions(self):
        def sized(edges, dx, dy):
            rect = image_view._resized(QRectF(0, 0, 300, 150), edges, QPointF(dx, dy), 2.0, 100, 1000)
            return rect.left(), rect.top(), rect.right(), rect.bottom()
        self.assertEqual(sized(Qt.RightEdge, 100, 0), (0, 0, 400, 200), "the width leads, the bottom follows")
        self.assertEqual(sized(Qt.BottomEdge, 0, 50), (0, 0, 400, 200), "the height leads, the right follows")
        self.assertEqual(sized(Qt.TopEdge | Qt.LeftEdge, 100, 0), (100, 50, 300, 150), "the far corner stays")
        self.assertEqual(sized(Qt.RightEdge, -500, 0), (0, 0, 100, 50), "no smaller than the minimum")

if __name__ == "__main__":
    unittest.main()

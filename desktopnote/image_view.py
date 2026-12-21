"""The enlarged view of a picture in an item: the picture over the desktop, with a small shadow."""
from __future__ import annotations

import logging
import math
from ctypes import wintypes
from pathlib import Path

from PySide6.QtCore import QElapsedTimer, QPointF, QRect, QRectF, QSize, QSizeF, QStandardPaths, Qt, QTimer
from PySide6.QtGui import QColor, QCursor, QGuiApplication, QImage, QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import QApplication, QFileDialog, QMenu, QWidget

from . import docking, fullscreen, icons, images, motion, snapping, win_effects
from .compat import override
from .i18n import tr
from .menus import glass_menu
from .theme import WINDOW_RADIUS, Theme

SCREEN_SHARE = 0.5  # The largest share of the screen's free area the view opens at.
EDGE = 7  # Px of the resize border inside the picture, as wide as a note's.
MIN_SIDE = 80  # Px; the picture's shorter side never gets smaller than this.
ZOOM_STEP = 1.15  # How much one wheel notch enlarges or shrinks the view.
ZOOM_MS = 220  # How long the view glides to the size the wheel asked for: as long as a note's scrolling.
_GLIDE_UNIT = 64  # The zoom glides in whole steps of this fraction of a px, so the picture's edges move smoothly.
SHADOW = 8  # Px of soft shadow around the picture.
SHADOW_DY = 1  # Px the shadow sits lower, so it is a little deeper below.
SHADOW_ALPHA = 0.22  # The shadow's strength right at the picture's edge.

log = logging.getLogger(__name__)

_CURSORS = {
    Qt.LeftEdge: Qt.SizeHorCursor,
    Qt.RightEdge: Qt.SizeHorCursor,
    Qt.TopEdge: Qt.SizeVerCursor,
    Qt.BottomEdge: Qt.SizeVerCursor,
    Qt.LeftEdge | Qt.TopEdge: Qt.SizeFDiagCursor,
    Qt.RightEdge | Qt.BottomEdge: Qt.SizeFDiagCursor,
    Qt.RightEdge | Qt.TopEdge: Qt.SizeBDiagCursor,
    Qt.LeftEdge | Qt.BottomEdge: Qt.SizeBDiagCursor,
}


class ImageView(QWidget):
    """A picture at its own size, or at most SCREEN_SHARE of the screen, centred on it.

    Dragging it moves it; its edges and corners, and the wheel, resize it, keeping the picture's
    proportions. It stays open until Close in its menu.

    The window covers the screen's free area and stays still while the picture in it changes
    size: moving and resizing a per-pixel transparent window at once can show a frame of its old
    content at its new place, which flashes. Its transparent part lets clicks through. A dragged
    picture travels in a window of its own size, which Windows moves to any screen.

    It stays on top of other windows while the note or panel it was opened from does, yet
    stacks freely among windows: an owned window would always sit just above its owner. Like a
    note, it hides in a screen edge it is pushed into (see docking), sliding out at the cursor.

    Attributes:
        note: The note or panel window it was opened from.
        theme: The theme it was opened in.
        source: The image's path, as written in the item's Markdown.
        dock_edge: The screen edge the picture is hidden at, or "".
    """

    _open: set[ImageView] = set()  # Shown views: a window without a parent needs a reference.

    def __init__(self, theme: Theme, source: str, note: QWidget):
        """Builds the view of a picture, not shown yet.

        Args:
            theme: The theme the app is drawn in; the note's, once it has one.
            source: The image's path, as written in the item's Markdown.
            note: The note or panel window it was opened from; it closes with it.
        """
        # A tool window, not a popup: a popup holds the mouse, so clicks outside could not pass.
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint)
        self.note = note
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.theme = theme
        self.source = source
        self._picture = QRectF()  # Where the picture is in the window; fractions of a px while it changes.
        self._aspect = 1.0  # The picture's width over its height.
        self._smallest = 0.0  # The narrowest the picture gets, in px.
        self._press: QPointF | None = None  # Where a left press on the picture landed, globally.
        self._press_rect = QRectF()  # The picture when it was pressed.
        self._edges = Qt.Edge(0)  # The edges the press resizes; none to move the picture.
        self._dragged = False  # Whether the press has moved far enough to drag.
        self._carrier: _Carrier | None = None
        self._carried = False  # Whether the picture is being dragged in its carrier, not shown here.
        self.dock_edge = ""
        self._revealed = QRectF()  # Where a hidden picture shows when slid out.
        self._slid_out = False  # Whether a hidden picture is slid out.
        self._slide: motion.Tween | None = None
        self._away = QElapsedTimer()  # Runs while the cursor is off a slid-out picture.
        self._poll = QTimer(self, interval=docking.POLL_MS)  # Cursor checks while hidden.
        self._poll.timeout.connect(self._follow_cursor)
        self._quick = False  # While the size changes every frame: drawn from one copy, scaled on the fly.
        self._zoom = motion.WindowGlide(self, ZOOM_MS, self._zoom_step, motion.EASE_OUT)  # Eased like scrolling.
        self._zoom_anchor = (QPointF(), 0.0, 0.0)  # The pointer, and where it is across and down the picture.
        self._zoom_width = 0.0  # The picture width the wheel last asked for.
        self.setMouseTracking(True)

    # --- Geometry ------------------------------------------------------------
    def picture_rect(self) -> QRectF:
        """Returns where the picture is in the window."""
        return QRectF(self._picture)

    def _set_picture(self, rect: QRectF) -> None:
        """Moves the picture to a rectangle in the window and draws it there at once."""
        dirty = (self._picture | rect).adjusted(-SHADOW - 2, -SHADOW - 2, SHADOW + 2, SHADOW + 2)
        self._picture = QRectF(rect)
        self.repaint(dirty.toAlignedRect())

    def _snapped(self, rect: QRectF) -> QRectF:
        """Returns a rectangle with its corners on the nearest device pixels, so the picture is sharp."""
        dpr = self.devicePixelRatioF()
        return QRectF(QPointF(round(rect.left() * dpr), round(rect.top() * dpr)) / dpr,
                      QPointF(round(rect.right() * dpr), round(rect.bottom() * dpr)) / dpr)

    def show_on(self, anchor: QWidget) -> None:
        """Shows the view centred on the screen the anchor is on.

        If its owner already shows this picture, that view comes to the front instead.

        Args:
            anchor: The widget the picture was clicked in.
        """
        shown = shown_view(self.note, self.source)
        if shown is not None:
            shown.raise_()
            shown.activateWindow()
            self.deleteLater()
            return
        screen = anchor.screen() or QGuiApplication.primaryScreen()
        area = screen.availableGeometry()
        image = images.load(self.source)
        if image is None:
            return
        self._aspect = image.width() / image.height()
        # The picture's pixels map to the screen's, so a screenshot shows at the size it was taken.
        size = QSize(math.ceil(image.width() / screen.devicePixelRatio()),
                     math.ceil(image.height() / screen.devicePixelRatio()))
        size = size.boundedTo(QSize(int(area.width() * SCREEN_SHARE), int(area.height() * SCREEN_SHARE)))
        size = image.size().scaled(size, Qt.KeepAspectRatio)
        self._smallest = image.size().scaled(QSize(MIN_SIDE, MIN_SIDE), Qt.KeepAspectRatioByExpanding) \
            .boundedTo(size).width()
        self.setGeometry(area)
        picture = QRectF(QPointF(), size)
        picture.moveCenter(QRectF(self.rect()).center())
        self._picture = self._snapped(picture)
        ImageView._open.add(self)
        self.destroyed.connect(lambda: ImageView._open.discard(self))
        self.note.destroyed.connect(self.close)
        pinned = getattr(self.note, "pinnedChanged", None)
        if pinned is not None:
            pinned.connect(self._keep_on_top)
        self.show()
        self._keep_on_top(self._note_pinned())
        self.activateWindow()

    def _keep_on_top(self, on: bool) -> None:
        """Keeps the view on top of other windows, or not, as its note does; always while hidden."""
        win_effects.set_topmost(int(self.winId()), on or bool(self.dock_edge))

    def _note_pinned(self) -> bool:
        """Returns whether the note or panel the picture was opened from stays on top."""
        return getattr(getattr(self.note, "note", None), "pinned", False)

    def _edges_at(self, pos: QPointF) -> Qt.Edge:
        """Returns the edges a press at pos would resize."""
        picture = self._picture
        edges = Qt.Edge(0)
        if pos.x() < picture.left() + EDGE:
            edges |= Qt.LeftEdge
        elif pos.x() > picture.right() - EDGE:
            edges |= Qt.RightEdge
        if pos.y() < picture.top() + EDGE:
            edges |= Qt.TopEdge
        elif pos.y() > picture.bottom() - EDGE:
            edges |= Qt.BottomEdge
        return edges

    # --- Painting ------------------------------------------------------------
    @override
    def showEvent(self, e):
        super().showEvent(e)
        motion.pop_in(self, duration=motion.NOTE_IN_MS)  # It opens and closes like a panel.
        if self._carrier is None:
            self._carrier = _Carrier(self)

    @override
    def paintEvent(self, _):
        if not self._carried:
            p = QPainter(self)
            p.setOpacity(self._opacity())
            _paint_picture(p, self._picture, self._pixmap())

    def _opacity(self) -> float:
        """Returns the picture's opacity: a note's HIDDEN_OPACITY once slid into its edge."""
        if not self.dock_edge or self._revealed.isEmpty():
            return 1.0
        depth = (self._revealed.height() if self.dock_edge == "top" else self._revealed.width()) - docking.PEEK
        moved = abs(self._picture.left() - self._revealed.left()) + abs(self._picture.top() - self._revealed.top())
        return 1.0 - (1.0 - docking.HIDDEN_OPACITY) * min(1.0, moved / depth) if depth > 0 else 1.0

    def _pixmap(self) -> QPixmap | None:
        """Returns the picture scaled for drawing.

        At rest it is scaled exactly to its size. While the size changes every frame, it is
        scaled once to the screen's size and drawn scaled from that.
        """
        dpr = self.devicePixelRatioF()
        if not self._quick:
            return images.pixmap(self.source, round(self._picture.width() * dpr), round(self._picture.height() * dpr))
        image = images.load(self.source)
        if image is None:
            return None
        size = image.size().scaled(image.size().boundedTo(self.size() * dpr), Qt.KeepAspectRatio)
        return images.pixmap(self.source, size.width(), size.height())

    # --- Events --------------------------------------------------------------
    @override
    def closeEvent(self, e):
        motion.stop(self)
        box = self._picture.adjusted(-SHADOW, -SHADOW, SHADOW, SHADOW).toAlignedRect() & self.rect()
        motion.Ghost.play(self.grab(box), box.translated(self.pos()), WINDOW_RADIUS + SHADOW, motion.NOTE_OUT_MS,
                          under=True)  # Its menu, if it was closed from there, fades over it.
        super().closeEvent(e)

    @override
    def contextMenuEvent(self, e):
        if self._picture.contains(QPointF(e.pos())) and self._press is None:
            theme = getattr(self.note, "theme", self.theme)
            image_menu(theme, self.source, self, on_close=self.close).popup(e.globalPos())

    @override
    def mousePressEvent(self, e):
        if e.button() != Qt.LeftButton or not self._picture.contains(e.position()):
            return
        self.raise_()
        self._zoom.stop()
        self._zoom_done()
        self._press = e.globalPosition()
        self._press_rect = QRectF(self._picture)
        self._edges = Qt.Edge(0) if self.dock_edge else self._edges_at(e.position())  # Hidden: moved only.
        self._dragged = False
        if not self._edges:
            self.setCursor(Qt.ClosedHandCursor)

    @override
    def mouseMoveEvent(self, e):
        if self._press is None:
            inside = self._picture.contains(e.position())
            edges = Qt.Edge(0) if self.dock_edge else self._edges_at(e.position())
            self.setCursor(_CURSORS.get(edges, Qt.OpenHandCursor) if inside else Qt.ArrowCursor)
            return
        delta = e.globalPosition() - self._press
        if not self._dragged and delta.manhattanLength() <= QApplication.startDragDistance():
            return
        self._dragged = True
        if self._edges:
            largest = min(self.width(), self.height() * self._aspect)
            self._set_picture(_resized(self._press_rect, self._edges, delta, self._aspect, self._smallest, largest))
        else:
            self._carry(self._press_rect.translated(delta))

    def _carry(self, picture: QRectF) -> None:
        """Hands the picture to its carrier, which Windows then drags, to any screen."""
        self._press = None
        self._undock()
        carrier = self._carrier
        if carrier is None or carrier.windowHandle() is None:
            return
        box = picture.adjusted(-SHADOW, -SHADOW, SHADOW, SHADOW).translated(QPointF(self.pos()))
        frame = box.toAlignedRect()
        carrier.carry(picture.translated(QPointF(self.pos()) - QPointF(frame.topLeft())), frame)
        self._carried = True  # Only once the carrier shows it, so no frame lacks the picture.
        self.repaint()
        carrier.windowHandle().startSystemMove()

    def _drop(self, edge: str = "") -> None:
        """Takes the picture back from its carrier, on the screen it was dragged to.

        Args:
            edge: The screen edge it was pushed into when let go, where it hides, or "".
        """
        carrier = self._carrier
        picture = carrier.picture.translated(QPointF(carrier.pos()))
        screen = carrier.screen() or QGuiApplication.primaryScreen()
        area = screen.availableGeometry()
        if self.geometry() != area:
            self.setGeometry(area)  # Shows nothing while carried, so the move cannot flash.
        picture.translate(-QPointF(area.topLeft()))
        if picture.width() > area.width() or picture.height() > area.height():  # On a smaller screen.
            fit = QRectF(QPointF(), picture.size().scaled(QSizeF(area.size()), Qt.KeepAspectRatio))
            fit.moveCenter(picture.center())
            picture = fit
        # Its middle stays on the screen, so it can always be picked up again.
        centre = picture.center()
        centre.setX(min(max(centre.x(), 0.0), self.width()))
        centre.setY(min(max(centre.y(), 0.0), self.height()))
        picture.moveCenter(centre)
        self._carried = False
        self._set_picture(self._snapped(picture))  # Under the carrier, before it lets go.
        carrier.drop()
        if edge:
            self._dock(edge)

    # --- Hiding at a screen edge --------------------------------------------
    def _dock(self, edge: str) -> None:
        """Hides the picture in a screen edge, leaving PEEK px, and slides it in at once."""
        self.dock_edge, self._revealed = edge, QRectF(self._picture)
        self._keep_on_top(True)
        self._slid_out = True
        self._slide_to(False)
        self._poll.start()

    def _undock(self) -> None:
        """Shows a hidden picture where it was revealed and stops hiding it."""
        if not self.dock_edge:
            return
        self._poll.stop()
        if self._slide is not None:
            self._slide.stop()
        self.dock_edge = ""
        self._set_picture(self._revealed)
        self._keep_on_top(self._note_pinned())

    def _hidden(self) -> QRectF:
        """Returns where the picture is while slid into its edge."""
        out, depth = QRectF(self._revealed), docking.PEEK
        if self.dock_edge == "left":
            out.moveRight(depth)
        elif self.dock_edge == "right":
            out.moveLeft(self.width() - depth)
        else:
            out.moveBottom(depth)
        return out

    def _slide_to(self, out: bool) -> None:
        """Slides the picture out of its edge or back in, eased like a note."""
        if out == self._slid_out and self._slide is not None and self._slide.is_running():
            return
        self._slid_out = out
        if self._slide is not None:
            self._slide.stop()
        start, end = QRectF(self._picture), self._revealed if out else self._hidden()

        def step(v: float) -> None:
            self._set_picture(QRectF(start.topLeft() + (end.topLeft() - start.topLeft()) * v, start.size()))

        self._slide = motion.Tween(self, docking.SLIDE_MS if out else docking.SLIDE_IN_MS, step,
                                   lambda: self._set_picture(self._snapped(end)), easing=docking.SLIDE_EASING)
        self._slide.start()

    def _follow_cursor(self) -> None:
        """Slides a hidden picture out when the cursor reaches it, and back once it has left."""
        if fullscreen.is_behind(int(self.winId())):
            return
        at = QPointF(self.mapFromGlobal(QCursor.pos()))
        if not self._slid_out:
            if (self._picture & QRectF(self.rect())).contains(at):
                self._slide_to(True)
            return
        margin = docking.KEEP_MARGIN
        keep = (self._revealed.adjusted(-margin, -margin, margin, margin).contains(at)
                or QApplication.activePopupWidget() is not None or self._press is not None)
        if keep:
            self._away.invalidate()
        elif not self._away.isValid():
            self._away.start()
        elif self._away.elapsed() >= docking.HIDE_DELAY_MS:
            self._away.invalidate()
            self._slide_to(False)

    @override
    def mouseReleaseEvent(self, e):
        if e.button() != Qt.LeftButton or self._press is None:
            return
        self._press = None
        if not self._edges:
            self.setCursor(Qt.OpenHandCursor)
        if self._dragged:
            self._set_picture(self._snapped(self._picture))

    @override
    def wheelEvent(self, e):
        notches = e.angleDelta().y() / 120  # Touchpads send fractions of a notch.
        if not notches or self._press is not None or self.dock_edge:  # A hidden picture keeps its size.
            return
        picture = self._picture
        start = self._zoom_width or picture.width()  # Notches in a row add up.
        width = start * ZOOM_STEP ** notches
        width = max(self._smallest, min(width, self.width(), self.height() * self._aspect))
        at = e.position()  # The point under the pointer stays under it.
        across, down = (at.x() - picture.x()) / picture.width(), (at.y() - picture.y()) / picture.height()
        self._zoom_anchor = (at, across, down)
        self._zoom_width = width
        self._quick = True
        self._zoom.start((round(picture.width() * _GLIDE_UNIT), 0), (round(width * _GLIDE_UNIT), 0),
                         on_done=self._zoom_done)

    def _zoomed(self, width: float) -> QRectF:
        """Returns where the picture is at a width, the point under the pointer kept in place."""
        at, across, down = self._zoom_anchor
        height = width / self._aspect
        return QRectF(at.x() - across * width, at.y() - down * height, width, height)

    def _zoom_step(self, width: int, _y: int) -> None:
        """Sizes the picture to a width, in _GLIDE_UNIT parts of a px, on its way to the one asked for."""
        self._set_picture(self._zoomed(width / _GLIDE_UNIT))

    def _zoom_done(self) -> None:
        """Puts the picture on whole device pixels, drawn sharp."""
        if not self._quick:
            return
        end = self._zoomed(self._zoom_width) if self._zoom_width else self._picture
        self._zoom_width = 0.0
        self._quick = False
        self._set_picture(self._snapped(end))


def _paint_picture(p: QPainter, picture: QRectF, pixmap: QPixmap | None) -> None:
    """Paints a picture with rounded corners and a small soft shadow around it."""
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(Qt.NoPen)
    # Rings of shadow, each a little fainter, add up to a soft edge that fades out.
    p.setBrush(QColor(0, 0, 0, max(1, round(255 * SHADOW_ALPHA / SHADOW))))
    for grow in range(SHADOW, 0, -1):
        ring = picture.adjusted(-grow, -grow + SHADOW_DY, grow, grow + SHADOW_DY)
        p.drawRoundedRect(ring, WINDOW_RADIUS + grow, WINDOW_RADIUS + grow)
    if pixmap is None:
        return
    path = QPainterPath()
    path.addRoundedRect(picture, WINDOW_RADIUS, WINDOW_RADIUS)
    p.setCompositionMode(QPainter.CompositionMode_Source)  # A transparent picture shows no shadow.
    p.fillPath(path, Qt.transparent)
    p.setCompositionMode(QPainter.CompositionMode_SourceOver)
    p.setClipPath(path)
    p.setRenderHint(QPainter.SmoothPixmapTransform)
    p.drawPixmap(picture, pixmap, QRectF(pixmap.rect()))


class _Carrier(QWidget):
    """A window just the picture's size that Windows drags, to any screen, at that screen's scale.

    It stays shown, empty and click-through, between drags: a new window only paints after its
    first expose, which would leave a frame without the picture when a drag starts.

    Attributes:
        picture: Where the picture is in the window while carried; empty otherwise.
    """

    def __init__(self, view: ImageView):
        """Builds the carrier of a view, above it.

        Args:
            view: The view whose picture it carries.
        """
        super().__init__(view, Qt.Tool | Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self._view = view
        self._snap_move = snapping.SnapMove(self, inset=SHADOW)  # The picture snaps, not its shadow.
        self._pushed = ""  # The edge letting go would hide the picture in, or "".
        self._fade: motion.Tween | None = None
        self.picture = QRectF()
        self.setCursor(Qt.ClosedHandCursor)  # It is only ever under the cursor while dragged.
        self.setGeometry(QRect(view.pos(), QSize(1, 1)))
        self.show()

    def carry(self, picture: QRectF, frame: QRect) -> None:
        """Shows the picture at a place in a window frame, in global coordinates, at once."""
        self.picture = picture
        self.setGeometry(frame)
        self.raise_()
        self.repaint()

    def drop(self) -> None:
        """Empties the window again."""
        self.picture = QRectF()
        self._pushed = ""
        if self._fade is not None:
            self._fade.stop()
        self.repaint()
        self.setWindowOpacity(1.0)
        self.resize(1, 1)

    def _show_pushed(self, edge: str) -> None:
        """Eases to a note's HIDDEN_OPACITY while letting go would hide the picture, and back."""
        if edge == self._pushed:
            return
        self._pushed = edge
        if self._fade is not None:
            self._fade.stop()
        start, end = self.windowOpacity(), docking.HIDDEN_OPACITY if edge else 1.0
        self._fade = motion.Tween(self, docking.FADE_MS, lambda v: self.setWindowOpacity(start + (end - start) * v))
        self._fade.start()

    @override
    def paintEvent(self, _):
        if self.picture.isEmpty():
            return
        dpr = self.devicePixelRatioF()
        pixmap = images.pixmap(self._view.source, round(self.picture.width() * dpr),
                               round(self.picture.height() * dpr))
        _paint_picture(QPainter(self), self.picture, pixmap)

    @override
    def nativeEvent(self, event_type, message):
        if event_type in (b"windows_generic_MSG", "windows_generic_MSG"):
            msg = wintypes.MSG.from_address(int(message))
            if msg.message == win_effects.WM_ENTERSIZEMOVE:
                self._snap_move.begin()
            elif msg.message == win_effects.WM_MOVING:
                # Like a note: it snaps to notes, panels and other pictures, and to screen edges.
                others = _snap_targets(self._view)
                self._snap_move.place(wintypes.RECT.from_address(msg.lParam), [rect for rect, _ in others],
                                      [aligned for _, aligned in others])
                pushed = self._snap_move.pushed()
                self._show_pushed(pushed.edge if pushed is not None else "")
                return True, 1
            elif msg.message == win_effects.WM_EXITSIZEMOVE:
                self._snap_move.stop()
                edge = "" if self._snap_move.cancelled else self._pushed
                QTimer.singleShot(0, lambda: self._view._drop(edge))  # Once Windows has placed it.
        return super().nativeEvent(event_type, message)


def shown_view(note: QWidget, source: str) -> ImageView | None:
    """Returns the shown view of a picture opened from a note or panel, or None."""
    return next((view for view in ImageView._open if view.note is note and view.source == source
                 and view.isVisible()), None)


def snap_rects(but: ImageView | None = None) -> list[tuple[int, int, int, int]]:
    """Returns where the shown pictures are, in physical pixels, for windows to snap to.

    Args:
        but: A view to leave out.
    """
    rects = []
    for view in ImageView._open:
        if view is but or not view.isVisible() or view._carried:
            continue
        screen = view.screen()
        if screen is None:
            continue
        origin, dpr = screen.geometry().topLeft(), screen.devicePixelRatio()
        picture = view.picture_rect().translated(QPointF(view.pos()))
        left = origin.x() + (picture.left() - origin.x()) * dpr
        top = origin.y() + (picture.top() - origin.y()) * dpr
        rects.append((round(left), round(top), round(left + picture.width() * dpr),
                      round(top + picture.height() * dpr)))
    return rects


def _snap_targets(view: ImageView) -> list[tuple[tuple[int, int, int, int], str | None]]:
    """Returns what a dragged picture snaps to, in physical pixels, each with the edge it may align.

    Those are the notes, the panels and the other pictures.
    """
    from .note_window import NoteWindow  # At call time: note_window imports this module.

    targets = [(win.dock.snap_rect(), win.dock.snap_alignment()) for win in QApplication.topLevelWidgets()
               if isinstance(win, NoteWindow) and win.isVisible()]
    targets = [(rect, aligned) for rect, aligned in targets if rect is not None]
    return targets + [(rect, None) for rect in snap_rects(but=view)]


def image_menu(theme: Theme, source: str, parent: QWidget, on_close=None) -> QMenu:
    """Returns the menu of a picture: copy and save it, and close the view if there is one.

    Args:
        theme: The theme the menu is drawn in.
        source: The image's path, as written in the item's Markdown.
        parent: The window the menu and the save dialog belong to.
        on_close: What closing does; without it the menu has no Close.
    """
    menu = glass_menu(theme, parent)
    menu.aboutToHide.connect(menu.deleteLater)
    menu.addAction(icons.menu_icon("copy", theme.text), tr("image.copy"), lambda: copy_image(source))
    menu.addAction(icons.menu_icon("save", theme.text), tr("image.save"), lambda: save_image(source, parent))
    if on_close is not None:
        menu.addSeparator()
        menu.addAction(icons.menu_icon("xmark", theme.text), tr("image.close"), on_close)
    return menu


def copy_image(source: str) -> None:
    """Puts the picture on the clipboard at its full size."""
    image = QImage(str(images.resolve(source)))
    if not image.isNull():
        QApplication.clipboard().setImage(image)


def save_image(source: str, parent: QWidget) -> None:
    """Asks where to save a copy of the picture and saves it there.

    Its own file type is copied unchanged; another type the name asks for is converted.
    """
    path = images.resolve(source)
    folder = Path(QStandardPaths.writableLocation(QStandardPaths.PicturesLocation))
    target, _ = QFileDialog.getSaveFileName(parent, tr("image.save"), str(folder / path.name),
                                            f"{tr('image.files')} (*{path.suffix})")
    if not target:
        return
    try:
        if Path(target).suffix.lower() == path.suffix.lower():
            Path(target).write_bytes(path.read_bytes())
        elif not QImage(str(path)).save(target):
            log.warning("Could not save %s as %s", path, target)
    except OSError:
        log.warning("Could not save %s as %s", path, target, exc_info=True)


def _resized(rect: QRectF, edges: Qt.Edge, delta: QPointF, aspect: float, smallest: float,
             largest: float) -> QRectF:
    """Returns a rectangle resized by dragging edges, keeping a width-to-height ratio.

    A side edge or a corner leads with the width, the top or bottom edge with the height. The
    sides opposite the dragged ones stay; a side edge keeps the top, the top or bottom the left.

    Args:
        rect: The rectangle before the drag.
        edges: The edges being dragged.
        delta: How far the pointer has moved since the press.
        aspect: The ratio to keep.
        smallest: The narrowest it gets.
        largest: The widest it gets.
    """
    if edges & (Qt.LeftEdge | Qt.RightEdge):
        width = rect.width() + (-delta.x() if edges & Qt.LeftEdge else delta.x())
    else:
        width = (rect.height() + (-delta.y() if edges & Qt.TopEdge else delta.y())) * aspect
    width = max(smallest, min(width, largest))
    height = width / aspect
    left = rect.right() - width if edges & Qt.LeftEdge else rect.left()
    top = rect.bottom() - height if edges & Qt.TopEdge else rect.top()
    return QRectF(left, top, width, height)

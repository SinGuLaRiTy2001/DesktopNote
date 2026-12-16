"""The app's glass menu, used for the tray menu and a note's menus."""
from __future__ import annotations

import math

from PySide6.QtCore import QCoreApplication, QEvent, QPoint, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QCursor, QMouseEvent, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QApplication, QMenu, QWidget, QWidgetAction

from . import motion
from .compat import override
from .icons import MENU_ICON, MENU_ICON_DY
from .theme import MENU_RADIUS, WINDOW_BORDER, Theme, css_color, menu_qss


class GlassMenu(QMenu):
    """The app's menu: a rounded panel whose current row highlights edge to edge in soft grey.

    There is one current row and the highlight moves with it at once, without
    fading, so it never trails the cursor. Actions with the property keepOpen=True run without
    closing the menu (settings toggles). Actions made switches with set_switch() get a
    switch at the right edge whose knob is eased, and set_progress() puts a progress ring there.
    Widget rows (tag dots, sliders) bring their own hover.

    Attributes:
        theme: The theme the menu paints with; set by glass_menu() and on theme changes.
        RADIUS: Corner radius of the panel.
        SWITCH_W: Switch width; with SWITCH_H, the switch's proportions at menu scale.
        SWITCH_H: Switch height.
        SWITCH_INSET: Distance of the switch from the panel's right edge, like the other controls.
        SWITCH_MS: Duration of the knob animation.
        RING: Outer diameter of a progress ring.
        RING_LINE: Line width of a progress ring.
        ICON_LEFT: Distance of the icons' box from the panel's left edge, as menu_qss() places it.
    """

    RADIUS = MENU_RADIUS
    SWITCH_W, SWITCH_H = 32, 20
    SWITCH_INSET = 14
    SWITCH_MS = 200
    RING, RING_LINE = 12, 2.5
    ICON_LEFT = 11

    def __init__(self, parent=None):
        """Builds an empty menu.

        Args:
            parent: The widget that owns the menu.
        """
        super().__init__(parent)
        self.theme: Theme | None = None
        self._lit = None  # The highlighted (current) row.
        self._switch_level: dict[int, float] = {}
        self._switch_tween: dict[int, motion.Tween] = {}
        self._over_widget = False  # Pointer on a widget row: such rows get the events, not the menu.
        self.hovered.connect(lambda _action: self._sync_hover())

    def actionEvent(self, e):
        """Watches widget rows for Enter/Leave so the row highlight can step aside for them."""
        super().actionEvent(e)
        if e.type() == QEvent.ActionAdded and isinstance(e.action(), QWidgetAction):
            w = e.action().defaultWidget()
            if w is not None:
                w.installEventFilter(self)

    @override
    def eventFilter(self, obj, ev):
        if obj is self.windowHandle():  # The menu's own window: entering it is not entering a widget row.
            return ev.type() == QEvent.MouseMove and self._move_exactly(ev)
        if ev.type() in (QEvent.Enter, QEvent.Leave):
            self._over_widget = ev.type() == QEvent.Enter
            self._sync_hover()
        return False

    def _move_exactly(self, ev: QMouseEvent) -> bool:
        """Sends a mouse move on to the menu's window at its exact position, if it was rounded.

        Args:
            ev: The move as the window received it.

        Returns:
            Whether the move was sent on, in place of ev.
        """
        # Workaround for Qt 6.12 on Windows (#7, QWidgetWindow::handleMouseEvent): a submenu gets
        # moves at whole logical pixels, picks the row under that position, then places the move
        # in the row exactly. At 125 % or 150 % a move just above a widget row reaches it without
        # an Enter, so the row's hand cursor never shows. Remove once Qt maps both alike.
        exact = self.mapFromGlobal(ev.globalPosition())
        if exact == ev.position():
            return False
        move = QMouseEvent(ev.type(), exact, exact, ev.globalPosition(), ev.button(), ev.buttons(),
                           ev.modifiers(), ev.pointingDevice())
        move.setTimestamp(ev.timestamp())
        QCoreApplication.sendEvent(self.windowHandle(), move)
        return True

    # --- Hover ---------------------------------------------------------------
    def _sync_hover(self) -> None:
        """Highlights the current row, or none while the pointer is on a widget row."""
        active = None if self._over_widget else self.activeAction()
        if active is not None and (isinstance(active, QWidgetAction) or active.isSeparator() or not active.isEnabled()):
            active = None
        if active is not self._lit:
            self._lit = active
            self.update()

    def _ease(self, levels, tweens, action, target: float, duration: int) -> None:
        """Eases levels[id(action)] to target, keeping its running tween in tweens."""
        key = id(action)
        start = levels.get(key, 0.0)
        if start == target and key not in tweens:
            return
        if key in tweens:
            tweens.pop(key).stop()
        if not self.isVisible():
            levels[key] = target
            return

        def step(v: float) -> None:
            levels[key] = start + (target - start) * v
            self.update()

        def done() -> None:
            tweens.pop(key, None)

        tweens[key] = motion.Tween(self, duration, step, done)
        tweens[key].start()

    @override
    def leaveEvent(self, e):
        super().leaveEvent(e)
        QTimer.singleShot(0, self._sync_hover)  # Qt drops the active row unless a submenu is open.

    def set_switch(self, action, on: bool) -> None:
        """Makes action a switch row, or moves its knob (eased) to the new state."""
        action.setProperty("switch", True)
        if id(action) not in self._switch_level:
            self._switch_level[id(action)] = 1.0 if on else 0.0
            self.update()
            return
        self._ease(self._switch_level, self._switch_tween, action, 1.0 if on else 0.0, self.SWITCH_MS)

    def set_progress(self, action, share: float | None) -> None:
        """Shows how much of what a row stands for is done, as a ring at its right edge.

        Args:
            action: The row.
            share: The share done, 0.0 to 1.0, or None for no ring.
        """
        action.setProperty("progress", share)
        self.update()

    # --- Painting ------------------------------------------------------------
    def _panel(self) -> QPainterPath:
        """Returns the rounded outline of the panel, inset half a pixel for a crisp border."""
        path = QPainterPath()
        path.addRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), self.RADIUS, self.RADIUS)
        return path

    def _separator_line(self, action) -> tuple[float, float]:
        """Returns the top and bottom of a separator's line, on whole device pixels."""
        # At 125 % a 1 px line lands on one or two device rows depending on its position, so
        # separators in one menu could differ in thickness. Snapped, they all look the same.
        dpr = self.devicePixelRatioF()
        top = round(self.actionGeometry(action).top() * dpr)
        return top / dpr, (top + max(1, round(dpr))) / dpr

    def _highlight_rect(self, action) -> QRectF:
        """Returns the highlight of a row, from edge to edge and right up to the separators beside it."""
        dpr = self.devicePixelRatioF()
        row = self.actionGeometry(action)
        top, bottom = round(row.top() * dpr) / dpr, round((row.top() + row.height()) * dpr) / dpr
        shown = [a for a in self.actions() if a.isVisible()]
        at = shown.index(action) if action in shown else -1
        if at > 0 and shown[at - 1].isSeparator():
            top = self._separator_line(shown[at - 1])[1]
        if 0 <= at < len(shown) - 1 and shown[at + 1].isSeparator():
            bottom = self._separator_line(shown[at + 1])[0]
        return QRectF(0, top, self.width(), bottom - top)

    def _paint_separators(self, p: QPainter) -> None:
        """Paints the separators from border to border."""
        color = css_color(self.theme.separator)
        p.save()
        p.setRenderHint(QPainter.Antialiasing, False)
        for action in self.actions():
            if action.isSeparator() and action.isVisible():
                top, bottom = self._separator_line(action)
                p.fillRect(QRectF(WINDOW_BORDER, top, self.width() - 2 * WINDOW_BORDER, bottom - top), color)
        p.restore()

    def _paint_rings(self, p: QPainter) -> None:
        """Paints the progress rings: the part done in dark grey on a lighter grey ring.

        A ring is centred on the row's tag dot and as far from the right edge as the dot from the left.
        """
        # Qt puts an icon on whole device pixels, which shifts the dot by up to half a pixel at
        # 125 % and 150 %; the ring takes the same steps to stay level with it.
        dpr = self.devicePixelRatioF()
        edge = math.floor(self.ICON_LEFT * dpr + 0.5) / dpr + MENU_ICON / 4  # The dot is half its icon.
        track = QColor(self.theme.tertiary)
        track.setAlphaF(0.5)
        inset = self.RING_LINE / 2
        for action in self.actions():
            share = action.property("progress")
            if share is None:
                continue
            row = self.actionGeometry(action)
            icon_top = math.floor((row.top() + (row.height() - MENU_ICON) // 2) * dpr + 0.5) / dpr
            middle = icon_top + MENU_ICON / 2 + MENU_ICON_DY
            ring = QRectF(self.width() - edge - self.RING, middle - self.RING / 2, self.RING, self.RING)
            ring.adjust(inset, inset, -inset, -inset)
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(track, self.RING_LINE))
            p.drawEllipse(ring)
            if 0.0 < share < 1.0:  # The first item done shows, and a ring only closes once all are.
                share = max(0.06, min(share, 0.94))
            p.setPen(QPen(QColor(self.theme.secondary), self.RING_LINE, Qt.SolidLine, Qt.FlatCap))
            p.drawArc(ring, 90 * 16, -round(share * 360 * 16))  # Clockwise from the top, in 1/16 degrees.

    def paintEvent(self, e):
        """Paints the panel, row highlight and separators under Qt's rows, then switches and rings over them."""
        theme = self.theme
        if theme is not None:  # Panel and row highlight first; Qt then draws icons and text on top.
            p = QPainter(self)
            p.setRenderHint(QPainter.Antialiasing)
            panel = self._panel()
            p.fillPath(panel, css_color(theme.menu_bg))
            p.setClipPath(panel)
            if self._lit is not None and self._lit in self.actions():
                p.fillRect(self._highlight_rect(self._lit), css_color(theme.menu_hover))
            p.setClipping(False)
            p.setPen(QPen(css_color(theme.separator), 1))
            p.drawPath(panel)
            self._paint_separators(p)
            p.end()
        super().paintEvent(e)
        if theme is None:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        self._paint_rings(p)
        for action in self.actions():
            if not action.property("switch") or id(action) not in self._switch_level:
                continue
            level = self._switch_level[id(action)]
            row_rect = self.actionGeometry(action)
            box = QRectF(self.width() - self.SWITCH_INSET - self.SWITCH_W,
                         row_rect.center().y() - self.SWITCH_H / 2 + 1, self.SWITCH_W, self.SWITCH_H)
            off, on = css_color(theme.seg_track), QColor(theme.switch_on)
            track = QColor(*(round(x + (y - x) * level) for x, y in zip(off.getRgb(), on.getRgb())))
            p.setPen(Qt.NoPen)
            p.setBrush(track)
            p.drawRoundedRect(box, self.SWITCH_H / 2, self.SWITCH_H / 2)
            knob_d = self.SWITCH_H - 4
            knob = QRectF(box.left() + 2 + level * (self.SWITCH_W - 4 - knob_d), box.top() + 2, knob_d, knob_d)
            p.setBrush(QColor(0, 0, 0, 30))
            p.drawEllipse(knob.adjusted(-0.5, 0, 0.5, 1))
            p.setBrush(QColor(255, 255, 255))
            p.drawEllipse(knob)

    def _keep_open(self, action) -> bool:
        """Triggers a keepOpen action without closing the menu; returns whether it did."""
        if action is None or not action.isEnabled() or action.menu() is not None or not action.property("keepOpen"):
            return False
        action.trigger()
        return True

    @override
    def mouseReleaseEvent(self, e):
        if e.button() == Qt.LeftButton and self._keep_open(self.actionAt(e.position().toPoint())):
            e.accept()
            return
        super().mouseReleaseEvent(e)

    @override
    def keyPressEvent(self, e):
        if e.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space) and self._keep_open(self.activeAction()):
            e.accept()
            return
        super().keyPressEvent(e)

    def showEvent(self, e):
        """Resets the highlight and pops the menu in, gliding towards the cursor's side."""
        super().showEvent(e)
        self._lit = None  # A fresh highlight for each opening.
        if self.windowHandle() is not None:
            self.windowHandle().installEventFilter(self)  # Installing again keeps a single filter.
        above = self.y() < QCursor.pos().y()  # Popped up above the cursor: rises into place.
        motion.pop_in(self, dy=6 if above else -6)

    def hideEvent(self, e):
        """Leaves a fading ghost behind and refreshes the parent menu's highlight."""
        motion.Ghost.from_render(self, self.RADIUS)
        motion.stop(self)
        super().hideEvent(e)
        parent = self.parentWidget()
        if isinstance(parent, GlassMenu):  # A submenu closed, so its row may no longer be active.
            QTimer.singleShot(0, parent._sync_hover)

    def mousePressEvent(self, e):
        """Passes a press outside every open menu on to the note under it."""
        # Such a press closes the menus and is used up by doing so.
        if not any(m.isVisible() and m.geometry().contains(e.globalPosition().toPoint())
                   for m in QApplication.topLevelWidgets() if isinstance(m, QMenu)):
            self._hand_click_to_note(e.globalPosition().toPoint())
        super().mousePressEvent(e)

    @staticmethod
    def _hand_click_to_note(pos: QPoint) -> None:
        """Activates the note at pos before the menu hides.

        A click on a note that closes the menu is used up by the menu, and once the menu hides
        Windows gives focus back to the app that was active before, which then comes to the front
        over the note (and flashes, even if the note is raised again right after). Activating the
        note now lets focus pass straight from the menu to the note.
        """
        target = QApplication.widgetAt(pos)  # Can be None while a popup grabs the mouse.
        from .note_window import NoteWindow  # At call time: note_window imports this module.

        note = target.window() if target is not None else None
        if not isinstance(note, NoteWindow):
            under = [w for w in QApplication.topLevelWidgets()
                     if isinstance(w, NoteWindow) and w.isVisible() and w.frameGeometry().contains(pos)]
            note = under[-1] if under else None
        if note is not None:
            note.raise_()
            note.activateWindow()


def glass_menu(theme: Theme, parent: QWidget) -> QMenu:
    """Returns a new frameless, translucent GlassMenu styled with theme."""
    menu = GlassMenu(parent)
    menu.setWindowFlags(menu.windowFlags() | Qt.FramelessWindowHint | Qt.NoDropShadowWindowHint)
    menu.setAttribute(Qt.WA_TranslucentBackground)
    menu.setStyleSheet(menu_qss(theme))
    menu.theme = theme
    return menu

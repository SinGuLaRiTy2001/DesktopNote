"""Small controls: scroll indicator, segmented control, text-size slider, tag picker, grabber."""
from __future__ import annotations

import math

from PySide6.QtCore import (
    QElapsedTimer,
    QEvent,
    QPoint,
    QPointF,
    QRectF,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QConicalGradient,
    QFont,
    QPainter,
    QPen,
    QRegion,
)
from PySide6.QtWidgets import (
    QApplication,
    QScrollArea,
    QToolButton,
    QWidget,
)

from . import icons, motion, win_effects
from .compat import override
from .i18n import tr
from .theme import BAR_CONTROL, BAR_RADIUS, TAGS, TEXT_SCALES, Theme, css_color, is_hex


def bar_button(button: QToolButton, slot) -> QToolButton:
    """Makes button an icon button of a note's bottom bar that calls slot when clicked."""
    button.setIconSize(icons.ICON_SIZE)
    button.setFixedSize(BAR_CONTROL, BAR_CONTROL)
    button.setProperty("hoverRadius", BAR_RADIUS)
    button.setCursor(Qt.PointingHandCursor)
    button.clicked.connect(slot)
    return button


# --- Scroll indicator --------------------------------------------------------
class _BounceView(QWidget):
    """Draws a scroll area's content at fractional offsets while the content bounces.

    Widgets only move by whole logical pixels, which at fractional display scaling are not whole
    device pixels: text and icons then round differently and drift against each other. The
    content is drawn here as a whole, at offsets of whole device pixels, onto the same surface
    as usual, so at rest it matches the live content pixel for pixel.

    Attributes:
        y: Where the content's top is drawn, in px from the viewport's top.
    """

    def __init__(self, viewport: QWidget, content: QWidget, top: float):
        super().__init__(viewport)
        self._content = content
        self.y = top
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setGeometry(viewport.rect())
        self.show()

    def paintEvent(self, _):
        p = QPainter(self)
        p.translate(QPointF(self._content.x(), self.y))
        self._content.render(p, QPoint(), QRegion(), QWidget.DrawChildren)


class OverlayScrollBar(QWidget):
    """Overlay scroll indicator for a QScrollArea whose own scroll bar is turned off.

    A thin rounded handle floats over the content, so it never takes width (no re-wrap when it
    appears) and never shows up just because the note was resized. It fades in while scrolling,
    widens under the pointer, can be dragged, and fades out shortly after scrolling stops.

    It also scrolls the area smoothly: the wheel, a click on the track and ensure_visible() glide
    the content and the handle to their new position; dragging the handle follows the pointer.
    Scrolling on past the top or the end bounces the content, unless Windows' animation effects
    are off. Content that fits bounces too. While the content is pulled out, the handle shortens
    against that edge.

    The scroll position only takes values that are whole device pixels (multiples of 4 px at
    125 % scaling), and the content is made just tall enough for its end to be one, so the rows
    keep their pixels against each other while they scroll (see snap_step()).

    Attributes:
        area: The scroll area this indicator belongs to.
        theme: The theme used for drawing.
        bar: The area's (hidden) vertical scroll bar, which holds the scroll state.

    Signals:
        settled: Emitted when a bounce has settled back.
    """

    settled = Signal()

    W = 10  # Hit width; the handle is drawn thinner, against the right edge.
    THIN, THICK = 4.0, 6.0
    MARGIN = 2
    REACH = 2  # Px the indicator sits right of the area, nearer the window's edge.
    MIN_HANDLE = 28
    HOLD_MS, FADE_IN_MS, FADE_OUT_MS = 900, 120, 260
    SCROLL_MS = 220
    LINE_PX = 20  # One wheel line; a notch scrolls QApplication.wheelScrollLines() lines.
    VISIBLE_MARGIN = 12  # Room kept around a row that ensure_visible() brings into view.
    BOUNCE_PX = 32  # How far the content bounces at most; one notch takes it about 22 px.
    BOUNCE_MS = 500  # How long one notch's bounce takes to settle.
    BOUNCE_NOTCH_PX = 28.0  # How far one notch pulls the spring.
    BOUNCE_PULL_PX = 48.0  # How far scrolling on pulls the spring at most.
    BOUNCE_HOLD_MS = 120  # The spring lets go once the wheel has rested this long.
    BOUNCE_OUT_RATE = 40.0  # The spring's rate per second while pulled out.
    BOUNCE_BACK_RATE = 24.0  # The spring's rate per second on its way back.
    PARKED_Y = -100_000  # Where the live content waits, out of view, while it is drawn bouncing.

    def __init__(self, area: QScrollArea, theme: Theme):
        """Attaches the indicator to ``area``, whose own vertical scroll bar should be off."""
        # On the area's parent, so it can reach past the area's edge; it goes with the area.
        super().__init__(area.parentWidget() or area)
        self.area, self.theme = area, theme
        area.destroyed.connect(self.deleteLater)
        self.bar = area.verticalScrollBar()
        self._level = 0.0  # Visibility.
        self._hot = 0.0  # Pointer over it or dragging: wider and darker.
        self._fx: dict[str, motion.Tween] = {}
        self._drag: float | None = None  # Pointer offset inside the handle.
        self._glide = motion.WindowGlide(self, self.SCROLL_MS, self._glide_step, motion.EASE_OUT)
        self._gliding_value = False  # True while the glide itself sets the bar's value.
        self._bounce = 0.0  # The content's shift from its place while it bounces, in px.
        self._stretch = 0.0  # The spring's stretch, in px; the shift eases towards BOUNCE_PX.
        self._stretch_speed = 0.0  # In px/s.
        self._pull = 0.0  # Where the wheel holds the spring, in px; 0 once it lets go.
        self._release = QTimer(self, singleShot=True, interval=self.BOUNCE_HOLD_MS)
        self._release.timeout.connect(self._let_go)
        self._bounce_clock = QElapsedTimer()
        self._bounce_timer = QTimer(self, interval=motion.display_frame_ms())
        self._bounce_timer.setTimerType(Qt.PreciseTimer)
        self._bounce_timer.timeout.connect(self._bounce_step)
        self._view: _BounceView | None = None
        self._resized = QElapsedTimer()
        self._resized.start()
        self._hold = QTimer(self, singleShot=True, interval=self.HOLD_MS)
        self._hold.timeout.connect(self._fade_out)
        self.setCursor(Qt.ArrowCursor)
        # Until it is shown: then it may cover part of the window's resize border, to its edge.
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self._last_value = self.bar.value()
        self._end_margin: int | None = None  # The content layout's own bottom margin.
        self.bar.valueChanged.connect(self._scrolled)
        self.bar.rangeChanged.connect(lambda *_: self._place())
        area.installEventFilter(self)
        area.viewport().installEventFilter(self)
        if area.widget() is not None:
            # Its layout changing sets the aligned height; while it bounces, it is kept out of view.
            area.widget().installEventFilter(self)
        self._place()

    # --- Whole device pixels -------------------------------------------------
    def snap_step(self) -> int:
        """Returns the smallest scroll step, in px, that is a whole number of device pixels.

        Rows lie at whole logical pixels; scrolled by a fraction of a device pixel, each one
        rounds to the screen's pixels on its own and the lines drift against each other.
        """
        dpr = self.area.devicePixelRatioF()
        return next((n for n in range(1, 9) if abs(n * dpr - round(n * dpr)) < 1e-3), 1)

    def _align_end(self) -> None:
        """Makes the content's height leave a scroll range that ends on a whole device pixel.

        The content's layout gets up to snap_step() - 1 px more bottom margin. A margin, unlike a
        minimum height, can never leave the content shorter than its rows.
        """
        content = self.area.widget()
        lay = content.layout() if content is not None else None
        if lay is None:
            return
        margins = lay.contentsMargins()
        if self._end_margin is None:
            self._end_margin = margins.bottom()
        natural = lay.sizeHint().height() - (margins.bottom() - self._end_margin)
        overflow = natural - self.area.viewport().height()
        extra = -overflow % self.snap_step() if overflow > 0 else 0
        if margins.bottom() != self._end_margin + extra:
            lay.setContentsMargins(margins.left(), margins.top(), margins.right(), self._end_margin + extra)

    # --- Visibility ----------------------------------------------------------
    def _to(self, name: str, target: float, duration: int) -> None:
        """Eases the level attribute ``_<name>`` ("level" or "hot") to ``target``.

        The indicator only takes mouse input while it is at least half visible and can scroll.
        """
        if name in self._fx:
            self._fx.pop(name).stop()
        attr = "_" + name
        if getattr(self, attr) == target:
            return

        def changed() -> None:
            self.setAttribute(Qt.WA_TransparentForMouseEvents, self._level < 0.5 or self.bar.maximum() <= 0)
            self.update()

        self._fx[name] = motion.ease_attr(self, attr, target, duration, changed)

    def flash(self) -> None:
        """Fades the indicator in and restarts the hold timer, if there is anything to scroll."""
        if self.bar.maximum() > 0:
            self._show()

    def _show(self) -> None:
        """Fades the indicator in and restarts the hold timer."""
        self._to("level", 1.0, self.FADE_IN_MS)
        self._hold.start()

    def _fade_out(self) -> None:
        """Fades the indicator out unless it is being dragged or hovered."""
        if self._drag is None and not self.underMouse():
            self._to("level", 0.0, self.FADE_OUT_MS)
            self._to("hot", 0.0, self.FADE_OUT_MS)

    def _scrolled(self, _value: int) -> None:
        """Flashes the indicator on a scroll, but not on value changes caused by a resize.

        A value set by anything but the glide (dragging, keyboard focus) stops the glide. A value
        between whole device pixels moves on to the next one in the direction of travel.
        """
        step = self.snap_step()
        value = self.bar.value()
        if step > 1 and value % step and value != self.bar.maximum():
            # A glide snaps towards its target: its values can trail the last snapped one.
            up = self._glide.target[1] < value if self._gliding_value else value < self._last_value
            snapped = value - value % step + (0 if up else step)
            self.bar.setValue(min(max(0, snapped), self.bar.maximum()))  # Re-enters with the snapped value.
            return
        self._last_value = value
        if not self._gliding_value:
            self._glide.stop()
        if self._bounce or self._view is not None:
            self._shift_content()
        if self._resized.elapsed() > 200:  # A resize clamping the value is not scrolling.
            self.flash()
        self.update()

    # --- Smooth scrolling ----------------------------------------------------
    def scroll_to(self, value: float) -> None:
        """Glides the content to scroll position ``value`` (not below 0).

        A target beyond the current range is kept, so while the content is still growing (a row
        expanding at the end) the view follows it down.
        """
        value = max(0.0, value)
        here = self.bar.value()
        heading = self._glide.target[1] if self._glide.is_running() else here
        if round(value) == round(heading):  # Already there, or already on the way.
            return
        self._glide.start((0, here), (0, value))

    def scroll_by(self, delta: float) -> None:
        """Glides the content ``delta`` pixels on from where it is heading, within the range."""
        base = self._glide.target[1] if self._glide.is_running() else self.bar.value()
        self.scroll_to(min(max(0.0, base + delta), self.bar.maximum()))

    def ensure_visible(self, w: QWidget, height: int | None = None) -> None:
        """Glides the content so that ``w`` is in view, with a little room around it.

        Args:
            w: A widget inside the area's content.
            height: The height ``w`` will have, if it is still growing; defaults to its height.
        """
        top = w.mapTo(self.area.widget(), QPoint(0, 0)).y()
        self.ensure_span(top, w.height() if height is None else height)

    def ensure_span(self, top: int, h: int) -> None:
        """Glides the content so that its part from top, h pixels high, is in view, with a little room."""
        view = self.area.viewport().height()
        margin = max(0, min(self.VISIBLE_MARGIN, (view - h) // 2))
        base = self._glide.target[1] if self._glide.is_running() else self.bar.value()
        value = base
        if top + h + margin > value + view:
            value = top + h + margin - view
        if top - margin < value:  # A row taller than the view shows its top.
            value = top - margin
        self.scroll_to(value)

    def _wheel(self, e) -> None:
        """Turns a wheel or touchpad event into a glide; a notch scrolls at most one page."""
        if self._drag is not None:
            return
        if not e.pixelDelta().isNull():
            delta = -e.pixelDelta().y()
        else:
            step = min(max(1, QApplication.wheelScrollLines()) * self.LINE_PX, self.bar.pageStep())
            delta = -e.angleDelta().y() / 120 * step
        if delta:
            self.flash()
            heading = self._glide.target[1] if self._glide.is_running() else self.bar.value()
            top, end = heading <= 0, heading >= self.bar.maximum()
            if (delta < 0 and top) or (delta > 0 and end):  # Content that fits is at both ends.
                self._bounce_from(delta)
            elif self._pull:
                self._let_go()
            self.scroll_by(delta)

    def bouncing(self) -> bool:
        """Returns whether the content is bouncing."""
        return self._bounce_timer.isActive()

    def drawn_top(self) -> float:
        """Returns where the content's top is drawn, in px from the viewport's top."""
        return self._view.y if self._view is not None else float(self.area.widget().y())

    def _bounce_from(self, delta: float) -> None:
        """Pulls the content away from the edge that a scroll by delta runs into.

        The content hangs on a critically damped spring. Wheel events pull it further out, less
        and less the further it is; once the wheel rests for BOUNCE_HOLD_MS, the spring lets go
        and the content returns to its place without swinging past it.
        """
        if not win_effects.animation_effects_on():
            return
        self._show()  # flash() skips content that fits, which bounces too.
        pull = min(1.0, abs(delta) / (2 * self.LINE_PX)) * self.BOUNCE_NOTCH_PX
        self._pull = -math.copysign(min(self.BOUNCE_PULL_PX, abs(self._pull) + pull), delta)
        self._release.start()
        if not self.bouncing():
            self._view = _BounceView(self.area.viewport(), self.area.widget(), -float(self.bar.value()))
            self._shift_content()  # The live content moves out of view at once.
            self._bounce_clock.start()
            self._bounce_timer.start()

    def _let_go(self) -> None:
        """Lets the spring take the content back to its place."""
        self._release.stop()
        self._pull = 0.0

    def _bounce_step(self) -> None:
        """Moves the spring on to the current time and shifts the content with it."""
        t = self._bounce_clock.restart() / 1000.0
        w = self.BOUNCE_OUT_RATE if self._pull else self.BOUNCE_BACK_RATE
        x, v = self._stretch - self._pull, self._stretch_speed
        decay = math.exp(-w * t)
        self._stretch = self._pull + (x + (v + w * x) * t) * decay
        self._stretch_speed = (v - w * (v + w * x) * t) * decay
        if not self._pull and abs(self._stretch) < 0.3 and abs(self._stretch_speed) < 10.0:
            self._stretch = self._stretch_speed = 0.0
            self._bounce_timer.stop()
        # The shift gives way more and more as it nears BOUNCE_PX, like a rubber band.
        self._bounce = self.BOUNCE_PX * math.tanh(self._stretch / self.BOUNCE_PX)
        if not self.bouncing() and self._view is not None:
            self._view.deleteLater()
            self._view = None
        self._shift_content()
        self.update()  # The handle shortens with the bounce.
        if not self.bouncing():
            self.settled.emit()

    def _shift_content(self) -> None:
        """Moves the content to its scroll position plus the bounce.

        While it bounces, the content is drawn at the exact offset and the live content waits out of
        view, keeping the focus and the caret.
        """
        content = self.area.widget()
        if self._view is None:
            content.move(content.x(), -self.bar.value() + round(self._bounce))
            return
        content.move(content.x(), self.PARKED_Y)
        dpr = self.area.devicePixelRatioF()
        self._view.y = round((-self.bar.value() + self._bounce) * dpr) / dpr  # Whole device pixels.
        self._view.update()

    def _glide_step(self, _x: int, y: int) -> None:
        """Sets the bar's value for one frame of the glide."""
        self._gliding_value = True
        try:
            self.bar.setValue(y)
        finally:
            self._gliding_value = False

    def _place(self) -> None:
        """Places the indicator along the area's right edge, REACH px beyond it."""
        area = self.area
        origin = area.mapTo(self.parentWidget(), QPoint(area.width() - self.W + self.REACH, 0))
        self.setGeometry(origin.x(), origin.y(), self.W, area.height())
        self.raise_()
        self.update()

    def eventFilter(self, obj, ev):
        """Re-places the indicator on area resizes and scrolls smoothly on wheel events.

        While the content bounces, the area putting it back in place (as it does on any layout
        change) is undone at once, before it can be drawn under the bouncing view.
        """
        kind = ev.type()
        if kind == QEvent.Move and self._view is not None and obj is self.area.widget():
            if obj.y() != self.PARKED_Y:
                obj.move(obj.x(), self.PARKED_Y)
        elif kind == QEvent.LayoutRequest and obj is self.area.widget():
            QTimer.singleShot(0, self.area, self._align_end)  # Once the layout has its new size hint.
        elif kind == QEvent.Resize and obj is self.area:
            self._resized.restart()
            self._place()
            QTimer.singleShot(0, self.area, self._align_end)  # Once the viewport has its new size.
        elif kind == QEvent.Move and obj is self.area:
            self._place()  # It sits on the area's parent, so it follows the area.
        elif kind == QEvent.Wheel:
            self._wheel(ev)
            return True  # The area's own wheel handling would jump.
        return False

    # --- Geometry ------------------------------------------------------------
    def _handle(self) -> QRectF:
        """Returns the handle rectangle for the scroll position, the bounce and the hover level.

        While the content is pulled past an edge, the handle is pressed against that edge and
        shorter by the pull, down to a short pill.
        """
        track = self.height() - 2 * self.MARGIN
        page, top = self.bar.pageStep(), self.bar.maximum()
        length = max(self.MIN_HANDLE, track * page / max(1, page + top))
        length = max(2 * self.THICK, length - abs(self._bounce))
        if self._bounce > 0:  # Pulled down past the top.
            y = self.MARGIN
        elif self._bounce < 0:  # Pulled up past the end.
            y = self.MARGIN + track - length
        else:
            y = self.MARGIN + (track - length) * (self.bar.value() / top if top else 0.0)
        w = self.THIN + (self.THICK - self.THIN) * self._hot
        return QRectF(self.width() - self.MARGIN - w, y, w, length)

    # --- Events --------------------------------------------------------------
    @override
    def enterEvent(self, e):
        self._to("hot", 1.0, motion.HoverFx.IN_MS)
        self.flash()

    @override
    def leaveEvent(self, e):
        if self._drag is None:
            self._to("hot", 0.0, motion.HoverFx.OUT_MS)
        self._hold.start()

    def mousePressEvent(self, e):
        """Starts dragging on the handle; elsewhere on the track, scrolls one page towards it."""
        if e.button() != Qt.LeftButton:
            return
        handle = self._handle()
        y = e.position().y()
        if handle.top() <= y <= handle.bottom():
            self._glide.stop()
            self._drag = y - handle.top()
        else:  # On the track: one page towards the pointer.
            self.scroll_by(self.bar.pageStep() if y > handle.bottom() else -self.bar.pageStep())
        self.flash()

    @override
    def mouseMoveEvent(self, e):
        if self._drag is None:
            return
        track = self.height() - 2 * self.MARGIN - self._handle().height()
        fraction = (e.position().y() - self._drag - self.MARGIN) / max(1.0, track)
        self.bar.setValue(round(min(1.0, max(0.0, fraction)) * self.bar.maximum()))

    @override
    def mouseReleaseEvent(self, e):
        self._drag = None
        if not self.underMouse():
            self._to("hot", 0.0, motion.HoverFx.OUT_MS)
        self._hold.start()

    @override
    def wheelEvent(self, e):
        self._wheel(e)  # Outside the area, the wheel would not reach it.

    @override
    def paintEvent(self, _):
        if self._level <= 0.0:
            return
        theme = self.theme
        idle, hot = QColor(theme.tertiary), QColor(theme.secondary)
        color = QColor(*(round(a + (b - a) * self._hot) for a, b in zip(idle.getRgb()[:3], hot.getRgb()[:3])))
        color.setAlphaF((0.55 + 0.35 * self._hot) * self._level)
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(color)
        handle = self._handle()
        p.drawRoundedRect(handle, handle.width() / 2, handle.width() / 2)


# --- Segmented control -------------------------------------------------------
class SegmentedControl(QWidget):
    """Segmented control for one-of-several settings in the tray menu.

    Draws a rounded track, a raised pill that eases to the chosen segment, thin dividers that
    fade out next to the pill, and a soft hover on the other segments.

    Attributes:
        theme: The theme used for drawing.
        options: ``(key, label)`` pairs, one per segment.
        keys: The option keys, in order.
        index: Index of the chosen segment.
        pos_f: Pill position in segments, eased towards ``index``.
        hover: Index of the segment under the cursor, or None.

    Signals:
        changed: Emitted with the key of the segment the user chose.
    """

    changed = Signal(str)

    W, H = 248, 40
    # Track inset: the left edge lines up with the menu icons' left, the right with the switches'.
    INSET_L, INSET_R = 14, 14
    TRACK_H, RADIUS = 28, 8
    SLIDE_MS = 220

    def __init__(self, theme: Theme, options: list[tuple[str, str]], current: str, parent=None):
        """Builds the control.

        Args:
            theme: The theme to draw with.
            options: ``(key, label)`` pairs, one per segment.
            current: Key of the initially chosen segment; the first one if unknown.
            parent: Optional parent widget.
        """
        super().__init__(parent)
        self.theme = theme
        self.options = options
        self.keys = [k for k, _ in options]
        self.index = self.keys.index(current) if current in self.keys else 0
        self.pos_f = float(self.index)  # Pill position in segments, eased.
        self._tween: motion.Tween | None = None
        self.hover: int | None = None
        self._hover_level = 0.0
        self._hover_tween: motion.Tween | None = None
        self.setFixedSize(self.W, self.H)
        self.setMouseTracking(True)
        self.setCursor(Qt.PointingHandCursor)

    # --- State ---------------------------------------------------------------
    def set_options(self, options: list[tuple[str, str]]) -> None:
        """Replaces the segment labels (on a language switch); the keys stay the same."""
        self.options = options
        self.update()

    def set_current(self, key: str, animate: bool = True) -> None:
        """Selects the segment for ``key``, sliding the pill there unless ``animate`` is False."""
        if key not in self.keys:
            return
        i = self.keys.index(key)
        if i == self.index:
            return
        self.index = i
        if not animate:
            self.pos_f = float(i)
            self.update()
            return
        if self._tween is not None:
            self._tween.stop()
        start = self.pos_f

        def step(v: float) -> None:
            self.pos_f = start + (i - start) * v
            self.update()

        self._tween = motion.Tween(self, self.SLIDE_MS, step)
        self._tween.start()

    # --- Geometry ------------------------------------------------------------
    def _track(self) -> QRectF:
        """Returns the rounded track rectangle."""
        return QRectF(self.INSET_L, (self.H - self.TRACK_H) / 2, self.W - self.INSET_L - self.INSET_R, self.TRACK_H)

    def _seg_w(self) -> float:
        """Returns the width of one segment."""
        return self._track().width() / len(self.keys)

    def _index_at(self, x: float) -> int | None:
        """Returns the segment index at ``x``, or None outside the track."""
        track = self._track()
        if not track.left() <= x < track.right():
            return None
        return min(len(self.keys) - 1, int((x - track.left()) / self._seg_w()))

    # --- Events --------------------------------------------------------------
    @override
    def mouseMoveEvent(self, e):
        i = self._index_at(e.position().x())
        if i != self.hover:
            self.hover = i
            if self._hover_tween is not None:
                self._hover_tween.stop()
            if i is not None:
                self._hover_tween = motion.Tween(self, motion.HoverFx.IN_MS, self._set_hover)
                self._hover_tween.start()
            self.update()

    def _set_hover(self, v: float) -> None:
        self._hover_level = v
        self.update()

    @override
    def leaveEvent(self, e):
        self.hover = None
        self.update()

    @override
    def mouseReleaseEvent(self, e):
        i = self._index_at(e.position().x())
        if i is not None and i != self.index:
            self.set_current(self.keys[i])
            self.changed.emit(self.keys[i])

    # --- Painting ------------------------------------------------------------
    @override
    def paintEvent(self, _):
        theme = self.theme
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        track = self._track()
        w = self._seg_w()
        p.setPen(Qt.NoPen)
        p.setBrush(css_color(theme.seg_track))
        p.drawRoundedRect(track, self.RADIUS, self.RADIUS)

        if self.hover is not None and self.hover != self.index:
            color = css_color(theme.hover)
            color.setAlphaF(color.alphaF() * self._hover_level)
            p.setBrush(color)
            hover_rect = QRectF(track.left() + self.hover * w, track.top(), w, track.height()).adjusted(2, 2, -2, -2)
            p.drawRoundedRect(hover_rect, self.RADIUS - 2, self.RADIUS - 2)

        divider = css_color(theme.separator)
        for i in range(1, len(self.keys)):  # Dividers fade out where the pill is next to them.
            near = min(abs(i - self.pos_f), abs(i - self.pos_f - 1))  # Distance to the pill's edges.
            alpha = min(1.0, near * 2)
            if alpha > 0:
                color = QColor(divider)
                color.setAlphaF(color.alphaF() * alpha)
                p.fillRect(QRectF(track.left() + i * w - 0.5, track.center().y() - 7, 1, 14), color)

        pill = QRectF(track.left() + self.pos_f * w, track.top(), w, track.height()).adjusted(2, 2, -2, -2)
        for grow, alpha in ((1.5, 10), (0.5, 18)):  # Soft shadow under the raised pill.
            p.setBrush(QColor(0, 0, 0, alpha))
            radius = self.RADIUS - 2 + grow
            p.drawRoundedRect(pill.adjusted(-grow, -grow + 1, grow, grow + 1), radius, radius)
        p.setBrush(css_color(theme.seg_pill))
        p.drawRoundedRect(pill, self.RADIUS - 2, self.RADIUS - 2)

        normal = QFont(self.font())
        normal.setPointSizeF(9)
        bold = QFont(normal)
        bold.setWeight(QFont.DemiBold)
        p.setPen(QColor(theme.text))
        for i, (_, text) in enumerate(self.options):
            p.setFont(bold if i == self.index else normal)
            p.drawText(QRectF(track.left() + i * w, track.top(), w, track.height() - 1), Qt.AlignCenter, text)


# --- Text size ---------------------------------------------------------------
class TextSizeSlider(QWidget):
    """Text size slider for the tray menu.

    Shows a small A, a track with one tick per step and a round white knob, and a large A.
    A press anywhere on the bar grabs the knob, which then follows the pointer; the size changes
    only when the knob is close to a tick, so a hand resting between two ticks cannot flip it.
    On release the knob eases onto the nearest step. The mouse wheel moves one step per full
    notch. The knob grows a little under the cursor and a little more while held, both eased.

    Attributes:
        theme: The theme used for drawing.
        index: Index into ``TEXT_SCALES`` of the current step.
        pos_f: Knob position in steps, eased or following the pointer.

    Signals:
        changed: Emitted with the scale of each newly reached step.
    """

    changed = Signal(float)

    W, H = 248, 40
    LEFT, RIGHT = 37, 42  # Track inset from each side, where the A's sit (equal gaps, measured).
    KNOB = 22
    HOVER_GROW, GRAB_GROW = 0.08, 0.16  # Knob scale added on hover and while held.
    GRAB_MS = 140
    SETTLE_MS = 180  # The knob easing onto a step.

    def __init__(self, theme: Theme, scale: float, parent=None):
        """Builds the slider at the ``TEXT_SCALES`` step nearest to ``scale``."""
        super().__init__(parent)
        self.theme = theme
        self.index = min(range(len(TEXT_SCALES)), key=lambda i: abs(TEXT_SCALES[i] - scale))
        self.pos_f = float(self.index)  # Knob position in steps, eased.
        self._tween: motion.Tween | None = None
        self._grab: float | None = None  # Pointer offset from the knob centre while dragging.
        self._wheel = 0  # Wheel delta not yet turned into a step.
        self._knob_hover = self._knob_held = 0.0  # Eased levels.
        self._fx: dict[str, motion.Tween] = {}
        self.setFixedSize(self.W, self.H)
        self.setMouseTracking(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setAccessibleName(tr("settings.text_size"))

    def _x(self, pos: float) -> float:
        """Returns the x coordinate of a position on the track, measured in steps."""
        return self.LEFT + (self.W - self.LEFT - self.RIGHT) * pos / (len(TEXT_SCALES) - 1)

    def _pos_at(self, x: float) -> float:
        """Returns the track position in steps at ``x``, clamped to the track."""
        span = self.W - self.LEFT - self.RIGHT
        return min(len(TEXT_SCALES) - 1.0, max(0.0, (x - self.LEFT) / span * (len(TEXT_SCALES) - 1)))

    def _on_knob(self, x: float) -> bool:
        """Returns whether ``x`` is on the knob, with 2 px of slack."""
        return abs(x - self._x(self.pos_f)) <= self.KNOB / 2 + 2

    def _level_to(self, name: str, target: float, duration: int) -> None:
        """Eases the knob level ``_knob_<name>`` ("hover" or "held") to ``target``."""
        if name in self._fx:
            self._fx.pop(name).stop()
        attr = "_knob_" + name
        if getattr(self, attr) == target:
            return
        self._fx[name] = motion.ease_attr(self, attr, target, duration)

    def _reach(self, index: int) -> None:
        """Makes ``index`` the current step, emitting ``changed`` if it is new."""
        if index != self.index:
            self.index = index
            self.changed.emit(TEXT_SCALES[index])

    def _ease_to(self, index: int) -> None:
        """Eases the knob onto step ``index`` and makes it the current step."""
        if self._tween is not None:
            self._tween.stop()
        start = self.pos_f

        def step(v: float) -> None:
            self.pos_f = start + (index - start) * v
            self.update()

        self._tween = motion.Tween(self, self.SETTLE_MS, step)
        self._tween.start()
        self._reach(index)

    STICKY = 0.3  # While dragging, a step is taken only within this distance (in steps) of its tick.

    def _follow(self, x: float) -> None:
        """Moves the knob with the pointer, taking a step only when it is clearly at a tick.

        This keeps a hand resting between two ticks from flipping the size back and forth.
        """
        self.pos_f = self._pos_at(x - self._grab)
        nearest = round(self.pos_f)
        if abs(self.pos_f - nearest) <= self.STICKY:
            self._reach(nearest)
        self.update()

    @override
    def mousePressEvent(self, e):
        if e.button() != Qt.LeftButton:
            return
        if self._tween is not None:
            self._tween.stop()
        x = e.position().x()
        # On the knob, the grip offset is kept. Elsewhere on the bar, the knob jumps under the
        # pointer and the same press keeps dragging it.
        self._grab = x - self._x(self.pos_f) if self._on_knob(x) else 0.0
        self.setCursor(Qt.ClosedHandCursor)
        self._level_to("held", 1.0, self.GRAB_MS)
        self._follow(x)

    @override
    def mouseMoveEvent(self, e):
        x = e.position().x()
        if self._grab is None:  # Just hovering: an open hand and a slight lift over the knob.
            over_knob = self._on_knob(x)
            self.setCursor(Qt.OpenHandCursor if over_knob else Qt.PointingHandCursor)
            self._level_to("hover", 1.0 if over_knob else 0.0,
                           motion.HoverFx.IN_MS if over_knob else motion.HoverFx.OUT_MS)
            return
        self._follow(x)

    @override
    def mouseReleaseEvent(self, e):
        if self._grab is not None:
            self._grab = None
            self._ease_to(round(self.pos_f))
            self._level_to("held", 0.0, self.GRAB_MS)
            self.setCursor(Qt.OpenHandCursor if self.rect().contains(e.position().toPoint()) else Qt.PointingHandCursor)

    @override
    def leaveEvent(self, e):
        if self._grab is None:
            self._level_to("hover", 0.0, motion.HoverFx.OUT_MS)

    def wheelEvent(self, e):
        """Takes one step per full wheel notch (120 units of accumulated delta).

        Touchpads send many small deltas, which would otherwise each jump a whole size.
        """
        dy = e.angleDelta().y()
        if dy and self._wheel and (dy > 0) != (self._wheel > 0):
            self._wheel = 0  # The direction changed, so accumulation starts over.
        self._wheel += dy
        while abs(self._wheel) >= 120:
            step = 1 if self._wheel > 0 else -1
            self._wheel -= 120 * step
            self._ease_to(min(len(TEXT_SCALES) - 1, max(0, self.index + step)))
        e.accept()

    @override
    def paintEvent(self, _):
        theme = self.theme
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        cy = self.H / 2
        p.setPen(QColor(theme.secondary))
        # The A's span the same edges as the segmented tracks and the switch (measured); the
        # large glyph sits low, so it is raised to centre on the track.
        labels = (
            (8.5, QRectF(SegmentedControl.INSET_L - 0.5, 0, 20, self.H), Qt.AlignLeft),
            (14.5, QRectF(self.W - 30, -1.5, 30 - SegmentedControl.INSET_R + 1.5, self.H), Qt.AlignRight),
        )
        for size, rect, align in labels:
            font = QFont(self.font())
            font.setPointSizeF(size)
            p.setFont(font)
            p.drawText(rect, align | Qt.AlignVCenter, "A")
        track = QColor(theme.tertiary)
        track.setAlphaF(0.45)
        x0, x1 = self._x(0), self._x(len(TEXT_SCALES) - 1)
        p.setPen(Qt.NoPen)
        p.setBrush(track)
        p.drawRoundedRect(QRectF(x0, cy - 1.5, x1 - x0, 3), 1.5, 1.5)
        for i in range(len(TEXT_SCALES)):  # One tick per step.
            p.drawRoundedRect(QRectF(self._x(i) - 1, cy - 5, 2, 10), 1, 1)
        knob = QPointF(self._x(self.pos_f), cy)
        radius = self.KNOB / 2 * (1 + self.HOVER_GROW * self._knob_hover + self.GRAB_GROW * self._knob_held)
        lift = self._knob_held  # While held, the shadow spreads and drops a little, as if picked up.
        for grow, alpha in ((2.0 + 2 * lift, 14 + 6 * lift), (1.0 + lift, 22 + 6 * lift)):  # Soft shadow.
            p.setBrush(QColor(0, 0, 0, round(alpha)))
            p.drawEllipse(knob + QPointF(0, 1 + lift), radius + grow * 0.5, radius + grow * 0.5)
        p.setBrush(QColor(255, 255, 255))
        p.setPen(QPen(QColor(0, 0, 0, 25), 0.5))
        p.drawEllipse(knob, radius, radius)


# --- Tag picker --------------------------------------------------------------
class TagPicker(QWidget):
    """One row of colour dots (without names) for choosing a note's tag.

    The current tag gets a ring; hovering fades in a lighter ring. The last dot, a colour wheel,
    picks any colour and shows the custom colour in its centre once one is chosen.

    Attributes:
        theme: The theme used for drawing.
        custom: The current custom colour as "#RRGGBB", or None.
        current: The current tag key, or ``CUSTOM``.
        keys: The tag keys in display order, ending with ``CUSTOM``.
        hover: Index of the dot under the cursor, or None.

    Signals:
        picked: Emitted with the clicked ``TAGS`` key, or ``CUSTOM``.
    """

    picked = Signal(str)
    CUSTOM = "custom"

    DOT, GAP, PAD = 16, 12, 18

    def __init__(self, theme: Theme, current: str, parent=None):
        """Builds the picker; ``current`` is a ``TAGS`` key or a "#RRGGBB" custom colour."""
        super().__init__(parent)
        self.theme = theme
        self.custom = current.upper() if is_hex(current) else None
        self.current = self.CUSTOM if self.custom else current
        self.keys = [*TAGS, self.CUSTOM]
        self.hover: int | None = None
        self._level = 0.0
        self._hover_tween = motion.Tween(self, motion.HoverFx.IN_MS, self._set_level)
        self.setMouseTracking(True)
        self.setCursor(Qt.PointingHandCursor)
        count = len(self.keys)
        self.setFixedSize(2 * self.PAD + count * self.DOT + (count - 1) * self.GAP, self.DOT + 18)

    def _dot(self, i: int) -> QRectF:
        """Returns the rectangle of dot ``i``."""
        return QRectF(self.PAD + i * (self.DOT + self.GAP), (self.height() - self.DOT) / 2, self.DOT, self.DOT)

    def _index_at(self, pos) -> int | None:
        """Returns the index of the dot whose padded hit area contains ``pos``, or None."""
        for i in range(len(self.keys)):
            if self._dot(i).adjusted(-self.GAP / 2, -6, self.GAP / 2, 6).contains(pos):
                return i
        return None

    @override
    def mouseMoveEvent(self, e):
        i = self._index_at(e.position())
        if i != self.hover:
            self.hover = i
            if i is not None:  # The hover ring fades in on each new dot.
                self._hover_tween.start()
            self.update()

    def _set_level(self, v: float) -> None:
        self._level = v
        self.update()

    @override
    def leaveEvent(self, e):
        self.hover = None
        self.update()

    @override
    def mouseReleaseEvent(self, e):
        i = self._index_at(e.position())
        if i is not None:
            self.picked.emit(self.keys[i])

    @override
    def paintEvent(self, _):
        theme = self.theme
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        for i, key in enumerate(self.keys):
            dot = self._dot(i)
            color = TAGS.get(key)
            if key == self.CUSTOM:  # A soft colour wheel; a chosen custom colour sits inside.
                wheel = QConicalGradient(dot.center(), 90)
                for j in range(7):
                    wheel.setColorAt(j / 6, QColor.fromHsvF(min(j / 6, 0.999), 0.45, 0.97))
                p.setPen(QPen(QColor(0, 0, 0, 30), 1))
                p.setBrush(wheel)
                p.drawEllipse(dot)
                if self.custom:
                    p.setBrush(QColor(self.custom))
                    p.drawEllipse(dot.adjusted(4, 4, -4, -4))
            elif color is None:  # Untagged: a quiet ring.
                p.setPen(QPen(QColor(theme.tertiary), 1.5))
                p.setBrush(Qt.NoBrush)
                p.drawEllipse(dot.adjusted(1, 1, -1, -1))
            else:
                p.setPen(QPen(QColor(0, 0, 0, 30), 1))  # Keeps the pale cream visible.
                p.setBrush(QColor(color))
                p.drawEllipse(dot)
            ring = dot.adjusted(-3.5, -3.5, 3.5, 3.5)
            if key == self.current:
                p.setPen(QPen(QColor(theme.text), 1.5))
                p.setBrush(Qt.NoBrush)
                p.drawEllipse(ring)
            elif i == self.hover:
                ring_color = QColor(theme.tertiary)
                ring_color.setAlphaF(self._level)
                p.setPen(QPen(ring_color, 1.5))
                p.setBrush(Qt.NoBrush)
                p.drawEllipse(ring)


# --- Grabber -----------------------------------------------------------------
class Grabber(QWidget):
    """Pill-shaped drag handle; dragging it moves the whole note window.

    The pill is a translucent shade over the glass and its tag colour. Hovered or held, it grows
    wider and stronger.

    Attributes:
        theme: The theme used for drawing.
        level: Hover level, eased from 0 to 1.
    """

    def __init__(self, theme: Theme, parent=None):
        """Builds the pill.

        Args:
            theme: The theme the pill takes its colour from.
            parent: The widget it sits in.
        """
        super().__init__(parent)
        self.theme = theme
        self.level = 0.0
        self._tween: motion.Tween | None = None
        self.setFixedSize(120, 18)
        self.setCursor(Qt.OpenHandCursor)

    def _hover_to(self, target: float, duration: int) -> None:
        """Eases the hover level to ``target`` over ``duration`` milliseconds."""
        if self._tween is not None:
            self._tween.stop()
        self._tween = motion.ease_attr(self, "level", target, duration)

    @override
    def enterEvent(self, e):
        self._hover_to(1.0, motion.HoverFx.IN_MS)

    @override
    def leaveEvent(self, e):
        self._hover_to(0.0, motion.HoverFx.OUT_MS)

    def mousePressEvent(self, e):
        """Starts a native system move of the window, which is smooth and works across monitors."""
        if e.button() == Qt.LeftButton:
            handle = self.window().windowHandle()
            if handle is not None:
                handle.startSystemMove()
            e.accept()

    @override
    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        level = self.level
        w = 36 + 8 * level
        idle, hot = self.theme.pill_alpha
        color = QColor(self.theme.pill_shade)
        color.setAlphaF(idle + (hot - idle) * level)
        rect = QRectF((self.width() - w) / 2, 6, w, 5)
        p.setPen(Qt.NoPen)
        p.setBrush(color)
        p.drawRoundedRect(rect, 2.5, 2.5)

"""Window and row transitions: short, eased fades shared by notes, menus and popups.

Windows drops a window's acrylic while its opacity is below 1, so the transitions work around it:

- Appearing: acrylic windows fade in over a blurred snapshot of what lies behind them
  (BackdropFade), which then cross-fades into the live acrylic; menus simply fade in.
- Disappearing: the real window hides at once and a snapshot "ghost" fades out in its place.
"""
from __future__ import annotations

from PySide6.QtCore import QEasingCurve, QElapsedTimer, QEvent, QObject, QPoint, QPointF, QRect, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QCursor, QGuiApplication, QImage, QMouseEvent, QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import (
    QAbstractButton,
    QApplication,
    QGraphicsBlurEffect,
    QGraphicsEffect,
    QGraphicsOpacityEffect,
    QGraphicsPixmapItem,
    QGraphicsScene,
    QWidget,
)

from .compat import override
from .theme import CONTROL_RADIUS

QWIDGETSIZE_MAX = (1 << 24) - 1

EASE_OUT = QEasingCurve.OutCubic
POP_IN_MS = 160  # Menus and popups.
POP_OUT_MS = 120
NOTE_IN_MS = 280
NOTE_OUT_MS = 200
HANDOVER_MS = 180  # Blurred snapshot -> live acrylic.
CROSSFADE_MS = 250  # Theme or language switch.
ITEM_IN_MS = 200  # Text, todo and reminder rows.
ITEM_OUT_MS = 160
UNFOLD_MS = 340  # A long item opening in place, or folding back.
UNFOLD_EASING = QEasingCurve.InOutCubic  # Starts and settles gently.
REVEAL_MS = 220  # Markdown marks growing in as an item is edited, or shrinking away after.
REVEAL_EASING = QEasingCurve.InOutCubic  # The text moves with them: starts and settles gently.
MODE_MS = 240  # Switching between viewing and editing.
ITEM_DELETE_MS = 280  # A deleted row fading while the rows below cover it.
BLUR_RADIUS = 28
STAND_IN_SCALE = 8  # The acrylic stand-in is computed this many times smaller than its area.
FRAME_MS = 16


class Tween:
    """Eased 0 -> 1 progress, ticked once per frame.

    Unlike QVariantAnimation, which is driven by the wall clock, a hitch only delays the tween:
    each tick advances by at most two frames. A window's first show can stall the GUI thread for
    about 50 ms, which would otherwise swallow the first third of a short transition.

    While it runs, a tween holds a timer that is a child of its parent, and it stops when the
    parent is deleted; a finished or stopped tween holds no timer.

    Attributes:
        duration: Length of the transition in milliseconds; may be changed between runs.
        on_value: Called with the eased value (0..1) on every tick, and once with 0 on start.
        on_done: Optional callable invoked once progress reaches 1.
        curve: The easing curve applied to the linear progress.
        progress: Linear progress, 0..1.
    """

    _running: set["Tween"] = set()  # Keeps running tweens alive.

    def __init__(self, parent: QObject, duration: int, on_value, on_done=None, easing=EASE_OUT):
        """Sets up the tween; start() runs it.

        Args:
            parent: The object whose deletion stops the tween.
            duration: Length in milliseconds.
            on_value: Called with the eased value (0..1) on every tick.
            on_done: Called once the tween has finished, if given.
            easing: The easing curve type.
        """
        self.duration, self.on_value, self.on_done = duration, on_value, on_done
        self.curve = QEasingCurve(easing)
        self.progress = 0.0
        self._parent = parent
        self._clock = QElapsedTimer()
        self._last = 0
        self._timer: QTimer | None = None
        self._first_paint: _FirstPaint | None = None

    def start(self) -> None:
        """Restarts the tween from 0, reporting the initial value immediately."""
        self._release()
        self.progress = 0.0
        self._clock.start()
        self._last = 0
        self.on_value(self.curve.valueForProgress(0.0))
        timer = QTimer(self._parent)
        timer.setTimerType(Qt.PreciseTimer)
        timer.setInterval(FRAME_MS)
        timer.timeout.connect(self._tick)
        timer.destroyed.connect(lambda _=None: Tween._running.discard(self))
        self._timer = timer
        Tween._running.add(self)
        timer.start()

    def start_after_first_paint(self, w: QWidget) -> None:
        """Starts the tween once w has painted (and flushed) its first frame, unless stopped first."""
        self._first_paint = _FirstPaint(w, self)

    def stop(self) -> None:
        """Stops the tween where it is, without calling on_done."""
        if self._first_paint is not None:
            self._first_paint.cancel()
            self._first_paint = None
        self._release()

    def is_running(self) -> bool:
        """Returns whether the tween is still ticking."""
        return self._timer is not None

    def _release(self) -> None:
        """Stops and deletes the timer."""
        timer, self._timer = self._timer, None
        Tween._running.discard(self)
        if timer is not None:
            try:
                timer.stop()
                timer.deleteLater()
            except RuntimeError:  # Deleted with the parent.
                pass

    def _tick(self) -> None:
        now = self._clock.elapsed()
        dt = min(now - self._last, 2 * FRAME_MS)
        self._last = now
        self.progress = min(1.0, self.progress + dt / self.duration)
        self.on_value(self.curve.valueForProgress(self.progress))
        if self.progress >= 1.0 and self._timer is not None:
            self._release()
            if self.on_done is not None:
                self.on_done()


def ease(parent: QObject, start: float, target: float, duration: int, apply, on_done=None,
         easing=EASE_OUT) -> Tween:
    """Starts and returns a tween that calls apply with values eased from start to target.

    Args:
        parent: The tween's parent; the tween stops when it is deleted.
        start: The first value.
        target: The last value.
        duration: Length of the transition in milliseconds.
        apply: Called with each value.
        on_done: Optional callable invoked once the target is reached.
        easing: The easing curve.
    """
    tween = Tween(parent, duration, lambda v: apply(start + (target - start) * v), on_done, easing)
    tween.start()
    return tween


def ease_attr(obj: QObject, attr: str, target: float, duration: int, on_change=None, on_done=None,
              easing=EASE_OUT) -> Tween:
    """Starts and returns a tween that eases obj's attribute attr to target.

    Args:
        obj: The object that owns the attribute; also the tween's parent.
        attr: The attribute's name.
        target: The attribute's last value.
        duration: Length of the transition in milliseconds.
        on_change: Called after each change; defaults to obj.update.
        on_done: Optional callable invoked once the target is reached.
        easing: The easing curve.
    """
    on_change = on_change or obj.update

    def apply(value: float) -> None:
        setattr(obj, attr, value)
        on_change()

    return ease(obj, getattr(obj, attr), target, duration, apply, on_done, easing)


def display_frame_ms() -> int:
    """Returns the frame time of the fastest screen in ms, between 4 (240 Hz) and FRAME_MS."""
    rate = max((screen.refreshRate() for screen in QGuiApplication.screens()), default=60.0)
    return max(4, min(FRAME_MS, int(1000 / max(rate, 1.0))))


class WindowGlide(QObject):
    """Glides a position, such as a window's or a scroll position, to a target.

    The offset from the target eases away to nothing. The target may move during the glide, and
    position() is always current. Frames follow the display's refresh rate.

    Attributes:
        duration: Length of a glide in milliseconds.
        target: Where the window is gliding to, as (x, y).
    """

    def __init__(self, parent: QObject, duration: int, apply, easing=QEasingCurve.OutQuint):
        """Initialises the glide.

        Args:
            parent: Owner of the glide.
            duration: Length of a glide in milliseconds.
            apply: Called with (x, y) on every frame to move the window.
            easing: The easing curve of the offset.
        """
        super().__init__(parent)
        self.duration, self._apply = duration, apply
        self.target = (0, 0)
        self._offset = (0, 0)  # Offset from the target when the glide began.
        self._on_done = None
        self._curve = QEasingCurve(easing)
        self._clock = QElapsedTimer()
        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.PreciseTimer)
        self._timer.setInterval(FRAME_MS)
        self._timer.timeout.connect(self._tick)

    def start(self, here: tuple[int, int], target: tuple[int, int], on_done=None) -> None:
        """Starts gliding from here to target; on_done, if given, is called once it arrives."""
        self._on_done = on_done
        self._timer.setInterval(display_frame_ms())
        self.target = target
        self._offset = (here[0] - target[0], here[1] - target[1])
        self._clock.start()
        self._timer.start()
        self._apply(*self.position())

    def stop(self) -> None:
        """Stops the glide where it is."""
        if self._timer.isActive():
            here = self.position()
            self._timer.stop()
            self.target, self._offset = here, (0, 0)

    def is_running(self) -> bool:
        """Returns whether a glide is in progress."""
        return self._timer.isActive()

    def position(self) -> tuple[int, int]:
        """Returns the current position: the target plus what is left of the offset."""
        left = 0.0
        if self._timer.isActive():
            progress = self._clock.elapsed() / self.duration
            left = 0.0 if progress >= 1 else 1.0 - self._curve.valueForProgress(progress)
        return round(self.target[0] + self._offset[0] * left), round(self.target[1] + self._offset[1] * left)

    def _tick(self) -> None:
        done = self._clock.elapsed() >= self.duration
        if done:
            self._timer.stop()
        self._apply(*self.position())
        if done and self._on_done is not None:
            self._on_done()


class _FirstPaint(QObject):
    """One-shot event filter that starts a tween after the widget's first paint."""

    def __init__(self, w: QWidget, tween: Tween):
        super().__init__(w)
        self.tween: Tween | None = tween
        w.installEventFilter(self)

    def cancel(self) -> None:
        """Keeps the tween from starting."""
        self.tween = None
        self.deleteLater()

    def eventFilter(self, obj, ev):
        if ev.type() == QEvent.Paint:
            obj.removeEventFilter(self)
            QTimer.singleShot(0, self, self._start)  # Deferred until this paint has reached the screen.
        return False

    def _start(self) -> None:
        """Starts the tween unless it was cancelled, then deletes this filter."""
        tween, self.tween = self.tween, None
        if tween is not None:
            tween._first_paint = None
            tween.start()
        self.deleteLater()


# --- Snapshots ---------------------------------------------------------------
def grab_screen(rect: QRect) -> QPixmap | None:
    """Returns what is currently on screen inside rect, as composited by DWM.

    Args:
        rect: The area to capture, in global coordinates.

    Returns:
        The captured pixmap, or None if rect is not on any screen or the grab failed.
    """
    screen = QGuiApplication.screenAt(rect.center())
    if screen is None:
        return None
    origin = screen.geometry().topLeft()
    pm = screen.grabWindow(0, rect.x() - origin.x(), rect.y() - origin.y(), rect.width(), rect.height())
    return None if pm.isNull() else pm


def blur(pm: QPixmap, radius: float) -> QPixmap:
    """Returns a blurred copy of ``pm``, the same size and device pixel ratio.

    Args:
        pm: The pixmap to blur.
        radius: Blur radius in device-independent pixels.
    """
    dpr = pm.devicePixelRatio()
    source = QPixmap(pm)
    source.setDevicePixelRatio(1.0)
    item = QGraphicsPixmapItem(source)
    effect = QGraphicsBlurEffect()
    effect.setBlurRadius(radius * dpr)
    effect.setBlurHints(QGraphicsBlurEffect.QualityHint)
    item.setGraphicsEffect(effect)
    scene = QGraphicsScene()
    scene.addItem(item)
    out = QPixmap(source.size())
    out.fill(Qt.transparent)
    p = QPainter(out)
    scene.render(p, QRectF(out.rect()), QRectF(source.rect()))
    p.end()
    out.setDevicePixelRatio(dpr)
    return out


def blurred_backdrop(rect: QRect, tint: QColor, radius: int = BLUR_RADIUS) -> QPixmap | None:
    """Returns a blurred, tinted snapshot of the screen behind rect.

    The result stands in for the system acrylic while a window cannot show it.

    Args:
        rect: The window area, in global coordinates.
        tint: Colour painted over the blurred snapshot.
        radius: Blur radius in device-independent pixels.

    Returns:
        A pixmap the size of rect, or None if the screen could not be grabbed.
    """
    pad = radius * 2  # Blurs from the real surroundings rather than from transparent edges.
    pm = grab_screen(rect.adjusted(-pad, -pad, pad, pad))
    if pm is None:
        return None
    out = blur(pm, radius)
    dpr = out.devicePixelRatio()
    p = QPainter(out)
    p.fillRect(QRectF(0, 0, out.width() / dpr, out.height() / dpr), tint)
    p.end()
    pad_px = round(pad * dpr)
    out = out.copy(pad_px, pad_px, out.width() - 2 * pad_px, out.height() - 2 * pad_px)
    out.setDevicePixelRatio(dpr)
    return out


def acrylic_stand_in(rect: QRect, saturation: float, tint: QColor | None = None) -> QPixmap | None:
    """Returns a stand-in for the system acrylic behind rect: blurred, saturated and tinted.

    The result is STAND_IN_SCALE times smaller than rect; draw it scaled to rect, smoothly.

    Args:
        rect: The area, in global coordinates.
        saturation: Factor applied to the colour saturation of the blurred snapshot.
        tint: Colour painted over it, if any.

    Returns:
        The pixmap, or None if the screen could not be grabbed.
    """
    pad = BLUR_RADIUS * 2  # The margin around rect grabbed for the blur.
    pm = grab_screen(rect.adjusted(-pad, -pad, pad, pad))
    if pm is None:
        return None
    dpr = pm.devicePixelRatio()
    small = pm.toImage().scaled(max(1, pm.width() // STAND_IN_SCALE), max(1, pm.height() // STAND_IN_SCALE),
                                Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    img = blur(QPixmap.fromImage(small), BLUR_RADIUS * dpr / STAND_IN_SCALE).toImage()
    img = img.convertToFormat(QImage.Format_RGB32)
    data = bytearray(img.constBits())
    for i in range(0, len(data), 4):  # Bytes are blue, green, red, unused.
        b, g, r = data[i], data[i + 1], data[i + 2]
        luma = 0.0722 * b + 0.7152 * g + 0.2126 * r
        data[i] = max(0, min(255, round(luma + (b - luma) * saturation)))
        data[i + 1] = max(0, min(255, round(luma + (g - luma) * saturation)))
        data[i + 2] = max(0, min(255, round(luma + (r - luma) * saturation)))
    img = QImage(bytes(data), img.width(), img.height(), img.bytesPerLine(), QImage.Format_RGB32).copy()
    if tint is not None:
        p = QPainter(img)
        p.fillRect(img.rect(), tint)
        p.end()
    margin = round(pad * dpr / STAND_IN_SCALE)
    return QPixmap.fromImage(img.copy(margin, margin, img.width() - 2 * margin, img.height() - 2 * margin))


# --- Appearing ---------------------------------------------------------------
def pop_in(w: QWidget, dy: int = 6, duration: int = POP_IN_MS, on_done=None) -> None:
    """Fades a top-level window in while it glides dy pixels into place.

    Intended to be called from the window's showEvent.
    """
    stop(w)
    end = w.pos()

    def step(v: float) -> None:
        w.setWindowOpacity(v)
        w.move(end + QPoint(0, round(dy * (1.0 - v))))

    tween = Tween(w, duration, step, on_done)
    step(0.0)
    w._pop_tween = tween
    tween.start_after_first_paint(w)


def stop(w: QWidget) -> None:
    """Drops a pop_in still running on w, e.g. when it closes mid-animation."""
    tween = getattr(w, "_pop_tween", None)
    w._pop_tween = None
    if tween is not None:
        tween.stop()


def expand_in(w: QWidget, duration: int = ITEM_IN_MS, on_done=None) -> None:
    """Grows a just-inserted layout widget from zero to its natural height while it fades in."""
    effect = QGraphicsOpacityEffect(w)
    w.setGraphicsEffect(effect)

    def step(v: float) -> None:
        w.setMaximumHeight(round(v * w.sizeHint().height()))
        effect.setOpacity(v)

    def done() -> None:
        w.setMaximumHeight(QWIDGETSIZE_MAX)
        w.setGraphicsEffect(None)
        if on_done is not None:
            on_done()

    step(0.0)
    _run_item_tween(w, Tween(w, duration, step, done))


def ease_height(w: QWidget, start: int, duration: int = ITEM_IN_MS) -> None:
    """Eases a layout widget from height ``start`` to its natural height, after its content changed."""

    def step(v: float) -> None:
        w.setFixedHeight(round(start + (w.sizeHint().height() - start) * v))

    def done() -> None:
        w.setMinimumHeight(0)
        w.setMaximumHeight(QWIDGETSIZE_MAX)

    step(0.0)
    _run_item_tween(w, Tween(w, duration, step, done))


def _run_item_tween(w: QWidget, tween: Tween) -> None:
    """Runs one row animation at a time: a row removed while still expanding switches over."""
    old = getattr(w, "_item_tween", None)
    if old is not None:
        old.stop()
    w._item_tween = tween
    tween.start()


def fold(w: QWidget, visible: bool, duration: int = ITEM_IN_MS) -> None:
    """Shows or hides a layout widget by animating its height and opacity.

    The widget stays alive. The change is instant while the window is not on screen yet.
    """
    if getattr(w, "_fold_target", not w.isHidden()) == visible:
        return
    w._fold_target = visible
    if not w.window().isVisible():
        w.setVisible(visible)
        return
    start_h = 0 if w.isHidden() else w.height()
    effect = w.graphicsEffect()
    if not isinstance(effect, QGraphicsOpacityEffect):  # Reuses one left by an interrupted fold.
        effect = QGraphicsOpacityEffect(w)
        effect.setOpacity(0.0 if w.isHidden() else 1.0)
        w.setGraphicsEffect(effect)
    start_opacity = effect.opacity()
    w.show()

    def step(v: float) -> None:
        end_h = w.sizeHint().height() if visible else 0
        w.setMaximumHeight(round(start_h + (end_h - start_h) * v))
        effect.setOpacity(start_opacity + ((1.0 if visible else 0.0) - start_opacity) * v)

    def done() -> None:
        w.setGraphicsEffect(None)
        w.setMaximumHeight(QWIDGETSIZE_MAX)
        w.setVisible(visible)

    step(0.0)
    _run_item_tween(w, Tween(w, duration, step, done))


def _retire(w: QWidget) -> QGraphicsOpacityEffect:
    """Makes a widget that is about to be removed inert and returns an opacity effect set on it."""
    w.blockSignals(True)
    w.setAttribute(Qt.WA_TransparentForMouseEvents)
    if w.focusWidget() is not None:
        w.focusWidget().clearFocus()
    effect = QGraphicsOpacityEffect(w)
    w.setGraphicsEffect(effect)
    return effect


def collapse_out(w: QWidget, duration: int = ITEM_OUT_MS) -> None:
    """Fades a layout widget out while its height shrinks to zero, then deletes it.

    The widget is inert meanwhile; callers drop it from their own bookkeeping at once.
    """
    h = w.height()
    effect = _retire(w)

    def step(v: float) -> None:
        w.setMaximumHeight(round(h * (1.0 - v)))
        effect.setOpacity(1.0 - v)

    _run_item_tween(w, Tween(w, duration, step, w.deleteLater))


class ShiftFade(QGraphicsEffect):
    """Draws its widget shifted and faded, e.g. a button rising into place as it fades in.

    Children with an effect of their own are left out, as with any widget effect.

    Attributes:
        dx: The horizontal shift in px.
        dy: The vertical shift in px.
    """

    def __init__(self, parent: QWidget):
        """Creates the effect, neither shifted nor faded.

        Args:
            parent: The widget the effect is set on.
        """
        super().__init__(parent)
        self.dx, self.dy, self._opacity = 0.0, 0.0, 1.0

    def opacity(self) -> float:
        """Returns the opacity, 0..1 (as QGraphicsOpacityEffect.opacity())."""
        return self._opacity

    def set(self, opacity: float, dx: float = 0.0, dy: float = 0.0) -> None:
        """Sets the opacity and shift, and repaints."""
        self._opacity, self.dx, self.dy = opacity, dx, dy
        self.update()

    @override
    def boundingRectFor(self, rect: QRectF) -> QRectF:
        return rect.adjusted(min(0.0, self.dx), min(0.0, self.dy), max(0.0, self.dx), max(0.0, self.dy))

    @override
    def draw(self, p: QPainter) -> None:
        # drawSource() would ignore the painter's offset and opacity for a widget, so the widget's
        # pixmap is drawn instead (as QGraphicsOpacityEffect does).
        if self._opacity <= 0.0:
            return
        pm = self.sourcePixmap(Qt.LogicalCoordinates, mode=QGraphicsEffect.NoPad)
        at = self.sourceBoundingRect(Qt.LogicalCoordinates).topLeft()
        p.save()
        p.setOpacity(self._opacity)
        p.drawPixmap(at + QPointF(self.dx, self.dy), pm)
        p.restore()


def fade_out(w: QWidget, duration: int = ITEM_DELETE_MS) -> None:
    """Fades a layout widget away while the widgets below glide up over it, then deletes it.

    Its height closes from the bottom, so the rows below seem to slide up and cover it. The
    widget is inert meanwhile; callers drop it from their own bookkeeping at once.

    Args:
        w: The widget to remove.
        duration: Length of the animation in milliseconds.
    """
    h = w.height()
    effect = _retire(w)
    fade, close = QEasingCurve(QEasingCurve.OutCubic), QEasingCurve(QEasingCurve.InOutCubic)

    def step(v: float) -> None:
        effect.setOpacity(1.0 - fade.valueForProgress(v))
        w.setMaximumHeight(round(h * (1.0 - close.valueForProgress(v))))

    _run_item_tween(w, Tween(w, duration, step, w.deleteLater, easing=QEasingCurve.Linear))


class BackdropFade:
    """Blurred, tinted snapshot standing in for a window's acrylic while it fades in.

    Create it before the window is on screen, paint() it under the window's content, and call
    hand_over() once the window is opaque again to cross-fade into the live acrylic.

    Attributes:
        w: The window the backdrop belongs to.
        pixmap: The blurred snapshot, or None once handed over (or if the grab failed).
        alpha: Current opacity of the snapshot, 0..1.
    """

    def __init__(self, w: QWidget, tint: QColor, saturation: float):
        """Grabs and blurs the desktop behind a window that is about to show.

        Args:
            w: The window, not shown yet.
            tint: The colour laid over the snapshot.
            saturation: The factor applied to the snapshot's colour saturation.
        """
        self.w = w
        self.pixmap = acrylic_stand_in(w.geometry(), saturation, tint)
        self.alpha = 1.0

    def hand_over(self) -> None:
        """Fades the snapshot out over the live acrylic, then releases it."""
        if self.pixmap is not None:
            Tween(self.w, HANDOVER_MS, self._set_alpha, self._done, QEasingCurve.InOutQuad).start()

    def _set_alpha(self, v: float) -> None:
        self.alpha = 1.0 - v
        self.w.update()

    def _done(self) -> None:
        self.pixmap = None
        self.w.update()

    def paint(self, p: QPainter, clip: QPainterPath) -> None:
        """Draws the snapshot at its current opacity, clipped to the window's shape."""
        if self.pixmap is None:
            return
        p.save()
        p.setClipPath(clip)
        p.setOpacity(self.alpha)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.drawPixmap(self.w.rect(), self.pixmap)
        p.restore()


# --- Disappearing ------------------------------------------------------------
class Ghost(QWidget):
    """Snapshot of a just-hidden window that shrinks slightly and fades away.

    Ghost windows are pooled and stay shown (fully transparent and click-through) between uses:
    a freshly created window only paints after its first expose, which would leave a blank frame
    between the real window hiding and its ghost appearing.
    """

    _idle: list[Ghost] = []
    _busy: set[Ghost] = set()

    def __init__(self):
        """Builds a transparent, click-through ghost window."""
        super().__init__(
            None,
            Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.NoDropShadowWindowHint
            | Qt.WindowDoesNotAcceptFocus | Qt.WindowTransparentForInput,
        )
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self._pm: QPixmap | None = None
        self._radius, self._opacity, self._t = 0.0, 1.0, 0.0
        self._shrink = 0.04  # Scale lost by the end of the fade.
        self._tween = Tween(self, POP_OUT_MS, self._step, self._release)
        self.setGeometry(0, 0, 1, 1)
        self.show()

    @classmethod
    def prewarm(cls, count: int = 1) -> None:
        """Creates idle ghosts up front, since a new window only paints after its first expose."""
        while len(cls._idle) < count:
            cls._idle.append(cls())

    @classmethod
    def play(cls, pixmap: QPixmap, geometry: QRect, radius: float, duration: int, opacity: float = 1.0,
             shrink: float = 0.04, under: bool = False) -> None:
        """Shows pixmap at geometry and fades it out, using a pooled ghost window.

        Args:
            pixmap: The snapshot to show.
            geometry: Where to show it, in global coordinates.
            radius: Corner radius the snapshot is clipped to.
            duration: Length of the fade in milliseconds.
            opacity: Starting opacity.
            shrink: Fraction of the size lost by the end of the fade.
            under: Whether it fades under the ghosts still fading, as a window closed from its own
                menu does under the menu's.
        """
        ghost = cls._idle.pop() if cls._idle else cls()
        cls._busy.add(ghost)
        ghost._pm, ghost._radius, ghost._opacity, ghost._t, ghost._shrink = pixmap, radius, opacity, 0.0, shrink
        ghost.setGeometry(geometry)
        ghost.raise_()
        if under:
            for other in cls._busy - {ghost}:
                other.raise_()
        ghost.repaint()  # Synchronous, so it is on screen before the real window disappears.
        ghost._tween.duration = duration
        ghost._tween.start()

    @classmethod
    def from_screen(cls, w: QWidget, radius: float, duration: int = NOTE_OUT_MS, shrink: float = 0.04) -> None:
        """Plays a ghost of what is on screen over w, keeping the live acrylic look.

        Must be called before hiding w.
        """
        pm = grab_screen(w.geometry())
        if pm is not None:
            cls.play(pm, w.geometry(), radius, duration, shrink=shrink)

    @classmethod
    def from_render(cls, w: QWidget, radius: float, duration: int = POP_OUT_MS) -> None:
        """Plays a ghost from the widget's own rendering, with no system backdrop involved."""
        cls.play(w.grab(), w.geometry(), radius, duration, w.windowOpacity())

    def _release(self) -> None:
        """Clears the ghost and returns it to the idle pool."""
        self._pm = None
        self.repaint()  # Transparent again.
        self.setGeometry(self.x(), self.y(), 1, 1)
        Ghost._busy.discard(self)
        Ghost._idle.append(self)

    def _step(self, t: float) -> None:
        self._t = t
        self.update()

    @override
    def paintEvent(self, _):
        if self._pm is None:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.setOpacity(self._opacity * (1.0 - self._t))
        scale = 1.0 - self._shrink * self._t
        rect = QRectF(self.rect())
        p.translate(rect.center())
        p.scale(scale, scale)
        p.translate(-rect.center())
        path = QPainterPath()
        path.addRoundedRect(rect, self._radius, self._radius)
        p.setClipPath(path)
        p.drawPixmap(rect, self._pm, QRectF(self._pm.rect()))


def crossfade(windows: list[tuple[QWidget, float]], apply, duration: int = CROSSFADE_MS) -> None:
    """Changes how windows look with a cross-fade.

    Each visible window is covered by a snapshot of its current look, apply() restyles the
    windows underneath, and the snapshots fade out. Ghosts must have been exposed once to paint on
    their first frame, so missing ones are created first and the switch waits a moment for them.

    Args:
        windows: Pairs of a window and its corner radius.
        apply: Callable that restyles the windows.
        duration: Length of the fade in milliseconds.
    """
    visible = [(w, radius) for w, radius in windows if w.isVisible()]
    missing = len(visible) - len(Ghost._idle)
    for _ in range(max(0, missing)):
        Ghost._idle.append(Ghost())

    def go() -> None:
        for w, radius in visible:
            Ghost.from_screen(w, radius, duration, shrink=0.0)
        apply()

    if missing > 0:
        QTimer.singleShot(40, go)
    else:
        go()


# --- Hover -------------------------------------------------------------------
class HoverFx(QObject):
    """Animated hover background for buttons; style sheets can only switch it instantly.

    A single shared event filter: on Enter/Leave it eases a per-button level 0..1, and on each
    Paint it draws a rounded background at that level *before* the button paints its icon or text
    over it. Buttons opt out with the dynamic property hoverFx=False and choose a corner radius
    with hoverRadius (CONTROL_RADIUS by default). With hoverFill=False the level still eases but no
    background is drawn, for buttons that show hover themselves.

    Attributes:
        color: Full-strength hover colour (theme.hover); set by the windows on theme changes.
        IN_MS: Fade-in duration in milliseconds.
        OUT_MS: Fade-out duration in milliseconds.
    """

    color = QColor(0, 0, 0, 15)
    IN_MS, OUT_MS = 120, 180
    _instance: HoverFx | None = None

    @classmethod
    def attach(cls, root: QWidget) -> None:
        """Animates every button inside root, and root itself if it is one."""
        if cls._instance is None:
            cls._instance = cls()
        fx = cls._instance
        for button in [root, *root.findChildren(QAbstractButton)]:
            if (isinstance(button, QAbstractButton) and button.property("hoverFx") is not False
                    and not hasattr(button, "_hover_level")):
                button._hover_level = 0.0
                button._hover_tween = None
                button.installEventFilter(fx)

    def eventFilter(self, obj, ev):
        """Eases the hover level on Enter/Leave and paints the background before the button."""
        kind = ev.type()
        if kind == QEvent.Enter:
            self._to(obj, 1.0, self.IN_MS)
        elif kind == QEvent.Leave:
            self._to(obj, 0.0, self.OUT_MS)
        elif (kind == QEvent.Paint and obj._hover_level > 0.0 and obj.isEnabled()
              and obj.property("hoverFill") is not False):
            color = QColor(self.color)
            color.setAlphaF(color.alphaF() * obj._hover_level)
            radius = obj.property("hoverRadius")
            radius = CONTROL_RADIUS if radius is None else radius
            p = QPainter(obj)
            p.setRenderHint(QPainter.Antialiasing)
            p.setPen(Qt.NoPen)
            p.setBrush(color)
            p.drawRoundedRect(QRectF(obj.rect()), radius, radius)
            p.end()
        return False

    @staticmethod
    def recheck(window: QWidget) -> None:
        """Updates hover in window after its content moved under a still cursor.

        Sends a mouse move at the cursor's position. Skipped until the cursor has entered the
        window, while a button is held, and while another window covers the cursor.
        """
        handle = window.windowHandle()
        pos = QCursor.pos()
        if (handle is None or not window.isVisible() or not window.underMouse()
                or QGuiApplication.mouseButtons() != Qt.NoButton):
            return
        target = QApplication.widgetAt(pos)
        if target is None or target.window() is not window:
            return
        local = QPointF(handle.mapFromGlobal(pos))
        move = QMouseEvent(QEvent.MouseMove, local, QPointF(pos), Qt.NoButton, Qt.NoButton, Qt.NoModifier)
        QApplication.sendEvent(handle, move)

    @staticmethod
    def _to(b: QAbstractButton, target: float, duration: int) -> None:
        """Eases b's hover level from its current value to target."""
        if b._hover_tween is not None:
            b._hover_tween.stop()
        b._hover_tween = ease_attr(b, "_hover_level", target, duration)

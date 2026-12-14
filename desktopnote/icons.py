"""Minimal line icons, drawn as inline SVG and recoloured on demand."""
from __future__ import annotations

import base64
import math
import struct
from functools import lru_cache

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QCursor, QGuiApplication, QIcon, QPainter, QPen, QPixmap
from PySide6.QtSvg import QSvgRenderer

# --- SVG sources -------------------------------------------------------------


def _stroke(width: float = 1.8) -> str:
    """Returns the SVG attributes of a rounded line of the given width in colour "{c}"."""
    return f'fill="none" stroke="{{c}}" stroke-width="{width}" stroke-linecap="round" stroke-linejoin="round"'


_STROKE = _stroke()

# SVG bodies on a 24 x 24 view box; "{c}" is replaced with the requested colour.
_PATHS: dict[str, str] = {
    "plus": f'<path {_STROKE} d="M12 5v14M5 12h14"/>',
    "text": f'<path {_STROKE} d="M5 6h14M5 10.5h14M5 15h9M5 19.5h6"/>',
    "checklist": (
        f'<path {_STROKE} d="M4 6.5l1.6 1.6L8.5 5M4 13.5l1.6 1.6 2.9-3.1M11.5 7h8.5M11.5 14h8.5"/>'
        f'<circle cx="6" cy="19.5" r="1.4" fill="{{c}}"/><path {_STROKE} d="M11.5 19.5h8.5"/>'
    ),
    "bell": (
        f'<path {_STROKE} d="M6 16.5V11a6 6 0 0 1 12 0v5.5l1.5 1.8h-15z"/>'
        f'<path {_STROKE} d="M10 20.5a2.2 2.2 0 0 0 4 0"/>'
    ),
    "clock": f'<circle {_STROKE} cx="12" cy="12" r="8.5"/><path {_STROKE} d="M12 7.5V12l3 2"/>',
    "warning": (  # The exclamation mark is cut out of the triangle.
        '<path fill="{c}" fill-rule="evenodd" d="M10.3 3.9a2 2 0 0 1 3.4 0l8 13.8A2 2 0 0 1 20 20.7H4a2 2 0 0 1-1.7-3z'
        'M11 9a1 1 0 0 1 2 0v4.6a1 1 0 0 1-2 0z'
        'M10.8 17a1.2 1.2 0 1 0 2.4 0a1.2 1.2 0 1 0-2.4 0z"/>'
    ),
    "pencil": (
        f'<path {_STROKE} d="M15.5 4.5l4 4L9 19l-5 1 1-5z"/><path {_STROKE} d="M13.5 6.5l4 4"/>'
    ),
    "ellipsis": (
        '<circle cx="5.5" cy="12" r="1.7" fill="{c}"/><circle cx="12" cy="12" r="1.7" fill="{c}"/>'
        '<circle cx="18.5" cy="12" r="1.7" fill="{c}"/>'
    ),
    "trash": (
        f'<path {_STROKE} d="M4.5 6.5h15M9.5 6.5V4.8c0-.7.5-1.3 1.3-1.3h2.4c.8 0 1.3.6 1.3 1.3v1.7'
        f'M6.5 6.5l.9 12.3c.1 1 .9 1.7 1.9 1.7h5.4c1 0 1.8-.7 1.9-1.7l.9-12.3M10 10.5v6M14 10.5v6"/>'
    ),
    "pin": (
        f'<path {_STROKE} d="M9 3.5h6l-1 5.5 3.5 3.5v1.5h-11v-1.5L10 9z"/><path {_STROKE} d="M12 14v6.5"/>'
    ),
    "calendar": (
        f'<rect {_STROKE} x="3.5" y="5" width="17" height="15.5" rx="3"/>'
        f'<path {_STROKE} d="M3.5 10h17M8 3v4M16 3v4"/>'
    ),
    "note": (
        f'<rect {_STROKE} x="4" y="3.5" width="16" height="17" rx="3.5"/>'
        f'<path {_STROKE} d="M8 9h8M8 13h8M8 17h5"/>'
    ),
    "notes": (
        f'<rect {_STROKE} x="7" y="6.5" width="13" height="14" rx="3"/>'
        f'<path {_STROKE} d="M4 15.5V6a2.5 2.5 0 0 1 2.5-2.5h9M10.5 11.5h6M10.5 15.5h4"/>'
    ),
    "search": f'<circle {_STROKE} cx="10.5" cy="10.5" r="6"/><path {_STROKE} d="M15 15l5 5"/>',
    # Markdown formatting in an item panel.
    "bold": f'<path {_stroke(2.4)} d="M8 5h4.75a3.5 3.5 0 0 1 0 7H8zM8 12h5.5a3.5 3.5 0 0 1 0 7H8z"/>',
    "italic": f'<path {_STROKE} d="M10.5 5h7M6.5 19h7M14 5l-4 14"/>',
    "strike": (
        f'<path {_STROKE} d="M16.5 7.6C15.8 6 14.2 5 12 5 9.5 5 7.6 6.3 7.6 8.4c0 1.4.9 2.3 2.4 2.9'
        f'M5 12.5h14M7.6 16.4C8.3 18 9.9 19 12.2 19c2.6 0 4.4-1.3 4.4-3.4 0-.6-.1-1.1-.4-1.5"/>'
    ),
    "list": (
        '<circle fill="{c}" cx="5.5" cy="7" r="1.3"/><circle fill="{c}" cx="5.5" cy="12" r="1.3"/>'
        '<circle fill="{c}" cx="5.5" cy="17" r="1.3"/>'
        f'<path {_STROKE} d="M9.5 7h10M9.5 12h10M9.5 17h10"/>'
    ),
    "code": f'<path {_STROKE} d="M8.5 7.5 4 12l4.5 4.5M15.5 7.5 20 12l-4.5 4.5M13.4 5.5l-2.8 13"/>',
    "image": (
        f'<rect {_STROKE} x="3.5" y="4.5" width="17" height="15" rx="3"/><circle {_STROKE} cx="9" cy="9.5" r="1.6"/>'
        f'<path {_STROKE} d="M4 17.5l5-4.5 3.5 3 3-2.5 4.5 4"/>'
    ),
    "link": (
        f'<path {_STROKE} d="M10.2 13.8a3.9 3.9 0 0 0 5.5 0l3-3a3.9 3.9 0 0 0-5.5-5.5l-1.2 1.2'
        f'M13.8 10.2a3.9 3.9 0 0 0-5.5 0l-3 3a3.9 3.9 0 0 0 5.5 5.5l1.2-1.2"/>'
    ),
    # An item in its own panel, and merging it back: the same box, the arrow leaving or entering.
    "panel_open": (
        f'<path {_STROKE} d="M10.5 5.5H7A2.5 2.5 0 0 0 4.5 8v9A2.5 2.5 0 0 0 7 19.5h9a2.5 2.5 0 0 0 2.5-2.5v-3.5"/>'
        f'<path {_STROKE} d="M14 4.5h5.5V10M19.5 4.5L11.5 12.5"/>'
    ),
    "panel_merge": (
        f'<path {_STROKE} d="M10.5 5.5H7A2.5 2.5 0 0 0 4.5 8v9A2.5 2.5 0 0 0 7 19.5h9a2.5 2.5 0 0 0 2.5-2.5v-3.5"/>'
        f'<path {_STROKE} d="M11.5 7v5.5H17M19.5 4.5L11.5 12.5"/>'
    ),
    "settings": (
        f'<path {_STROKE} d="M4 7.5h8.5M16.5 7.5H20M4 16.5h3.5M11.5 16.5H20"/>'
        f'<circle {_STROKE} cx="14.5" cy="7.5" r="2"/><circle {_STROKE} cx="9.5" cy="16.5" r="2"/>'
    ),
    "power": f'<path {_STROKE} d="M12 3.5v8M7.2 6.3a7.5 7.5 0 1 0 9.6 0"/>',
    "folder": (
        f'<path {_STROKE} d="M3.5 7.5a2 2 0 0 1 2-2h3.7l2 2h7.3a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2h-13'
        f'a2 2 0 0 1-2-2z"/>'
    ),
    "chevron_left": f'<path {_stroke(2)} d="M14.5 6L8.5 12l6 6"/>',
    "chevron_right": f'<path {_stroke(2)} d="M9.5 6l6 6-6 6"/>',
    "chevron_up": f'<path {_stroke(2.2)} d="M6.5 14.5L12 9l5.5 5.5"/>',
    "chevron_down": f'<path {_stroke(2.2)} d="M6.5 9.5L12 15l5.5-5.5"/>',
    "info": (
        f'<circle {_STROKE} cx="12" cy="12" r="8.5"/><path {_STROKE} d="M12 11v5.5"/>'
        '<circle cx="12" cy="7.8" r="1.15" fill="{c}"/>'
    ),
    "xmark": f'<path {_STROKE} d="M7 7l10 10M17 7L7 17"/>',
    "save": (
        f'<path {_STROKE} d="M12 4v11M7.5 10.5 12 15l4.5-4.5'
        f'M4.5 15v2.5a2.5 2.5 0 0 0 2.5 2.5h10a2.5 2.5 0 0 0 2.5-2.5V15"/>'
    ),
    "cut": (
        f'<circle {_STROKE} cx="6.5" cy="17.5" r="2.6"/><circle {_STROKE} cx="17.5" cy="17.5" r="2.6"/>'
        f'<path {_STROKE} d="M8.4 15.6L17.5 4M15.6 15.6L6.5 4"/>'
    ),
    # Half a pixel lower: the back sheet's ink pulls the measured centre up (tools/align_audit.py).
    "copy": (
        f'<g transform="translate(0 0.5)"><rect {_STROKE} x="8.5" y="8.5" width="11.5" height="12" rx="2.5"/>'
        f'<path {_STROKE} d="M15.5 5.5a2 2 0 0 0-2-2H6.5a2.5 2.5 0 0 0-2.5 2.5v7.5a2 2 0 0 0 2 2"/></g>'
    ),
    "paste": (
        f'<path {_STROKE} d="M9 5H7.5A2.5 2.5 0 0 0 5 7.5v11A2.5 2.5 0 0 0 7.5 21h9a2.5 2.5 0 0 0 2.5-2.5v-11'
        f'A2.5 2.5 0 0 0 16.5 5H15"/><rect {_STROKE} x="9" y="3" width="6" height="4" rx="1.3"/>'
    ),
    "select_all": (
        f'<rect {_STROKE} x="4" y="4" width="16" height="16" rx="3.5" stroke-dasharray="2.6 3"/>'
        f'<path {_STROKE} d="M8.5 10h7M8.5 14h4.5"/>'
    ),
    "quit": (
        f'<path {_STROKE} d="M13.5 4.5h-7a2 2 0 0 0-2 2v11a2 2 0 0 0 2 2h7M10.5 12h9M16.5 8.5L20 12l-3.5 3.5"/>'
    ),
    "checkbox_off": f'<circle {_stroke(1.6)} cx="12" cy="12" r="8.5"/>',
    "checkbox_on": (
        '<circle cx="12" cy="12" r="9.3" fill="{c}"/>'
        '<path fill="none" stroke="#fff" stroke-width="2.2" stroke-linecap="round" '
        'stroke-linejoin="round" d="M7.8 12.3l2.8 2.8 5.6-5.8"/>'
    ),
    # Pastel tile lit from the upper left (gradient axis 20 degrees off vertical), pink to purple,
    # with violet lines. It ignores the requested colour.
    "app": (
        '<defs><linearGradient id="g" x1="0.318" y1="0" x2="0.682" y2="1">'
        '<stop offset="0" stop-color="#FFB3DA"/><stop offset="1" stop-color="#9C8CFF"/></linearGradient></defs>'
        '<rect x="2" y="2" width="20" height="20" rx="5.5" fill="url(#g)"/>'
        '<path fill="none" stroke="#4A2C96" stroke-opacity="0.9" stroke-width="1.6" stroke-linecap="round" '
        'd="M7 9h10M7 12.5h10M7 16h6"/>'
    ),
}


def svg(name: str, color: str) -> bytes:
    """Returns the complete SVG document of an icon drawn in the given colour."""
    body = _PATHS[name].replace("{c}", color)
    return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">{body}</svg>'.encode()


# --- Rendering ---------------------------------------------------------------

# Menu rows centre their icon box on the line box, which sits a little above the text's visual
# midline (cap middle for Latin, character middle for CJK): measured 1-1.5 px in both languages,
# so menu icons are drawn this much lower inside their box.
MENU_ICON_DY = 1
MENU_ICON = 16  # Size of menu icons in logical pixels.


def render_dpr() -> float:
    """Returns the pixel density to render icons at.

    This is the density of the sharpest connected screen, rounded up to whole steps and at
    least 2, so icons stay crisp at 250-300 % scaling and on mixed-DPI setups.
    """
    screens = QGuiApplication.screens() if QGuiApplication.instance() is not None else []
    return float(max([2, *(math.ceil(screen.devicePixelRatio()) for screen in screens)]))


def pixmap(name: str, color: str, size: int = 18, dpr: float | None = None, dy: float = 0.0) -> QPixmap:
    """Returns an icon rendered as a (cached) pixmap.

    Args:
        name: Key of the icon in _PATHS.
        color: Colour the icon is drawn in.
        size: Edge length in logical pixels.
        dpr: Device pixel ratio to render at; defaults to render_dpr().
        dy: Logical pixels the drawing is shifted down inside the pixmap.
    """
    return _pixmap(name, color, size, dpr or render_dpr(), dy)


@lru_cache(maxsize=64)
def renderer(name: str, color: str) -> QSvgRenderer:
    """Returns a (cached) renderer of an icon in the given colour, to draw it straight onto a widget."""
    return QSvgRenderer(QByteArray(svg(name, color)))


@lru_cache(maxsize=256)
def _pixmap(name: str, color: str, size: int, dpr: float, dy: float) -> QPixmap:
    renderer = QSvgRenderer(QByteArray(svg(name, color)))
    pm = QPixmap(int(size * dpr), int(size * dpr))
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    renderer.render(p, QRectF(0, dy * dpr, pm.width(), pm.height()))
    p.end()
    pm.setDevicePixelRatio(dpr)
    return pm


@lru_cache(maxsize=64)
def ink_box(name: str, size: int) -> tuple[float, float, float, float]:
    """Returns an icon's ink as (left, top, right, bottom) in logical px, possibly fractional."""
    img = pixmap(name, "#000000", size).toImage()
    dpr = img.devicePixelRatio() or 1.0
    xs, ys = [], []
    for y in range(img.height()):
        for x in range(img.width()):
            if img.pixelColor(x, y).alpha() > 64:
                xs.append(x)
                ys.append(y)
    if not xs:
        return 0.0, 0.0, float(size), float(size)
    return min(xs) / dpr, min(ys) / dpr, (max(xs) + 1) / dpr, (max(ys) + 1) / dpr


def icon(name: str, color: str, size: int = 18, dy: float = 0.0) -> QIcon:
    """Returns an icon as a QIcon of the given logical size, its drawing shifted down by dy px."""
    qicon = QIcon()
    qicon.addPixmap(pixmap(name, color, size, dy=dy))
    return qicon


def menu_icon(name: str, color: str, disabled_color: str | None = None) -> QIcon:
    """Returns an icon for a menu row, sitting on the row text's midline.

    Args:
        name: Key of the icon in _PATHS.
        color: Colour of the icon.
        disabled_color: Colour of the icon while its row is disabled; None for Qt's default.
    """
    qicon = QIcon()
    qicon.addPixmap(pixmap(name, color, MENU_ICON, dy=MENU_ICON_DY))
    if disabled_color is not None:
        qicon.addPixmap(pixmap(name, disabled_color, MENU_ICON, dy=MENU_ICON_DY), QIcon.Disabled)
    return qicon


def inline_img(name: str, color: str, size: int = 16, lift: float = 0.0, dpr: float | None = None) -> str:
    """Returns an <img> tag embedding the icon, for use inside rich-text labels.

    Args:
        name: Key of the icon in _PATHS.
        color: Colour the icon is drawn in.
        size: Edge length in logical pixels.
        lift: Logical pixels (in half steps) the glyph is raised above where
            vertical-align: middle would put it.
        dpr: Pixel density of the label's screen; defaults to render_dpr(). Pass it: a label
            scales the image without smoothing, so only an image made for its screen stays true.
    """
    return _inline_img(name, color, size, lift, dpr or render_dpr())


@lru_cache(maxsize=32)
def _inline_img(name: str, color: str, size: int, lift: float, dpr: float) -> str:
    # Transparent rows below the glyph: middle-aligned, the glyph then rises by lift.
    pad = round(2 * lift * dpr)
    img = QPixmap(round(size * dpr), round(size * dpr) + pad)
    img.setDevicePixelRatio(dpr)
    img.fill(Qt.transparent)
    p = QPainter(img)
    p.drawPixmap(0, 0, pixmap(name, color, size, dpr))
    p.end()
    buffer = QBuffer()
    buffer.open(QIODevice.WriteOnly)
    img.toImage().save(buffer, "PNG")
    data = base64.b64encode(bytes(buffer.data())).decode()
    # The image's exact size in logical pixels, so the label draws it 1:1: scaled, even by 19 to
    # 18.75 device pixels, it loses whole rows and columns of the glyph.
    width, height = img.width() / dpr, img.height() / dpr
    return (f'<img src="data:image/png;base64,{data}" width="{width:.4g}" height="{height:.4g}" '
            'style="vertical-align: middle">')


def dot(fill: str | None, ring: str, size: int = MENU_ICON) -> QIcon:
    """Returns a note's tag as a menu icon: a filled dot, or a quiet ring when untagged.

    Args:
        fill: Tag colour, or None for an untagged note.
        ring: Colour of the ring drawn for an untagged note.
        size: Edge length of the icon in logical pixels; the dot is half of it.
    """
    return _dot(fill, ring, size, render_dpr())


@lru_cache(maxsize=32)
def _dot(fill: str | None, ring: str, size: int, dpr: float) -> QIcon:
    pm = QPixmap(int(size * dpr), int(size * dpr))
    pm.fill(Qt.transparent)
    pm.setDevicePixelRatio(dpr)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    rect = QRectF(0, MENU_ICON_DY, size, size).adjusted(size * 0.25, size * 0.25, -size * 0.25, -size * 0.25)
    if fill is None:
        p.setPen(QPen(QColor(ring), 1.5))
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(rect.adjusted(0.75, 0.75, -0.75, -0.75))
    else:
        p.setPen(QPen(QColor(0, 0, 0, 30), 1))  # Keeps pale tag colours visible.
        p.setBrush(QColor(fill))
        p.drawEllipse(rect)
    p.end()
    qicon = QIcon()
    qicon.addPixmap(pm)
    return qicon


ICO_SIZES = (16, 20, 24, 32, 40, 48, 64, 256)  # Sizes Windows uses for icons.


def app_ico() -> bytes:
    """Returns the app icon as a multi-size .ico file with PNG-compressed images."""
    images = []
    for size in ICO_SIZES:
        buffer = QBuffer()
        buffer.open(QIODevice.WriteOnly)
        pixmap("app", "#000000", size, 1.0).save(buffer, "PNG")
        images.append((size, bytes(buffer.data())))
    header = struct.pack("<HHH", 0, 1, len(images))
    offset = len(header) + 16 * len(images)
    entries, data = b"", b""
    for size, png in images:
        side = size if size < 256 else 0  # 0 stands for 256 in the ICO format.
        entries += struct.pack("<BBBBHHII", side, side, 0, 0, 1, 32, len(png), offset + len(data))
        data += png
    return header + entries + data


def app_icon() -> QIcon:
    """Returns the application icon with pixmaps for the common Windows icon sizes."""
    qicon = QIcon()
    for size in (16, 24, 32, 48, 64, 128, 256):
        qicon.addPixmap(pixmap("app", "#000", size, 1.0))
    return qicon


ICON_SIZE = QSize(18, 18)  # Icon size of a note's tool buttons.

# The zoom cursor: the search icon's lens with a plus, black on a white outline as Windows draws
# its own cursors, so it shows on dark and light pictures. 24 logical px, near a system cursor.
_ZOOM = '<path {s} d="M15 15l5.5 5.5M10.5 7.5v6M7.5 10.5h6"/><circle {s} cx="10.5" cy="10.5" r="6.5"/>'
_ZOOM_SVG = "".join((
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">',
    _ZOOM.replace("{s}", _stroke(4.2).replace("{c}", "#ffffff")),
    _ZOOM.replace("{s}", _stroke(1.8).replace("{c}", "#000000")),
    "</svg>",
))
ZOOM_CURSOR_SIZE = 24


@lru_cache(maxsize=1)
def zoom_cursor() -> QCursor:
    """Returns the cursor shown over a picture that a click enlarges, its hotspot in the lens."""
    dpr = render_dpr()
    pm = QPixmap(int(ZOOM_CURSOR_SIZE * dpr), int(ZOOM_CURSOR_SIZE * dpr))
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    QSvgRenderer(QByteArray(_ZOOM_SVG.encode())).render(p, QRectF(0, 0, pm.width(), pm.height()))
    p.end()
    pm.setDevicePixelRatio(dpr)
    return QCursor(pm, 10, 10)  # The lens centre, at (10.5, 10.5) of 24.

"""Images in item text: stored as files in the data folder, loaded and scaled for display.

An item refers to an image with a Markdown line such as ``![](images/0123456789abcdef.png)``.
The path is relative to the data folder (storage.data_dir); a file is named after a hash of
its content, so storing the same picture twice keeps one file, and a file never changes.
clean() deletes pictures nothing uses any more, at start-up.
"""
from __future__ import annotations

import logging
import re
from pathlib import Path

from PySide6.QtCore import QBuffer, QByteArray, QCryptographicHash, QIODevice, QSize, Qt
from PySide6.QtGui import QImage, QImageReader, QPixmap

from . import storage

FOLDER = "images"
SUFFIXES = (".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp")
MAX_SIDE = 4096  # Px; larger pictures are scaled down when loaded, keeping memory in bounds.
_CACHE_SIZE = 48  # Scaled pixmaps kept for painting.
_USED = re.compile(re.escape(FOLDER) + r"/([^)\s\"\\]+)")  # A picture's name where a text uses it.

log = logging.getLogger(__name__)

_images: dict[Path, QImage] = {}
_pixmaps: dict[tuple[Path, int, int], QPixmap] = {}


def _save(data: bytes, suffix: str) -> str:
    """Writes data to the image folder under a name made from its hash; returns its Markdown path."""
    # Qt's hash: the release build leaves Python's hashlib out.
    name = bytes(QCryptographicHash.hash(data, QCryptographicHash.Sha256).toHex()).decode()[:16] + suffix
    folder = storage.data_dir() / FOLDER
    folder.mkdir(exist_ok=True)
    path = folder / name
    if not path.exists():
        temp = path.with_suffix(path.suffix + ".tmp")
        temp.write_bytes(data)
        temp.replace(path)
    return f"{FOLDER}/{name}"


def store_image(image: QImage) -> str | None:
    """Stores a picture, from the clipboard for example, as PNG.

    Returns:
        The path to write in the Markdown, or None if the picture is empty.
    """
    if image.isNull():
        return None
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.WriteOnly)
    image.save(buffer, "PNG")
    return _save(bytes(data), ".png")


def store_file(path: str | Path) -> str | None:
    """Stores a copy of a picture file, keeping its format.

    Returns:
        The path to write in the Markdown, or None if the file is not a picture that can be read.
    """
    path = Path(path)
    if path.suffix.lower() not in SUFFIXES or QImageReader(str(path)).size().isEmpty():
        return None
    try:
        data = path.read_bytes()
    except OSError:
        return None
    return _save(data, ".jpg" if path.suffix.lower() == ".jpeg" else path.suffix.lower())


def resolve(source: str) -> Path:
    """Returns the file a Markdown image path points to: relative paths start at the data folder."""
    path = Path(source)
    return path if path.is_absolute() else storage.data_dir() / path


def load(source: str) -> QImage | None:
    """Returns the picture at a Markdown image path, or None if it cannot be read."""
    path = resolve(source)
    image = _images.get(path)
    if image is None:
        reader = QImageReader(str(path))
        reader.setAutoTransform(True)  # Photos stored sideways with an orientation tag stand upright.
        size = reader.size()
        if size.width() > MAX_SIDE or size.height() > MAX_SIDE:
            reader.setScaledSize(size.scaled(QSize(MAX_SIDE, MAX_SIDE), Qt.KeepAspectRatio))
        image = reader.read()
        if image.isNull():
            return None
        _images[path] = image
    return image


def height_for(source: str, width: float) -> float | None:
    """Returns the height of a picture shown at a width, keeping its proportions, or None if unreadable."""
    image = load(source)
    if image is None:
        return None
    return width * image.height() / image.width()


def pixmap(source: str, width: int, height: int) -> QPixmap | None:
    """Returns the picture scaled smoothly to a size in device pixels, or None if unreadable."""
    image = load(source)
    if image is None:
        return None
    key = (resolve(source), width, height)
    found = _pixmaps.get(key)
    if found is None:
        found = QPixmap.fromImage(image.scaled(width, height, Qt.IgnoreAspectRatio, Qt.SmoothTransformation))
        if len(_pixmaps) >= _CACHE_SIZE:
            del _pixmaps[next(iter(_pixmaps))]
        _pixmaps[key] = found
    return found


def clean(folder: Path | None = None) -> list[Path]:
    """Deletes the pictures that neither the notes nor any backup of them use.

    Run it at start-up, before anything is edited: until then a picture taken out of a note can
    come back with undo, and as long as a backup uses it, with restoring that backup.

    Args:
        folder: The data folder; storage.data_dir() if not given.

    Returns:
        The files deleted.
    """
    folder = folder or storage.data_dir()
    pictures = folder / FOLDER
    if not pictures.is_dir():
        return []
    used: set[str] = set()
    # The notes, notes.json.bak, files set aside as unreadable, and the daily backups.
    for path in [*folder.glob("*.json*"), *(folder / storage.SNAPSHOT_FOLDER).glob("*.json")]:
        try:
            used.update(_USED.findall(path.read_text(encoding="utf-8", errors="replace")))
        except OSError as exc:
            log.warning("Kept all pictures: could not read %s: %s", path, exc)
            return []
    removed = []
    for path in pictures.iterdir():
        if path.is_file() and path.name not in used:
            try:
                path.unlink()
                removed.append(path)
            except OSError as exc:
                log.warning("Could not delete %s: %s", path, exc)
    return removed

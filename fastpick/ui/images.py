"""Downloads pictures once, keeps them on disk, and hands them to the interface."""
import hashlib
import logging
import threading
from concurrent.futures import ThreadPoolExecutor

import requests
from PyQt6.QtCore import QBuffer, QIODevice, QObject, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QImage, QImageReader, QPixmap

from .. import net
from ..paths import IMAGE_DIR

log = logging.getLogger(__name__)


WORKERS = 4     # leaves some of the processor to the game


def _decode(data, width, height, fill):
    """QImage has simpler methods for this, but those stop all of Python, and with it the window."""
    buffer = QBuffer()
    buffer.setData(data)
    buffer.open(QIODevice.OpenModeFlag.ReadOnly)
    reader = QImageReader(buffer)
    mode = Qt.AspectRatioMode.KeepAspectRatioByExpanding if fill else Qt.AspectRatioMode.KeepAspectRatio
    reader.setScaledSize(reader.size().scaled(QSize(width, height), mode))
    image = reader.read()
    if fill and not image.isNull():
        image = image.copy((image.width() - width) // 2, (image.height() - height) // 2, width, height)
    return image


class Images(QObject):
    _ready = pyqtSignal(tuple, QImage)

    def __init__(self, folder=IMAGE_DIR):
        super().__init__()
        self._folder = folder
        self._pool = ThreadPoolExecutor(WORKERS, "images")
        self._session = net.session()
        self._pixmaps = {}
        self._waiting = {}
        self._file_locks = {}
        self._started = False
        self._ratio = 1.0
        self._ready.connect(self._deliver)

    def get(self, url, width, height, callback, fill=False):
        """Calls callback(QPixmap) now if it's in memory, later if not, or never if it can't be loaded.

        fill crops the picture to exactly this size instead of fitting all of it in.
        """
        if not url:
            return
        key = (url, width, height, fill)
        if key in self._pixmaps:
            callback(self._pixmaps[key])
        elif key in self._waiting:
            self._waiting[key].append(callback)
        else:
            self._waiting[key] = [callback]
            if self._started:
                self._pool.submit(self._load, key)

    def resume(self, pixel_ratio):
        """Starts loading. Until then requests only queue up, so the window can appear first."""
        if self._started:
            return
        self._ratio = pixel_ratio
        self._started = True
        for key in self._waiting:
            self._pool.submit(self._load, key)

    def _load(self, key):
        url, width, height, fill = key
        width, height = round(width * self._ratio), round(height * self._ratio)
        image = QImage()
        try:
            # Decoding the originals takes long, so the small one is saved too
            small = self._file(f"{url} {width}x{height} {fill}")
            if not image.load(str(small)):
                image = _decode(self._read(url), width, height, fill)
                tmp = small.with_suffix(f".{threading.get_ident()}.tmp")
                if image.save(str(tmp), "PNG"):
                    tmp.replace(small)
        except (requests.RequestException, OSError) as e:
            log.warning("Picture %s failed: %s", url, type(e).__name__)
        image.setDevicePixelRatio(self._ratio)
        try:
            self._ready.emit(key, image)
        except RuntimeError:
            pass  # closing

    def _file(self, name):
        return self._folder / (hashlib.sha1(name.encode()).hexdigest() + ".png")

    def _read(self, url):
        file = self._file(url)
        # Two sizes of one picture must not download it twice
        with self._file_locks.setdefault(url, threading.Lock()):
            try:
                return file.read_bytes()
            except FileNotFoundError:
                pass
            r = self._session.get(url, timeout=(5, 20))
            r.raise_for_status()
            tmp = file.with_suffix(".tmp")
            tmp.write_bytes(r.content)
            tmp.replace(file)
            return r.content

    def _deliver(self, key, image):
        callbacks = self._waiting.pop(key, [])
        if image.isNull():
            return
        pixmap = self._pixmaps[key] = QPixmap.fromImage(image)
        for callback in callbacks:
            try:
                callback(pixmap)
            except RuntimeError:
                pass  # the widget was replaced meanwhile

    def close(self):
        self._pool.shutdown(wait=False, cancel_futures=True)

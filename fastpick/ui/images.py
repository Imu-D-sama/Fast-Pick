"""Downloads pictures once, keeps them on disk, and hands them to the interface."""
import hashlib
import logging
import threading
from concurrent.futures import ThreadPoolExecutor

import requests
from PyQt6.QtCore import QObject, Qt, pyqtSignal
from PyQt6.QtGui import QImage, QPixmap

from .. import net
from ..paths import IMAGE_DIR

log = logging.getLogger(__name__)


class Images(QObject):
    _ready = pyqtSignal(tuple, QImage)

    def __init__(self, folder=IMAGE_DIR):
        super().__init__()
        self._folder = folder
        self._pool = ThreadPoolExecutor(8, "images")
        self._session = net.session()
        self._pixmaps = {}
        self._waiting = {}
        self._file_locks = {}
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
            self._pool.submit(self._load, key)

    def _load(self, key):
        url, width, height, fill = key
        image = QImage()
        try:
            data = self._read(url)
            if image.loadFromData(data):
                mode = Qt.AspectRatioMode.KeepAspectRatioByExpanding if fill else Qt.AspectRatioMode.KeepAspectRatio
                image = image.scaled(width, height, mode, Qt.TransformationMode.SmoothTransformation)
                if fill:
                    image = image.copy((image.width() - width) // 2, (image.height() - height) // 2, width, height)
        except (requests.RequestException, OSError) as e:
            log.warning("Picture %s failed: %s", url, type(e).__name__)
        try:
            self._ready.emit(key, image)
        except RuntimeError:
            pass  # closing

    def _read(self, url):
        file = self._folder / (hashlib.sha1(url.encode()).hexdigest() + ".png")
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

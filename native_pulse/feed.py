"""Nonblocking client for the collector's history and one-line SSE messages."""

import json
import time

from PyQt6.QtCore import QObject, QTimer, QUrl, pyqtSignal
from PyQt6.QtNetwork import QNetworkAccessManager, QNetworkRequest, QNetworkProxy

from .model import SAMPLES


class Feed(QObject):
    changed = pyqtSignal()

    def __init__(self, origin, model):
        super().__init__()
        self.origin = origin.rstrip("/")
        self.model = model
        self.network = QNetworkAccessManager(self)
        self.network.setProxy(QNetworkProxy(QNetworkProxy.ProxyType.NoProxy))
        self.network.setAutoDeleteReplies(True)
        self.stale = True
        self.watchdog = QTimer(self, singleShot=True)
        self.watchdog.timeout.connect(self._expired)
        self.retry = QTimer(self, singleShot=True)
        self.retry.timeout.connect(self._connect)
        self._get("/history", self._history)

    def _get(self, path, done):
        request = QNetworkRequest(QUrl(self.origin + path))
        request.setTransferTimeout(8000 if path == "/stream" else 3000)
        reply = self.network.get(request)
        reply.finished.connect(lambda: done(reply))
        return reply

    @staticmethod
    def _decode(raw):
        try:
            return json.loads(bytes(raw))
        except (ValueError, UnicodeError):
            return None

    def _history(self, reply):
        rows = self._decode(reply.readAll())
        if isinstance(rows, list):
            for row in rows[-SAMPLES:]:
                self.model.record(row)
            self._refresh(age=max(0, time.time() - self.model.data.get("ts", 0)))
        self._connect()

    def _connect(self):
        reply = self._get("/stream", self._disconnected)
        reply.readyRead.connect(lambda: self._read_lines(reply))

    def _read_lines(self, reply):
        updated = False
        while reply.canReadLine():
            line = bytes(reply.readLine())
            if line.startswith(b"data:"):
                updated |= self.model.record(self._decode(line[5:]))
        if updated:
            self._refresh()

    def _disconnected(self, reply):
        # Poll once between retries. Neither repeats nor SSE keep-alive
        # comments count as a fresh sample.
        self._get("/metrics", self._snapshot)

    def _snapshot(self, reply):
        if self.model.record(self._decode(reply.readAll())):
            self._refresh()
        self.retry.start(1000)

    def _refresh(self, age=0):
        # Only backfilled samples depend on wall time. For a new live sample
        # Qt's relative timer measures silence from arrival, even with clock skew.
        self.stale = age >= 5
        if not self.stale:
            self.watchdog.start(max(1, round((5 - age) * 1000)))
        self.changed.emit()

    def _expired(self):
        self.stale = True
        self.changed.emit()

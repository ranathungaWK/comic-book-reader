"""Small QThreadPool helpers so slow work (thumbnails, archive scans) never blocks the UI."""
from __future__ import annotations

from PySide6.QtCore import QObject, QRunnable, Signal


class WorkerSignals(QObject):
    result = Signal(object)
    error = Signal(object)    # (args, message)


class Worker(QRunnable):
    """Runs fn(*args) on a pool thread and emits result/error back on the UI thread."""

    def __init__(self, fn, *args):
        super().__init__()
        self.fn = fn
        self.args = args
        self.signals = WorkerSignals()
        self.setAutoDelete(False)   # Python keeps the reference (see LibraryView._workers)

    def run(self):
        try:
            res = self.fn(*self.args)
        except Exception as exc:   # report, never crash the pool thread
            try:
                self.signals.error.emit((self.args, str(exc)))
            except RuntimeError:
                pass
            return
        try:
            self.signals.result.emit(res)
        except RuntimeError:
            pass

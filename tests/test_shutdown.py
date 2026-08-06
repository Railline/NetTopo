import os
import time
import unittest
from threading import Event

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QObject, QThread, Signal, Slot
from PySide6.QtWidgets import QApplication

from lantopo.ui.main_window import MainWindow


class _SimulatedWorker(QObject):
    finished = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.cancelled = Event()

    def cancel(self) -> None:
        self.cancelled.set()

    @Slot()
    def run(self) -> None:
        while not self.cancelled.wait(0.01):
            pass
        self.finished.emit()


class ShutdownTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def test_window_stops_an_active_worker_on_shutdown(self) -> None:
        window = MainWindow()
        thread = QThread(window)
        worker = _SimulatedWorker()
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.finished.connect(thread.quit)
        window.discovery_thread = thread
        window.discovery_worker = worker
        thread.start()
        self.assertTrue(thread.isRunning())

        started = time.perf_counter()
        window.shutdown_workers()
        elapsed = time.perf_counter() - started

        self.assertFalse(thread.isRunning())
        self.assertLess(elapsed, 1.0)
        window.close()


if __name__ == "__main__":
    unittest.main()

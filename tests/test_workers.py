import unittest
from unittest.mock import patch

from PySide6.QtCore import QCoreApplication

from lantopo.models import Node
from lantopo.snmp_discovery import SnmpConfig
from lantopo.ui.workers import DiscoveryWorker


class DiscoveryWorkerTests(unittest.TestCase):
    def test_progress_is_emitted_once_for_each_target(self) -> None:
        configs = [
            SnmpConfig(targets=["192.0.2.1", "192.0.2.2"], max_concurrency=8),
            SnmpConfig(targets=["192.0.2.3"], version="v3", max_concurrency=8),
        ]
        progress: list[tuple[int, int, str]] = []
        completed: list[tuple[list[Node], list[str]]] = []

        def fake_discover(config, progress_callback=None, cancelled=None):
            nodes = []
            for target in config.targets:
                nodes.append(Node(ip=target))
                progress_callback(target)
            return nodes, []

        worker = DiscoveryWorker(configs)
        worker.progress.connect(lambda current, total, target: progress.append((current, total, target)))
        worker.finished.connect(lambda nodes, errors: completed.append((nodes, errors)))
        with patch("lantopo.ui.workers.discover", side_effect=fake_discover):
            worker.run()
        app = QCoreApplication.instance() or QCoreApplication([])
        app.processEvents()

        self.assertEqual([item[0] for item in progress], [1, 2, 3])
        self.assertTrue(all(item[1] == 3 for item in progress))
        self.assertEqual(len(completed[0][0]), 3)
        self.assertEqual(completed[0][1], [])


if __name__ == "__main__":
    unittest.main()

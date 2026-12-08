import os
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QMessageBox
from lantopo.models import Link, Node, Topology
from lantopo.ui.main_window import MainWindow


class MacRefreshTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.window = MainWindow()
        self.addCleanup(self.window.close)
        self.mac = "02:00:00:00:00:01"
        self.row = {"mac": self.mac, "port": "g3"}
        self.other = {"mac": "02:00:00:00:00:02", "port": "g8"}
        self.switch = Node(name="Switch", ip="192.0.2.1", metadata={"mac_table": [self.row]})
        self.pc = Node(name="PC", role="endpoint", metadata={"mac_address": self.mac, "source": "mac-table"})
        self.link = Link(source=self.switch.id, target=self.pc.id, source_port="g3", protocol="mac-table")
        self.window.topology = Topology(nodes=[self.switch, self.pc], links=[self.link])
        self.window.scene.set_topology(self.window.topology)

    def refresh(self, rows, complete=True):
        discovery = Node(name=self.switch.name, ip=self.switch.ip,
                         metadata={"mac_table": rows, "mac_table_complete": complete})
        with patch.object(QMessageBox, "information"), patch.object(self.window, "show_change_report") as report:
            self.window.perform_discovery_results([discovery], [], False)
        return report.call_args.args[0] if report.called else []

    def test_empty_and_incomplete_do_not_report_or_prune(self):
        for rows, complete in (([], True), ([self.other], False)):
            self.assertFalse(self.refresh(rows, complete))
            self.assertEqual(self.switch.metadata["mac_table"], [self.row])
            self.window.cleanup_mac_links()
            self.assertIn(self.link, self.window.topology.links)
            self.assertIn(self.pc, self.window.topology.nodes)

    def test_confirm_absence_and_reset_on_sighting(self):
        self.assertFalse(self.refresh([self.other]))
        self.window.cleanup_mac_links()
        self.assertIn(self.link, self.window.topology.links)
        self.assertFalse(self.refresh([self.other, self.row]))
        self.assertFalse(self.refresh([self.other]))
        self.assertIn(self.link, self.window.topology.links)
        changes = self.refresh([self.other])
        self.assertEqual(len(changes), 1)
        self.assertIn("ABSENT", changes[0].values())
        self.assertNotIn(self.link, self.window.topology.links)

    def test_positive_move_uses_observed_mac(self):
        self.link.metadata["evidence_mac"] = self.mac
        self.pc.metadata["mac_address"] = "02:00:00:01:00:01"
        changes = self.refresh([dict(self.row, port="g7")])
        self.assertEqual(len(changes), 1)
        self.assertEqual((changes[0]["old_port"], changes[0]["new_port"]), ("g3", "g7"))

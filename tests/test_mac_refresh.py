import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QMessageBox
from lantopo.models import Link, Node, Topology
from lantopo.project_io import load_project, save_project
from lantopo.snmp_discovery import reconcile_discovery_nodes
from lantopo.ui.dialogs import ChangeReportDialog
from lantopo.ui.main_window import MainWindow
from lantopo.ui.terminal_view import TerminalCanvasDialog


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
        self.assertIn(self.link, self.window.topology.links)
        self.assertTrue(self.link.metadata["snmp_missing"])
        self.assertEqual(self.refresh([self.other])[0]["missing_id"], self.link.id)
        self.window.cleanup_mac_links()
        self.assertIn(self.link, self.window.topology.links)

    def test_ignore_persists_until_a_real_sighting(self):
        self.pc.notes = "Keep this note"
        self.pc.ip = "192.0.2.21"
        self.refresh([self.other])
        changes = self.refresh([self.other])
        self.window.ignore_absences({changes[0]["missing_id"]})
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "inventory.json"
            save_project(path, self.window.topology)
            topology = load_project(path)
        reconcile_discovery_nodes(topology)
        self.window.topology = topology
        self.window.scene.set_topology(topology)
        link = next(link for link in topology.links if link.id == self.link.id)
        pc = topology.node_by_id(self.pc.id)
        self.assertEqual((pc.notes, pc.ip, link.source_port), ("Keep this note", "192.0.2.21", "g3"))
        for rows, complete in (([self.other], True), ([], True), ([self.row], False), ([self.other], True)):
            self.assertFalse(self.refresh(rows, complete))
            self.assertTrue(link.metadata["snmp_missing_ignored"])
        self.assertFalse(self.refresh([self.row, self.other]))
        self.assertNotIn("snmp_missing", link.metadata)
        self.assertNotIn("snmp_missing_ignored", link.metadata)
        self.assertFalse(self.refresh([self.other]))
        self.assertEqual(self.refresh([self.other])[0]["missing_id"], link.id)

    def test_ignore_sorted_selection_excludes_additions(self):
        self.refresh([self.other])
        change = self.refresh([self.other])[0]
        rows = [dict(change, target_name="Z"), {"type": "AJOUT", "target_name": "A"},
                dict(change, missing_id="second", target_name="B")]
        dialog = ChangeReportDialog("Report", rows)
        self.addCleanup(dialog.close)
        ignored = []
        dialog.absences_ignored.connect(ignored.append)
        dialog.table.sortItems(8, Qt.AscendingOrder)
        dialog.table.selectRow(0)
        self.assertFalse(dialog.ignore_button.isEnabled())
        dialog.table.selectRow(1)
        dialog.ignore_button.click()
        self.assertEqual(ignored, [{"second"}])
        dialog.table.selectAll()
        dialog.ignore_button.click()
        self.assertEqual(ignored[-1], {self.link.id})

    def test_move_after_ignore_preserves_terminal_and_rearms(self):
        self.refresh([self.other])
        self.refresh([self.other])
        self.window.ignore_absences({self.link.id})
        changes = self.refresh([self.other, dict(self.row, port="g7")])
        self.assertEqual(changes[0]["new_port"], "g7")
        links = [link for link in self.window.topology.links if link.target == self.pc.id]
        self.assertEqual([link.source_port for link in links], ["g7"])
        self.assertNotIn("snmp_missing_ignored", links[0].metadata)

    def test_reused_port_does_not_change_missing_device_details(self):
        occupant = dict(self.other, port="g3", ip="192.0.2.77", vendor="Replacement")
        self.refresh([occupant])
        self.refresh([occupant])
        dialog = TerminalCanvasDialog(self.window.topology, self.switch)
        self.addCleanup(dialog.close)
        original = dialog.terminal_topology.node_by_id(self.pc.id)
        self.assertEqual(original.ip, "")
        self.assertNotEqual(original.metadata.get("oui_vendor"), "Replacement")
        self.assertEqual(original.metadata["switch_port"], "g3")
        self.assertTrue(original.metadata["snmp_missing"])
        item = next(item for item in dialog.scene.link_items.values() if item.link.target == self.pc.id)
        self.assertEqual(item.pen().style(), Qt.DashLine)

    def test_bulk_ignore_rearms_only_the_device_seen_again(self):
        self.refresh([self.row, self.other])
        third = {"mac": "02:00:00:00:00:03", "port": "g5"}
        self.refresh([third])
        changes = self.refresh([third])
        self.assertEqual(len(changes), 2)
        dialog = ChangeReportDialog("Report", changes)
        self.addCleanup(dialog.close)
        dialog.absences_ignored.connect(self.window.ignore_absences)
        dialog.table.selectAll()
        dialog.ignore_button.click()
        self.assertFalse(self.refresh([third]))
        self.assertFalse(self.refresh([third, self.row]))
        self.assertFalse(self.refresh([third]))
        self.assertEqual([row["missing_id"] for row in self.refresh([third])], [self.link.id])

    def test_lldp_absence_and_return(self):
        self.link.protocol = "lldp"
        self.link.target_port = "eth0"
        self.pc.metadata["source"] = "snmp-unresolved-neighbor"
        self.pc.metadata["remote_port"] = "eth0"

        def scan(neighbors, status="available"):
            node = Node(name=self.switch.name, ip=self.switch.ip,
                        metadata={"lldp_neighbors": neighbors, "cdp_neighbors": [], "lldp_mib_status": status})
            with patch.object(QMessageBox, "information"), patch.object(self.window, "show_change_report") as report:
                self.window.perform_discovery_results([node], [], False)
            return report.call_args.args[0] if report.called else []

        self.assertFalse(scan([], "unavailable"))
        self.assertEqual(scan([])[0]["missing_id"], self.link.id)
        self.window.ignore_absences({self.link.id})
        self.assertFalse(scan([]))
        self.assertIn(self.link, self.window.topology.links)
        self.assertFalse(scan([{"local_port": "g3", "remote_name": "Replacement",
                                "remote_port": "eth0", "protocol": "lldp"}]))
        self.assertTrue(self.link.metadata["snmp_missing_ignored"])
        self.assertEqual(len([link for link in self.window.topology.links if link.source_port == "g3"]), 2)
        scan([{"local_port": "g3", "remote_name": self.pc.name, "protocol": "lldp"}])
        self.assertNotIn("snmp_missing_ignored", self.link.metadata)
        self.assertIn(self.link.id, {row["missing_id"] for row in scan([])})

    def test_positive_move_uses_observed_mac(self):
        self.link.metadata["evidence_mac"] = self.mac
        self.pc.metadata["mac_address"] = "02:00:00:01:00:01"
        changes = self.refresh([dict(self.row, port="g7")])
        self.assertEqual(len(changes), 1)
        self.assertEqual((changes[0]["old_port"], changes[0]["new_port"]), ("g3", "g7"))

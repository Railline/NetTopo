import os
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from lantopo.models import Link, Node, Topology
from lantopo.ui.main_window import MainWindow
from lantopo.ui.terminal_view import TerminalCanvasDialog
from lantopo.vlans import vlan_inventory


class LayerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_shared_learning_and_port_masks(self):
        catalog, ports, fdb = vlan_inventory(
            {(10,): "Voice"}, {(0, 10): "4", (0, 20): "4", (0, 30): "2"},
            {(0, 10): "8040", (0, 20): "0040"}, {(0, 10): "8000"},
            {"10": "g10"})
        self.assertIn("20", catalog)
        self.assertEqual(fdb, {"2": "30"})
        self.assertEqual(ports["1"]["10"], "untagged")
        self.assertIn({"10": "tagged", "20": "member"}, ports.values())

    def test_filter_layers_and_close_placement(self):
        w = MainWindow()
        self.addCleanup(w.close)
        w.show()
        self.app.processEvents()
        a = Node(name="Core", x=0, y=0, metadata={"vlan_catalog": {"20": "Video"}})
        b = Node(name="Edge", x=320, y=0)
        far = Node(name="Far", x=100000, y=0)
        lnk = Link(source=a.id, target=b.id, source_port="1", target_port="2")
        w.topology = Topology(nodes=[a, b, far], links=[lnk])
        w.scene.set_topology(w.topology)
        w.refresh_lists()
        w.view.centerOn(0, 0)
        before = w.view.transform()
        w.vlan_filter.setFocus()
        QTest.keyClick(w.vlan_filter, Qt.Key_End)
        self.assertEqual(w.vlan_filter.currentData(), "20")
        self.assertEqual(w.node_list.count(), 1)
        w.layer_actions["ports"][0].trigger()
        self.assertFalse(w.scene.link_items[lnk.id].source_label.isVisible())
        w.layer_actions["neutral"][0].trigger()
        self.assertEqual(w.scene.layers.mode, "neutral")
        self.assertEqual(w.view.transform(), before)
        QTest.keyClick(w.vlan_filter, Qt.Key_Home)
        self.assertEqual(w.node_list.count(), 3)
        occupied = [i.sceneBoundingRect() for i in w.scene.node_items.values()]
        for i in range(3):
            n = Node(name=f"New {i}")
            w.place_new_node(n, occupied)
            self.assertLess(abs(n.x) + abs(n.y), 1000)
            self.assertFalse(any(occupied[-1].intersects(r) for r in occupied[:-1]))
        self.assertEqual((far.x, far.y), (100000, 0))

        discovered = Node(name="New isolated switch", ip="192.0.2.21")
        with patch("lantopo.ui.main_window.QMessageBox.information"):
            w.perform_discovery_results([discovered], [], do_layout=False)
        self.assertIn(discovered.id, w.scene.node_items)
        self.assertLess(abs(discovered.x) + abs(discovered.y), 1000)
        self.assertEqual((a.x, a.y, far.x, far.y), (0, 0, 100000, 0))

    def test_reorganizing_vlan_leaves_other_nodes_in_place_and_out_of_framing(self):
        w = MainWindow()
        self.addCleanup(w.close)
        w.show()
        self.app.processEvents()
        nodes = [Node(name=f"Switch {i}", metadata={"vlan_catalog": {"20": "Video"}})
                 for i in range(3)]
        hidden = Node(name="Other", x=50000, y=90000)
        w.topology = Topology(nodes=[*nodes, hidden])
        w.scene.set_topology(w.topology)
        w.refresh_lists()
        w.vlan_filter.setCurrentIndex(w.vlan_filter.findData("20"))
        w.optimize_layout()
        self.assertEqual((hidden.x, hidden.y), (50000, 90000))
        viewport = w.view.mapToScene(w.view.viewport().rect()).boundingRect()
        self.assertTrue(all(viewport.contains(w.scene.node_items[n.id].sceneBoundingRect()) for n in nodes))
        self.assertFalse(viewport.contains(w.scene.node_items[hidden.id].pos()))

    def test_terminal_filter_and_offline_priority(self):
        w = MainWindow()
        self.addCleanup(w.close)
        mac = "02:00:00:00:00:02"
        a = Node(name="Edge", metadata={"vlan_catalog": {"20": "Video", "30": "Other"},
                 "mac_table": [{"mac": mac, "port": "1", "vlan": "20"}]})
        b = Node(name="Camera", role="endpoint", metadata={"device_class": "terminal", "mac_address": mac})
        lnk = Link(source=a.id, target=b.id, source_port="1", metadata={"offline": True})
        w.topology = Topology(nodes=[a, b], links=[lnk])
        w.scene.set_topology(w.topology)
        w.refresh_lists()
        w.vlan_filter.setCurrentIndex(w.vlan_filter.findData("20"))
        w.layer_actions["vlan"][0].trigger()
        dialog = TerminalCanvasDialog(w.topology, a, w)
        self.addCleanup(dialog.close)
        self.assertEqual(dialog.table.item(0, 5).text(), "20")
        wire = next(iter(dialog.scene.link_items.values()))
        self.assertEqual(wire.pen().style(), Qt.DashLine)
        self.assertEqual(wire.vids, {"20"})
        w.vlan_filter.setCurrentIndex(w.vlan_filter.findData("30"))
        other = TerminalCanvasDialog(w.topology, a, w)
        self.addCleanup(other.close)
        self.assertEqual(other.table.rowCount(), 0)

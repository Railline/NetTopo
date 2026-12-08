import os
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QInputDialog, QMessageBox

from lantopo.i18n import tr
from lantopo.models import Link, Node, Topology
from lantopo.ui.dialogs import NodeDialog
from lantopo.ui.main_window import MainWindow


class SelectionWorkflowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.w = MainWindow()
        self.addCleanup(self.w.close)
        self.a = Node(name="Access", x=0, metadata={"vlan_catalog": {"20": "Video"}})
        self.b = Node(name="Core", role="core", x=400)
        self.link = Link(source=self.a.id, target=self.b.id)
        self.w.topology = Topology(nodes=[self.a, self.b], links=[self.link])
        self.w.scene.set_topology(self.w.topology)
        self.w.refresh_lists()
        self.w.resize(1000, 700)
        self.w.show()
        self.app.processEvents()

    def click_row(self, index, modifier=Qt.NoModifier):
        box = self.w.node_list
        QTest.mouseClick(box.viewport(), Qt.LeftButton, modifier, box.visualItemRect(box.item(index)).center())

    def test_select_from_list_edit_cancel_filter_and_refresh(self):
        action = self.w.actions["edit_selection"]
        self.assertFalse(action.isEnabled())
        self.click_row(0)
        self.click_row(1, Qt.ControlModifier)
        self.assertEqual(self.w.view.selected_node_ids(), {self.a.id, self.b.id})
        self.assertTrue(action.isEnabled())
        with patch.object(QInputDialog, "getItem", return_value=(tr("Conserver les rôles actuels"), True)):
            action.trigger()
        self.assertEqual((self.a.role, self.b.role), ("access", "core"))
        self.w.scene.refresh()
        self.w.refresh_lists()
        self.assertEqual(len(self.w.node_list.selectedItems()), 2)
        self.w.vlan_filter.setCurrentIndex(self.w.vlan_filter.findData("20"))
        self.assertEqual(self.w.view.selected_node_ids(), {self.a.id})
        self.assertEqual(self.w.current_node(), self.a)
        self.w.scene.clearSelection()
        self.assertEqual(self.w.node_list.selectedItems(), [])
        self.assertIsNone(self.w.current_node())
        self.assertFalse(action.isEnabled())

    def test_activate_list_and_cancel_deletion(self):
        self.click_row(1)
        with patch.object(self.w, "show_node_details") as details:
            QTest.keyClick(self.w.node_list, Qt.Key_Return)
            details.assert_called_once_with(self.b)
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Cancel) as confirm:
            self.w.delete_node(self.b)
            self.assertIn(self.b.name, confirm.call_args.args[2])
            self.assertIn("1", confirm.call_args.args[2])
        self.assertEqual(self.w.topology.links, [self.link])
        self.assertIn(self.b, self.w.topology.nodes)

    def test_editing_name_does_not_override_classification(self):
        dialog = NodeDialog(self.b)
        dialog.name.setText("Renamed")
        self.assertFalse(dialog.get_node().metadata.get("classification_manual"))
        dialog.role.setCurrentIndex(dialog.role.findData("endpoint"))
        self.assertEqual(dialog.device_class.currentData(), "terminal")
        dialog.device_class.setCurrentIndex(dialog.device_class.findData("network"))
        self.assertEqual(dialog.role.currentData(), "access")
        self.assertTrue(dialog.get_node().metadata["classification_manual"])

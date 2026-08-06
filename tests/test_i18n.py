from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from zipfile import ZipFile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from lantopo.exporters import export_topology_xlsx
from lantopo.i18n import current_language, device_class_label, role_label, set_language, tr
from lantopo.models import Node, Topology
from lantopo.ui.dialogs import NodeDialog
from lantopo.ui.main_window import MainWindow


class InternationalizationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self) -> None:
        self.previous_language = current_language()

    def tearDown(self) -> None:
        set_language(self.previous_language, persist=False)

    def test_core_labels_are_translated_without_changing_internal_values(self) -> None:
        set_language("en", persist=False)

        self.assertEqual(tr("Équipement"), "Device")
        self.assertEqual(role_label("core"), "Core")
        self.assertEqual(device_class_label("network"), "Network device")

        node = Node(role="core", metadata={"device_class": "network"})
        dialog = NodeDialog(node)
        self.assertEqual(dialog.role.currentData(), "core")
        self.assertEqual(dialog.role.currentText(), "Core")
        self.assertEqual(dialog.device_class.currentData(), "network")
        dialog.close()

    def test_main_window_retranslates_without_restart(self) -> None:
        set_language("fr", persist=False)
        window = MainWindow()
        self.assertEqual(window.toolbar_buttons["project"].text(), "Projet")
        self.assertEqual(window.actions["refresh"].text(), "Actualiser les données SNMP")
        self.assertEqual(window.actions["arp"].text(), "Associer les IP (cache + ARP)...")

        set_language("en", persist=False)
        window.retranslate_ui()

        self.assertEqual(window.toolbar_buttons["project"].text(), "Project")
        self.assertEqual(window.actions["refresh"].text(), "Refresh SNMP data")
        self.assertEqual(window.actions["arp"].text(), "Match IP addresses (cache + ARP)...")
        self.assertEqual(window.show_unknown.text(), "Unclassified")
        window.close()

    def test_excel_export_uses_the_selected_language(self) -> None:
        set_language("en", persist=False)
        topology = Topology(
            nodes=[Node(name="Core", role="core", metadata={"device_class": "network"})]
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "inventory.xlsx"
            export_topology_xlsx(topology, path)
            with ZipFile(path) as archive:
                workbook = archive.read("xl/workbook.xml").decode("utf-8")
                sheet = archive.read("xl/worksheets/sheet1.xml").decode("utf-8")

        self.assertIn('name="Topology"', workbook)
        self.assertIn("Model", sheet)


if __name__ == "__main__":
    unittest.main()

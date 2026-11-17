from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from lantopo.exporters import export_topology_xlsx
from lantopo.i18n import current_language, device_class_label, role_label, set_language, tr
from lantopo.models import Link, Node, Topology
from lantopo.ui.dialogs import DiscoveryDialog, NodeDialog, _snmp_security_validation_error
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
        self.assertEqual(window.actions["export_plain_json"].text(), "Export unencrypted JSON...")
        self.assertEqual(tr("Actualiser ce switch via SNMP"), "Refresh this switch through SNMP")
        self.assertEqual(window.show_unknown.text(), "Unclassified")
        window.close()

    def test_discovery_duration_is_configured_in_minutes(self) -> None:
        dialog = DiscoveryDialog(settings={"target_timeout": 1200.0})
        self.assertEqual(dialog.target_timeout.value(), 20)

        dialog.target_timeout.setValue(25)

        self.assertEqual(dialog.get_config()["target_timeout"], 1500.0)
        dialog.close()

    def test_snmp_v3_security_fields_are_validated_before_discovery(self) -> None:
        self.assertIn(
            "utilisateur",
            _snmp_security_validation_error("v3", "", "", "SHA", "", "AES128", ""),
        )
        self.assertIn(
            "8 caractères",
            _snmp_security_validation_error(
                "v3", "", "test-user", "SHA", "short", "AES128", "long-enough"
            ),
        )
        self.assertEqual(
            _snmp_security_validation_error(
                "v3",
                "",
                "test-user",
                "SHA",
                "auth-secret",
                "AES128",
                "privacy-secret",
            ),
            "",
        )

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

    def test_targeted_sidebar_refresh_updates_only_changed_content(self) -> None:
        set_language("fr", persist=False)
        source = Node(id="source", name="Old name", metadata={"device_class": "network"})
        target = Node(id="target", name="Target", metadata={"device_class": "network"})
        topology = Topology(
            nodes=[source, target],
            links=[Link(id="link", source=source.id, target=target.id, source_port="gi1")],
        )
        window = MainWindow()
        window.topology = topology
        window.scene.set_topology(topology)
        window.refresh_lists()

        source.name = "New name"
        source.ip = "192.0.2.25"
        window.refresh_list_entries({source.id})

        self.assertEqual(window.node_list.item(0).text(), "New name - 192.0.2.25")
        self.assertIn("New name:gi1", window.link_list.item(0).text())
        window.close()

    def test_refresh_uses_only_nodes_with_saved_profiles_when_available(self) -> None:
        profiled = Node(
            name="Managed switch",
            ip="192.0.2.10",
            metadata={
                "device_class": "network",
                "snmp_profile": {"version": "v3", "username": "test-user"},
            },
        )
        inferred = Node(
            name="Inferred neighbor",
            ip="192.0.2.11",
            metadata={
                "device_class": "network",
                "source": "snmp-unresolved-neighbor",
            },
        )
        window = MainWindow()
        window.topology = Topology(nodes=[profiled, inferred])

        configs = window.discovery_configs_from_topology()

        self.assertEqual(len(configs), 1)
        self.assertEqual(configs[0].targets, ["192.0.2.10"])
        window.close()

    def test_targeted_refresh_uses_the_node_profile_without_layout(self) -> None:
        node = Node(
            name="Managed switch",
            ip="192.0.2.20",
            metadata={
                "device_class": "network",
                "snmp_profile": {"version": "v3", "username": "test-user"},
            },
        )
        window = MainWindow()

        with patch.object(window, "start_discovery") as start:
            window.refresh_node_snmp(node)

        config = start.call_args.args[0]
        self.assertEqual(config.targets, ["192.0.2.20"])
        self.assertEqual(config.version, "v3")
        self.assertFalse(start.call_args.kwargs["do_layout"])
        window.close()

    def test_refresh_preserves_existing_node_coordinates(self) -> None:
        existing = Node(
            id="switch",
            name="Switch",
            ip="192.0.2.30",
            x=875.0,
            y=-240.0,
            metadata={"device_class": "network"},
        )
        discovered = Node(
            id="discovered",
            name="Switch refreshed",
            ip="192.0.2.30",
            metadata={
                "device_class": "network",
                "snmp_collection_complete": True,
                "lldp_neighbor_count": 0,
                "cdp_neighbor_count": 0,
                "lldp_neighbors": [],
                "cdp_neighbors": [],
                "mac_table": [],
            },
        )
        window = MainWindow()
        window.topology = Topology(nodes=[existing])
        window.scene.set_topology(window.topology)

        with patch("lantopo.ui.main_window.QMessageBox.information"):
            window.perform_discovery_results([discovered], [], do_layout=False)

        self.assertEqual((existing.x, existing.y), (875.0, -240.0))
        window.close()


if __name__ == "__main__":
    unittest.main()

from __future__ import annotations

import unittest

from lantopo.oui import normalize_mac
from lantopo.models import Link, Node, Topology
from lantopo.snmp_discovery import (
    _decode_snmp_text,
    _format_cdp_address,
    build_lldp_links,
    classify_neighbor,
    decode_snmp_identifier,
    normalize_topology_snmp_text,
    reconcile_discovery_nodes,
)


class SnmpHelperTests(unittest.TestCase):
    def test_mac_normalization_rejects_encoded_text(self) -> None:
        self.assertEqual(normalize_mac("00:00:5e:00:53:01"), "00:00:5E:00:53:01")
        self.assertEqual(normalize_mac("00005e005301"), "00:00:5E:00:53:01")
        self.assertEqual(normalize_mac("0x00005e005301"), "00:00:5E:00:53:01")
        self.assertEqual(normalize_mac("0x426174696d656e742041"), "")
        self.assertEqual(normalize_mac("Batiment A - Bureau"), "")

    def test_snmp_text_and_cdp_ip_are_decoded(self) -> None:
        self.assertEqual(
            _decode_snmp_text("0x426174696d656e742041202d20427572656175"),
            "Batiment A - Bureau",
        )
        self.assertEqual(_format_cdp_address("0xc0000266"), "192.0.2.102")
        self.assertEqual(
            _decode_snmp_text("0x307834323631373436393664363536653734"),
            "Batiment",
        )

    def test_binary_lldp_port_identifier_is_rendered_as_a_mac(self) -> None:
        raw_identifier = "".join(chr(part) for part in (0xA8, 0x2B, 0xDD, 0xAC, 0xED, 0xCE))

        self.assertEqual(
            decode_snmp_identifier(raw_identifier),
            "A8:2B:DD:AC:ED:CE",
        )
        self.assertEqual(decode_snmp_identifier("Bât123"), "Bât123")

    def test_existing_topology_hex_values_are_cleaned(self) -> None:
        node = Node(
            name="0x426174696d656e742041",
            metadata={
                "lldp_neighbors": [
                    {
                        "remote_name": "0x5377697463682041",
                        "local_port": "0x4769676162697445746865726e65743130",
                        "remote_port": "".join(
                            chr(part) for part in (0xA8, 0x2B, 0xDD, 0xCA, 0xA1, 0xE7)
                        ),
                    }
                ]
            },
        )
        link = Link(
            source=node.id,
            target="target",
            source_port="0x4769676162697445746865726e65743130",
        )
        topology = Topology(nodes=[node], links=[link])

        changed = normalize_topology_snmp_text(topology)

        self.assertGreaterEqual(changed, 4)
        self.assertEqual(node.name, "Batiment A")
        self.assertEqual(node.metadata["lldp_neighbors"][0]["remote_name"], "Switch A")
        self.assertEqual(
            node.metadata["lldp_neighbors"][0]["remote_port"],
            "A8:2B:DD:CA:A1:E7",
        )
        self.assertEqual(link.source_port, "GigabitEthernet10")

    def test_lldp_classification_does_not_treat_every_name_as_a_switch(self) -> None:
        self.assertEqual(
            classify_neighbor("Batiment A - Bureau", "00:00:5E:00:53:02", "0x01", "lldp"),
            "terminal",
        )
        self.assertEqual(
            classify_neighbor("Switch-Access-01", "00:00:5E:00:53:01", "", "lldp"),
            "network",
        )
        self.assertEqual(
            classify_neighbor("", "00:00:5E:00:53:03", "0x8000", "lldp"),
            "terminal",
        )

    def test_reconciliation_merges_switches_and_reclassifies_terminals(self) -> None:
        source = Node(
            id="source",
            name="Core",
            metadata={
                "device_class": "network",
                "lldp_neighbors": [
                    {
                        "protocol": "lldp",
                        "remote_name": "Batiment A - Bureau",
                        "remote_chassis_id": "00:00:5E:00:53:02",
                        "capabilities": "0x0100",
                        "device_class": "network",
                    },
                    {
                        "protocol": "lldp",
                        "remote_name": "Switch-Access-01",
                        "remote_chassis_id": "00:00:5E:00:53:01",
                        "capabilities": "0x2800",
                        "device_class": "network",
                    },
                ],
            },
        )
        terminal_placeholder = Node(
            id="terminal-placeholder",
            name="Batiment A - Bureau",
            role="other",
            metadata={
                "device_class": "network",
                "mac_address": "42:61:74:69:6D:65",
                "oui_vendor": "OUI inconnu",
                "source": "snmp-unresolved-neighbor",
            },
        )
        terminal_from_mac = Node(
            id="terminal-mac",
            name="00:00:5E:00:53:02",
            role="endpoint",
            metadata={
                "device_class": "terminal",
                "mac_address": "00:00:5E:00:53:02",
                "source": "mac-table",
            },
        )
        switch_placeholder = Node(
            id="switch-placeholder",
            name="Switch-Access-01",
            role="other",
            metadata={
                "device_class": "network",
                "mac_address": "00:00:5E:00:53:01",
                "source": "snmp-unresolved-neighbor",
            },
        )
        real_switch = Node(
            id="real-switch",
            name="Switch-Core",
            ip="192.0.2.102",
            metadata={
                "device_class": "network",
                "mac_address": "00:00:5E:00:53:01",
                "snmp_profile": {"version": "v3"},
            },
        )
        topology = Topology(
            nodes=[source, terminal_placeholder, terminal_from_mac, switch_placeholder, real_switch],
            links=[
                Link(source=source.id, target=terminal_placeholder.id, protocol="lldp"),
                Link(source=source.id, target=switch_placeholder.id, protocol="lldp"),
            ],
        )

        merged = reconcile_discovery_nodes(topology)

        self.assertEqual(merged, 2)
        self.assertEqual(len([node for node in topology.nodes if node.name == "Switch-Core"]), 1)
        terminal = next(node for node in topology.nodes if node.name == "Batiment A - Bureau")
        self.assertEqual(terminal.metadata["device_class"], "terminal")
        self.assertEqual(terminal.role, "endpoint")
        self.assertEqual(terminal.metadata["mac_address"], "00:00:5E:00:53:02")

    def test_manual_classification_is_preserved_during_reconciliation(self) -> None:
        source = Node(
            id="source",
            metadata={
                "device_class": "network",
                "lldp_neighbors": [
                    {
                        "protocol": "lldp",
                        "remote_name": "Manual node",
                        "remote_chassis_id": "00:00:5E:00:53:02",
                        "capabilities": "0x0100",
                    }
                ],
            },
        )
        manual = Node(
            id="manual",
            name="Manual node",
            role="access",
            metadata={
                "device_class": "network",
                "classification_manual": True,
                "source": "snmp-unresolved-neighbor",
            },
        )
        topology = Topology(nodes=[source, manual])

        reconcile_discovery_nodes(topology)

        self.assertEqual(manual.metadata["device_class"], "network")
        self.assertEqual(manual.role, "access")

    def test_empty_neighbor_record_is_ignored_when_building_links(self) -> None:
        source = Node(
            id="source",
            name="Switch source",
            metadata={
                "device_class": "network",
                "lldp_neighbors": [
                    {
                        "protocol": "lldp",
                        "remote_name": "",
                        "remote_ip": "",
                        "remote_chassis_id": "",
                        "remote_port": "",
                    }
                ],
            },
        )
        topology = Topology(nodes=[source])

        links = build_lldp_links(topology)

        self.assertEqual(links, [])
        self.assertEqual(topology.nodes, [source])


if __name__ == "__main__":
    unittest.main()

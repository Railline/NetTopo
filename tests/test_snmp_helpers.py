from __future__ import annotations

import unittest

from lantopo.oui import normalize_mac
from lantopo.models import Link, Node, Topology
from lantopo.snmp_discovery import (
    _decode_snmp_text,
    _format_cdp_address,
    build_lldp_links,
    build_mac_endpoint_nodes,
    build_mac_network_links,
    classify_neighbor,
    decode_snmp_identifier,
    normalize_topology_snmp_text,
    prune_stale_discovery_links,
    reconcile_discovery_nodes,
    replace_node_snmp_profile,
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

    def test_successful_discovery_replaces_the_previous_snmp_profile(self) -> None:
        existing = Node(
            metadata={
                "snmp_profile": {"version": "v2c"},
                "snmp_profiles": [{"version": "v2c"}],
            },
        )
        discovered = Node(
            metadata={
                "snmp_profile": {
                    "version": "v3",
                    "username": "test-user",
                    "auth_protocol": "SHA",
                    "privacy_protocol": "AES128",
                }
            },
        )

        changed = replace_node_snmp_profile(existing, discovered)

        self.assertTrue(changed)
        self.assertEqual(existing.metadata["snmp_profile"]["version"], "v3")
        self.assertNotIn("snmp_profiles", existing.metadata)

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

    def test_link_building_can_be_limited_to_refreshed_sources(self) -> None:
        current = Node(
            id="current",
            name="Current",
            metadata={
                "device_class": "network",
                "lldp_neighbors": [{
                    "protocol": "lldp",
                    "remote_name": "Current neighbor",
                    "local_port": "gi1",
                }],
            },
        )
        stale = Node(
            id="stale",
            name="Stale",
            metadata={
                "device_class": "network",
                "lldp_neighbors": [{
                    "protocol": "lldp",
                    "remote_name": "Stale neighbor",
                    "local_port": "gi2",
                }],
            },
        )
        current_neighbor = Node(id="current-neighbor", name="Current neighbor")
        stale_neighbor = Node(id="stale-neighbor", name="Stale neighbor")
        topology = Topology(nodes=[current, stale, current_neighbor, stale_neighbor])

        links = build_lldp_links(
            topology,
            create_unresolved_neighbors=False,
            source_node_ids={current.id},
        )

        self.assertEqual(len(links), 1)
        self.assertEqual(links[0].source, current.id)
        self.assertEqual(links[0].target, current_neighbor.id)

    def test_current_lldp_replaces_a_stale_link_using_the_same_port(self) -> None:
        access_a = Node(
            id="access-a",
            name="ACCESS-A",
            ip="192.0.2.8",
            metadata={
                "device_class": "network",
                "mac_address": "02:00:00:00:00:08",
                "lldp_neighbors": [{
                    "protocol": "lldp",
                    "remote_name": "DISTRIBUTION-A",
                    "remote_chassis_id": "02:00:00:00:00:09",
                    "local_port": "Port #22",
                    "remote_port": "GigabitEthernet 1/21",
                }],
            },
        )
        distribution_a = Node(
            id="distribution-a",
            name="DISTRIBUTION-A",
            ip="192.0.2.9",
            metadata={
                "device_class": "network",
                "mac_address": "02:00:00:00:00:09",
                "lldp_neighbors": [{
                    "protocol": "lldp",
                    "remote_name": "ACCESS-A",
                    "remote_chassis_id": "02:00:00:00:00:08",
                    "local_port": "GigabitEthernet 1/21",
                    "remote_port": "Port #22",
                }],
            },
        )
        wrong_switch = Node(
            id="wrong-switch",
            name="STALE-NEIGHBOR",
            metadata={"device_class": "network", "lldp_neighbors": []},
        )
        topology = Topology(
            nodes=[access_a, distribution_a, wrong_switch],
            links=[Link(
                source=distribution_a.id,
                target=wrong_switch.id,
                source_port="GigabitEthernet 1/21",
                target_port="gi9",
                protocol="lldp",
            )],
        )

        prune_stale_discovery_links(topology)
        topology.links.extend(build_lldp_links(topology, create_unresolved_neighbors=False))

        self.assertEqual(len(topology.links), 1)
        link = topology.links[0]
        self.assertEqual({link.source, link.target}, {access_a.id, distribution_a.id})
        self.assertEqual(link.source_port, "Port #22")
        self.assertEqual(link.target_port, "GigabitEthernet 1/21")

    def test_reconciliation_preserves_stored_links_until_a_refresh(self) -> None:
        source = Node(
            id="source",
            metadata={"device_class": "network", "lldp_neighbors": []},
        )
        target = Node(
            id="target",
            metadata={"device_class": "network", "lldp_neighbors": []},
        )
        stored_link = Link(
            source=source.id,
            target=target.id,
            source_port="GigabitEthernet1",
            protocol="lldp",
        )
        topology = Topology(nodes=[source, target], links=[stored_link])

        reconcile_discovery_nodes(topology)

        self.assertEqual(topology.links, [stored_link])

        prune_stale_discovery_links(topology, validated_node_ids={target.id})

        self.assertEqual(topology.links, [stored_link])

    def test_lldp_link_supersedes_parallel_mac_table_link(self) -> None:
        source = Node(
            id="source",
            name="Switch",
            metadata={
                "device_class": "network",
                "lldp_neighbors": [{
                    "protocol": "lldp",
                    "remote_name": "WORKSTATION-01",
                    "remote_chassis_id": "02:00:00:00:00:42",
                    "local_port": "GE4",
                }],
                "mac_table": [{"mac": "02:00:00:00:00:42", "port": "GigabitEthernet4"}],
            },
        )
        terminal = Node(
            id="terminal",
            name="WORKSTATION-01",
            role="endpoint",
            metadata={"device_class": "terminal", "mac_address": "02:00:00:00:00:42"},
        )
        topology = Topology(
            nodes=[source, terminal],
            links=[Link(
                source=source.id,
                target=terminal.id,
                source_port="GigabitEthernet4",
                target_port=terminal.metadata["mac_address"],
                protocol="mac-table",
            )],
        )

        topology.links.extend(build_lldp_links(topology, create_unresolved_neighbors=False))
        reconcile_discovery_nodes(topology)

        self.assertEqual(len(topology.links), 1)
        self.assertEqual(topology.links[0].protocol, "lldp")

    def test_mac_table_link_does_not_use_endpoint_identity_as_remote_port(self) -> None:
        source = Node(
            id="source",
            metadata={
                "device_class": "network",
                "mac_table": [{
                    "mac": "00:00:5E:00:53:42",
                    "port": "GigabitEthernet10",
                    "ip": "192.0.2.42",
                }],
            },
        )
        topology = Topology(nodes=[source])

        links = build_mac_endpoint_nodes(topology)

        self.assertEqual(len(links), 1)
        self.assertEqual(links[0].source_port, "GigabitEthernet10")
        self.assertEqual(links[0].target_port, "")

    def test_mac_fallback_infers_single_known_switch_on_port(self) -> None:
        source = Node(
            id="source",
            metadata={
                "device_class": "network",
                "mac_address": "02:00:00:00:00:01",
                "mac_table": [
                    {"mac": "02:00:00:00:00:02", "port": "GigabitEthernet25"},
                    {"mac": "02:00:00:00:10:01", "port": "GigabitEthernet25"},
                ],
            },
        )
        target = Node(
            id="target",
            metadata={
                "device_class": "network",
                "mac_address": "02:00:00:00:00:02",
            },
        )
        topology = Topology(nodes=[source, target])

        links = build_mac_network_links(topology)

        self.assertEqual(len(links), 1)
        self.assertEqual(links[0].source_port, "GigabitEthernet25")
        self.assertEqual(links[0].target, target.id)
        self.assertTrue(links[0].metadata["network_inferred"])

    def test_mac_fallback_rejects_multiple_known_switches_on_port(self) -> None:
        source = Node(
            id="source",
            metadata={
                "device_class": "network",
                "mac_address": "02:00:00:00:00:01",
                "mac_table": [
                    {"mac": "02:00:00:00:00:02", "port": "GigabitEthernet28"},
                    {"mac": "02:00:00:00:00:03", "port": "GigabitEthernet28"},
                ],
            },
        )
        first = Node(
            id="first",
            metadata={"device_class": "network", "mac_address": "02:00:00:00:00:02"},
        )
        second = Node(
            id="second",
            metadata={"device_class": "network", "mac_address": "02:00:00:00:00:03"},
        )

        self.assertEqual(build_mac_network_links(Topology(nodes=[source, first, second])), [])

    def test_lldp_link_prevents_parallel_mac_network_fallback(self) -> None:
        source = Node(
            id="source",
            metadata={
                "device_class": "network",
                "mac_address": "02:00:00:00:00:01",
                "mac_table": [
                    {"mac": "02:00:00:00:00:02", "port": "GigabitEthernet25"},
                ],
            },
        )
        target = Node(
            id="target",
            metadata={"device_class": "network", "mac_address": "02:00:00:00:00:02"},
        )
        topology = Topology(
            nodes=[source, target],
            links=[Link(source=source.id, target=target.id, protocol="lldp")],
        )

        self.assertEqual(build_mac_network_links(topology), [])


if __name__ == "__main__":
    unittest.main()

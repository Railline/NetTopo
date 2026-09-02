from __future__ import annotations

import struct
import unittest
from ipaddress import IPv4Address
from unittest.mock import patch

from lantopo.arp_discovery import (
    _expand_networks,
    apply_arp_to_topology,
    apply_ip_mac_to_topology,
    discover_ip_mac,
    parse_advanced_ip_scanner_records,
)
from lantopo.models import Node, Topology


class ArpTests(unittest.TestCase):
    @staticmethod
    def _advanced_scanner_cache(records: list[tuple[str, str, str]]) -> bytes:
        data = bytearray(struct.pack(">I", len(records)))
        for ip, mac, name in records:
            data.extend(struct.pack(">I", int(IPv4Address(ip))))
            data.extend(struct.pack(">I", 2))
            mac_bytes = bytes.fromhex(mac.replace(":", ""))
            data.extend(struct.pack(">IBI", 12, 0, len(mac_bytes)))
            data.extend(mac_bytes)
            name_bytes = name.encode("utf-16-be")
            data.extend(struct.pack(">IBI", 10, 0, len(name_bytes)))
            data.extend(name_bytes)
        return bytes(data)

    def test_large_network_is_limited_without_full_expansion(self) -> None:
        errors: list[str] = []

        targets = _expand_networks(["198.18.0.0/15"], errors, max_targets=32)

        self.assertEqual(len(targets), 32)
        self.assertTrue(errors)

    def test_arp_does_not_overwrite_a_non_arp_ip(self) -> None:
        manual = Node(
            id="manual",
            name="Manual",
            ip="192.0.2.10",
            metadata={"mac_address": "02:44:55:66:77:88"},
        )
        discovered = Node(
            id="discovered",
            name="Discovered",
            metadata={"mac_address": "02:44:55:66:77:99"},
        )
        topology = Topology(nodes=[manual, discovered])

        updated = apply_arp_to_topology(
            topology,
            {
                "02:44:55:66:77:88": "192.0.2.99",
                "02:44:55:66:77:99": "192.0.2.20",
            },
        )

        self.assertEqual(updated, 2)
        self.assertEqual(manual.ip, "192.0.2.10")
        self.assertEqual(
            manual.metadata["ip_addresses"],
            ["192.0.2.10", "192.0.2.99"],
        )
        self.assertEqual(discovered.ip, "192.0.2.20")

    def test_advanced_ip_scanner_cache_returns_ip_mac_and_hostname(self) -> None:
        data = self._advanced_scanner_cache(
            [("192.0.2.25", "02:44:55:66:77:99", "workstation-25")]
        )

        records = parse_advanced_ip_scanner_records(data)

        self.assertEqual(len(records), 1)
        self.assertEqual(records[0].ip, "192.0.2.25")
        self.assertEqual(records[0].mac, "02:44:55:66:77:99")
        self.assertEqual(records[0].name, "workstation-25")

    def test_passive_cache_is_read_before_and_can_skip_active_scan(self) -> None:
        mac = "02:44:55:66:77:99"
        progress: list[tuple[str, int, int]] = []
        with (
            patch(
                "lantopo.arp_discovery.read_arp_cache",
                return_value=({mac: "192.0.2.25"}, []),
            ),
            patch(
                "lantopo.arp_discovery.read_advanced_ip_scanner_cache",
                return_value=({mac: "192.0.2.99"}, {mac: "workstation-25"}, []),
            ),
            patch("lantopo.arp_discovery._ping") as ping,
        ):
            table, names, errors, stats = discover_ip_mac(
                ["192.0.2.0/24"],
                target_macs={mac},
                local_networks=["192.0.2.0/24"],
                progress_callback=lambda phase, completed, total: progress.append(
                    (phase, completed, total)
                ),
            )

        ping.assert_not_called()
        self.assertEqual(table[mac], ["192.0.2.25", "192.0.2.99"])
        self.assertEqual(names[mac], "workstation-25")
        self.assertFalse(errors)
        self.assertFalse(stats.active_scan_used)
        self.assertEqual(
            [phase for phase, _completed, _total in progress],
            ["arp_cache", "scanner_cache", "finalizing"],
        )

    def test_remote_vlans_are_not_pinged_for_arp(self) -> None:
        mac = "02:44:55:66:77:99"
        with (
            patch("lantopo.arp_discovery.read_arp_cache", return_value=({}, [])),
            patch(
                "lantopo.arp_discovery.read_advanced_ip_scanner_cache",
                return_value=({}, {}, []),
            ),
            patch("lantopo.arp_discovery._ping") as ping,
        ):
            _table, _names, errors, stats = discover_ip_mac(
                ["198.51.100.0/30"],
                target_macs={mac},
                local_networks=["192.0.2.0/24"],
            )

        ping.assert_not_called()
        self.assertEqual(stats.skipped_remote_targets, 2)
        self.assertEqual(stats.unresolved_target_macs, 1)
        self.assertTrue(errors)

    def test_scanner_hostname_replaces_only_a_placeholder_terminal_name(self) -> None:
        terminal = Node(
            id="terminal",
            name="02:44:55:66:77:99",
            metadata={
                "device_class": "terminal",
                "mac_address": "02:44:55:66:77:99",
            },
        )
        switch = Node(
            id="switch",
            name="Access-SW-01",
            metadata={
                "device_class": "network",
                "mac_address": "02:44:55:66:77:88",
            },
        )
        named_terminal = Node(
            id="named-terminal",
            name="Reception-PC",
            metadata={
                "device_class": "terminal",
                "mac_address": "02:44:55:66:77:77",
            },
        )
        topology = Topology(nodes=[terminal, switch, named_terminal])

        ip_updates, name_updates = apply_ip_mac_to_topology(
            topology,
            {
                "02:44:55:66:77:99": "192.0.2.25",
                "02:44:55:66:77:88": "192.0.2.10",
                "02:44:55:66:77:77": "192.0.2.30",
            },
            {
                "02:44:55:66:77:99": "workstation-25",
                "02:44:55:66:77:88": "cached-switch-name",
                "02:44:55:66:77:77": "cached-reception-name",
            },
        )

        self.assertEqual(ip_updates, 3)
        self.assertEqual(name_updates, 3)
        self.assertEqual(terminal.name, "workstation-25")
        self.assertEqual(terminal.metadata["hostname"], "workstation-25")
        self.assertEqual(switch.name, "Access-SW-01")
        self.assertEqual(named_terminal.name, "Reception-PC")


if __name__ == "__main__":
    unittest.main()

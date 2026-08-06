from __future__ import annotations

import unittest

from lantopo.arp_discovery import _expand_networks, apply_arp_to_topology
from lantopo.models import Node, Topology


class ArpTests(unittest.TestCase):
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

        self.assertEqual(updated, 1)
        self.assertEqual(manual.ip, "192.0.2.10")
        self.assertEqual(discovered.ip, "192.0.2.20")


if __name__ == "__main__":
    unittest.main()

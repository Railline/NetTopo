from __future__ import annotations

import unittest

from lantopo.models import Link, Node, Topology
from lantopo.monitoring import CounterSample, _monitor_plan, rates_from_samples


class MonitoringPlanTests(unittest.TestCase):
    def test_shared_interface_is_polled_once_for_multiple_links(self) -> None:
        switch = Node(id="switch", ip="192.0.2.1")
        terminals = [Node(id=f"terminal-{index}") for index in range(3)]
        links = [
            Link(
                id=f"link-{index}",
                source=switch.id,
                target=terminal.id,
                metadata={"source_if_index": "24"},
            )
            for index, terminal in enumerate(terminals)
        ]
        topology = Topology(nodes=[switch, *terminals], links=links)

        endpoints_by_link, links_by_endpoint = _monitor_plan(topology)

        self.assertEqual(len(endpoints_by_link), 3)
        self.assertEqual(set(links_by_endpoint), {("192.0.2.1", "24")})
        self.assertEqual(links_by_endpoint[("192.0.2.1", "24")], {"link-0", "link-1", "link-2"})

    def test_only_confirmed_oper_down_is_reported_offline(self) -> None:
        rates, samples, offline = rates_from_samples(
            {"down": CounterSample(1.0, 10, 10)},
            {
                "up": (20, 20, True),
                "down": (20, 20, False),
            },
        )

        self.assertEqual(offline, {"down"})
        self.assertIn("up", samples)
        self.assertNotIn("down", samples)
        self.assertNotIn("down", rates)


if __name__ == "__main__":
    unittest.main()

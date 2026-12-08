from __future__ import annotations

import unittest
from math import hypot

from lantopo.layout import auto_layout
from lantopo.models import Link, Node, Topology


class LayoutTests(unittest.TestCase):
    def test_chain_of_access_switches_has_compact_distinct_branches(self):
        nodes, links = [], []
        for i, count in enumerate([5, 7, 9, 13, 16, 19, 22]):
            switch = Node(id=f"switch-{i}", name=f"Switch {i}")
            nodes.append(switch)
            if i:
                links.append(Link(source=f"switch-{i - 1}", target=switch.id))
            for j in range(count):
                pc = Node(id=f"pc-{i}-{j}", role="endpoint", metadata={"node_width": 210})
                links.append(Link(source=switch.id, target=pc.id, source_port=f"Gi1/0/{j + 1}"))
                nodes.append(pc)
        topo = Topology(nodes=nodes, links=links)
        auto_layout(topo)
        self.assertEqual(_overlap_count(topo), 0)
        width = max(n.x for n in nodes) - min(n.x for n in nodes)
        height = max(n.y for n in nodes) - min(n.y for n in nodes)
        self.assertLess(max(width, height) / min(width, height), 2)
        by_id = {n.id: n for n in nodes}
        switches = [n for n in nodes if n.role == "access"]
        for link in links:
            pc = by_id[link.target]
            if pc.role == "endpoint":
                nearest = min(switches, key=lambda sw: hypot(sw.x - pc.x, sw.y - pc.y))
                self.assertEqual(nearest.id, link.source)
        before = [(n.x, n.y) for n in nodes]
        auto_layout(topo)
        self.assertEqual(before, [(n.x, n.y) for n in nodes])

    def test_large_branch_groups_with_redundant_links_and_wide_nodes(self):
        nodes = [Node(id=f"s{i}", metadata={"node_width": 1100}) for i in range(9)]
        links = [Link(source="s0", target=n.id) for n in nodes[1:]]
        links.append(Link(source="s2", target="s3"))
        for i in range(1, 9):
            for j in range(22):
                nodes.append(Node(id=f"pc{i}-{j}", role="endpoint"))
                links.append(Link(source=f"s{i}", target=nodes[-1].id))
        nodes.append(Node(id="isolated"))
        topo = Topology(nodes=nodes, links=links)
        auto_layout(topo)
        self.assertEqual(_overlap_count(topo), 0)
        self.assertEqual(len(topo.links), 185)

    def test_large_hub_is_stable_and_has_no_overlap(self) -> None:
        nodes = [
            Node(
                id="core",
                name="Core",
                role="core",
                metadata={"node_width": 340, "node_height": 170},
            )
        ]
        nodes.extend(
            Node(
                id=f"edge-{index}",
                name=f"Edge {index:02d}",
                metadata={"node_width": 170 + index % 4 * 55, "node_height": 132},
            )
            for index in range(48)
        )
        topology = Topology(
            nodes=nodes,
            links=[Link(source="core", target=f"edge-{index}") for index in range(48)],
        )

        auto_layout(topology)
        first_positions = {node.id: (node.x, node.y) for node in topology.nodes}
        self.assertEqual(_overlap_count(topology), 0)

        auto_layout(topology)
        second_positions = {node.id: (node.x, node.y) for node in topology.nodes}
        self.assertEqual(first_positions, second_positions)

    def test_layered_tree_and_isolated_nodes_do_not_overlap(self) -> None:
        nodes = [
            Node(
                id=f"node-{index}",
                name=f"Node {index:02d}",
                role="core" if index == 0 else "access",
                metadata={"node_width": 170 + index % 5 * 45},
            )
            for index in range(31)
        ]
        nodes.extend(Node(id=f"isolated-{index}", name=f"Isolated {index}") for index in range(8))
        topology = Topology(
            nodes=nodes,
            links=[
                Link(source=f"node-{(index - 1) // 2}", target=f"node-{index}")
                for index in range(1, 31)
            ],
        )

        auto_layout(topology)

        self.assertEqual(_overlap_count(topology), 0)
        self.assertTrue(all(node.x >= 0 and node.y >= 0 for node in topology.nodes))

    def test_hub_radius_accounts_for_long_port_labels(self) -> None:
        short = _hub_topology("gi1", "gi2")
        long = _hub_topology(
            "GigabitEthernet1/0/47-long-local-label",
            "GigabitEthernet1/0/48-long-remote-label",
        )

        auto_layout(short)
        auto_layout(long)

        self.assertGreater(_first_edge_distance(long), _first_edge_distance(short) + 100)


def _overlap_count(topology: Topology) -> int:
    rectangles = [_node_rectangle(node) for node in topology.nodes]
    return sum(
        1
        for index, first in enumerate(rectangles)
        for second in rectangles[index + 1:]
        if first[0] < second[2]
        and first[2] > second[0]
        and first[1] < second[3]
        and first[3] > second[1]
    )


def _node_rectangle(node: Node) -> tuple[float, float, float, float]:
    width = float(node.metadata.get("node_width", 170))
    height = float(node.metadata.get("node_height", 132))
    return (
        node.x - width / 2,
        node.y - height / 2,
        node.x + width / 2,
        node.y + height / 2,
    )


def _hub_topology(source_port: str, target_port: str) -> Topology:
    nodes = [Node(id="core", role="core")]
    nodes.extend(Node(id=f"edge-{index}") for index in range(8))
    links = [
        Link(
            source="core",
            target=f"edge-{index}",
            source_port=source_port,
            target_port=target_port,
        )
        for index in range(8)
    ]
    return Topology(nodes=nodes, links=links)


def _first_edge_distance(topology: Topology) -> float:
    core = topology.node_by_id("core")
    edge = topology.node_by_id("edge-0")
    assert core is not None and edge is not None
    return hypot(edge.x - core.x, edge.y - core.y)


if __name__ == "__main__":
    unittest.main()

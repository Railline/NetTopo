import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QPainterPath
from PySide6.QtWidgets import QApplication

from lantopo.models import Link, Node, Topology
from lantopo.ui.canvas import TopologyScene


class CanvasGeometryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def test_rotated_port_labels_stay_outside_endpoint_nodes(self) -> None:
        for target_x, target_y in ((0, 700), (700, 0), (700, 700), (-700, 700)):
            with self.subTest(target=(target_x, target_y)):
                source = Node(
                    id="source",
                    name="Source",
                    x=0,
                    y=0,
                    metadata={"device_class": "network", "node_width": 420, "node_height": 190},
                )
                target = Node(
                    id="target",
                    name="Target",
                    x=target_x,
                    y=target_y,
                    metadata={"device_class": "network", "node_width": 330, "node_height": 170},
                )
                link = Link(
                    id="link",
                    source=source.id,
                    target=target.id,
                    source_port="GigabitEthernet25",
                    target_port="GigabitEthernet48",
                )
                scene = TopologyScene()
                scene.set_topology(Topology(nodes=[source, target], links=[link]))
                item = scene.link_items[link.id]

                self.assertFalse(_items_intersect(item.source_label, scene.node_items[source.id]))
                self.assertFalse(_items_intersect(item.target_label, scene.node_items[target.id]))

    def test_hidden_categories_are_not_materialized(self) -> None:
        network = Node(id="network", metadata={"device_class": "network"})
        terminal = Node(id="terminal", role="endpoint", metadata={"device_class": "terminal"})
        topology = Topology(
            nodes=[network, terminal],
            links=[Link(source=network.id, target=terminal.id)],
        )
        scene = TopologyScene()
        scene.set_filters(True, False, False)
        scene.set_topology(topology)

        self.assertEqual(set(scene.node_items), {network.id})
        self.assertEqual(scene.link_items, {})

    def test_labels_from_the_same_short_link_do_not_overlap(self) -> None:
        source = Node(id="source", x=0, y=0, metadata={"device_class": "network"})
        target = Node(id="target", x=470, y=0, metadata={"device_class": "network"})
        link = Link(
            id="link",
            source=source.id,
            target=target.id,
            source_port="GigabitEthernet1/0/47-long-label",
            target_port="GigabitEthernet1/0/48-long-label",
        )
        scene = TopologyScene()
        scene.set_topology(Topology(nodes=[source, target], links=[link]))
        item = scene.link_items[link.id]

        self.assertFalse(_items_intersect(item.source_label, item.target_label))

    def test_hex_port_label_is_decoded_for_display(self) -> None:
        source = Node(id="source", x=0, y=0, metadata={"device_class": "network"})
        target = Node(id="target", x=700, y=0, metadata={"device_class": "network"})
        link = Link(
            id="link",
            source=source.id,
            target=target.id,
            source_port="0x4769676162697445746865726e65743130",
        )
        scene = TopologyScene()
        scene.set_topology(Topology(nodes=[source, target], links=[link]))

        self.assertEqual(scene.link_items[link.id].source_label.toPlainText(), "GigabitEthernet10")

    def test_targeted_node_refresh_keeps_scene_items_alive(self) -> None:
        source = Node(id="source", name="PC", x=0, y=0, metadata={"device_class": "terminal"})
        target = Node(id="target", name="Switch", x=700, y=0, metadata={"device_class": "network"})
        link = Link(id="link", source=source.id, target=target.id, source_port="eth0")
        scene = TopologyScene()
        scene.set_topology(Topology(nodes=[source, target], links=[link]))
        source_item = scene.node_items[source.id]
        link_item = scene.link_items[link.id]
        original_width = source_item.width

        source.name = "A-very-long-workstation-name-from-the-passive-cache"
        source.ip = "192.0.2.25"
        scene.refresh_nodes({source.id})

        self.assertIs(scene.node_items[source.id], source_item)
        self.assertIs(scene.link_items[link.id], link_item)
        self.assertGreater(source_item.width, original_width)


def _items_intersect(first, second) -> bool:
    first_path = QPainterPath()
    first_path.addPolygon(first.mapToScene(first.boundingRect()))
    second_path = QPainterPath()
    second_path.addPolygon(second.mapToScene(second.boundingRect()))
    return first_path.intersects(second_path)


if __name__ == "__main__":
    unittest.main()

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from lantopo.models import Topology
from lantopo.project_io import load_project, save_project


class ModelCompatibilityTests(unittest.TestCase):
    def test_unknown_and_invalid_json_fields_are_tolerated(self) -> None:
        topology = Topology.from_dict(
            {
                "name": "Compatibility",
                "future_field": True,
                "metadata": [],
                "nodes": [
                    {
                        "id": "node-1",
                        "name": "Switch",
                        "x": "invalid",
                        "metadata": [],
                        "future_node_field": "ignored",
                        "interfaces": [{"name": "gi1", "future_interface_field": 1}],
                    }
                ],
                "links": [
                    {
                        "id": "link-1",
                        "source": "node-1",
                        "target": "missing",
                        "metadata": [],
                        "future_link_field": "ignored",
                    }
                ],
            }
        )

        self.assertEqual(topology.name, "Compatibility")
        self.assertEqual(topology.metadata, {})
        self.assertEqual(topology.nodes[0].x, 120.0)
        self.assertEqual(topology.nodes[0].interfaces[0].name, "gi1")
        self.assertEqual(topology.links[0].metadata, {})

    def test_project_round_trip_uses_a_complete_json_file(self) -> None:
        topology = Topology.from_dict({"name": "Round trip", "nodes": [], "links": []})
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "topology.json"

            save_project(path, topology)
            loaded = load_project(path)

            self.assertEqual(loaded.name, topology.name)
            self.assertFalse(list(path.parent.glob("*.tmp")))

    def test_transient_monitoring_state_is_not_persisted(self) -> None:
        topology = Topology.from_dict(
            {
                "nodes": [],
                "links": [
                    {
                        "id": "link-1",
                        "metadata": {
                            "offline": True,
                            "traffic": "12 Mb/s",
                            "monitor_state": "down",
                            "source_if_index": "17",
                        },
                    }
                ],
            }
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "topology.json"
            save_project(path, topology)
            raw = path.read_text(encoding="utf-8")
            loaded = load_project(path)

        self.assertNotIn('"offline"', raw)
        self.assertNotIn('"traffic"', raw)
        self.assertNotIn('"monitor_state"', raw)
        self.assertEqual(loaded.links[0].metadata, {"source_if_index": "17"})
        self.assertTrue(topology.links[0].metadata["offline"])


if __name__ == "__main__":
    unittest.main()

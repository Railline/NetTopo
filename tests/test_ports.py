import unittest

from lantopo.ports import port_key


class PortNormalizationTests(unittest.TestCase):
    def test_long_and_short_interface_names_match(self) -> None:
        self.assertEqual(port_key("GigabitEthernet 1/0/24"), "gi1/0/24")
        self.assertEqual(port_key("gi1/0/24"), "gi1/0/24")
        self.assertEqual(port_key("TenGigabitEthernet1/1"), "te1/1")
        self.assertEqual(port_key("Port-Channel 12"), "po12")


if __name__ == "__main__":
    unittest.main()

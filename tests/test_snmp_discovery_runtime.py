from __future__ import annotations

import asyncio
import sys
import types
import unittest
from unittest.mock import patch

from lantopo.snmp_discovery import (
    SnmpConfig,
    _discovery_target_budget,
    describe_snmp_error,
    discover,
)


class _Value:
    def __init__(self, value: str) -> None:
        self.value = value

    def prettyPrint(self) -> str:
        return self.value


class _BlankSnmpError:
    def __str__(self) -> str:
        return ""


class _TransportTarget:
    create_calls: list[dict[str, object]] = []

    @classmethod
    async def create(cls, _address: tuple[str, int], **kwargs: object) -> object:
        cls.create_calls.append(kwargs)
        return object()


class _UsmUserData:
    calls: list[tuple[tuple[object, ...], dict[str, object]]] = []

    def __init__(self, *args: object, **kwargs: object) -> None:
        self.calls.append((args, kwargs))


class SnmpDiscoveryRuntimeTests(unittest.TestCase):
    def setUp(self) -> None:
        _TransportTarget.create_calls.clear()
        _UsmUserData.calls.clear()

    def test_target_budget_allows_large_switch_tables_but_stays_bounded(self) -> None:
        self.assertEqual(_discovery_target_budget(SnmpConfig([], target_timeout=30.0)), 60.0)
        self.assertEqual(_discovery_target_budget(SnmpConfig([], target_timeout=900.0)), 900.0)
        self.assertEqual(_discovery_target_budget(SnmpConfig([], target_timeout=9000.0)), 7200.0)

    def test_blank_snmp_error_always_has_a_readable_fallback(self) -> None:
        self.assertEqual(
            describe_snmp_error(_BlankSnmpError()),
            "Erreur SNMP sans détail (_BlankSnmpError).",
        )

    def test_common_v3_authentication_error_is_actionable(self) -> None:
        self.assertIn("mot de passe", describe_snmp_error("Wrong SNMP PDU digest"))

    def test_v3_system_data_survives_an_extended_collection_timeout(self) -> None:
        fake = self._fake_pysnmp_module()
        config = SnmpConfig(
            targets=["192.0.2.254"],
            version="v3",
            username="test-user",
            auth_key="auth-secret",
            privacy_key="privacy-secret",
            auth_protocol="SHA",
            privacy_protocol="AES128",
            timeout=1.5,
        )

        with patch.dict(sys.modules, {"pysnmp.hlapi.v3arch.asyncio": fake}), patch(
            "lantopo.snmp_discovery._discovery_target_budget",
            return_value=0.01,
        ):
            nodes, errors = discover(config)

        self.assertEqual(len(nodes), 1)
        node = nodes[0]
        self.assertEqual(node.ip, "192.0.2.254")
        self.assertEqual(node.name, "ACCESS-SW-01")
        self.assertEqual(node.model, "Example Switch")
        self.assertEqual(node.metadata["mac_address"], "00:11:22:33:44:55")
        self.assertFalse(node.metadata["snmp_collection_complete"])
        self.assertEqual(node.metadata["snmp_collection_stage"], "identity")
        self.assertEqual(node.metadata["snmp_profile"]["target_timeout"], 900.0)
        self.assertNotIn("lldp_neighbors", node.metadata)
        self.assertEqual(len(errors), 1)
        self.assertIn("192.0.2.254", errors[0])
        self.assertEqual(_TransportTarget.create_calls[0]["retries"], 1)

        args, kwargs = _UsmUserData.calls[0]
        self.assertEqual(args, ("test-user", "auth-secret", "privacy-secret"))
        self.assertIs(kwargs["authProtocol"], fake.usmHMACSHAAuthProtocol)
        self.assertIs(kwargs["privProtocol"], fake.usmAesCfb128Protocol)

    def test_successful_collection_is_marked_complete(self) -> None:
        fake = self._fake_pysnmp_module(walk_delay=0.0)
        config = SnmpConfig(
            targets=["192.0.2.254"],
            version="v3",
            username="test-user",
            auth_key="auth-secret",
            privacy_key="privacy-secret",
        )

        with patch.dict(sys.modules, {"pysnmp.hlapi.v3arch.asyncio": fake}):
            nodes, errors = discover(config)

        self.assertEqual(errors, [])
        self.assertEqual(len(nodes), 1)
        self.assertTrue(nodes[0].metadata["snmp_collection_complete"])
        self.assertEqual(nodes[0].metadata["snmp_collection_stage"], "complete")
        self.assertEqual(nodes[0].metadata["lldp_neighbors"], [])
        self.assertEqual(nodes[0].metadata["mac_table"], [])

    @staticmethod
    def _fake_pysnmp_module(walk_delay: float = 0.05) -> types.ModuleType:
        module = types.ModuleType("pysnmp.hlapi.v3arch.asyncio")
        module.usmNoAuthProtocol = object()
        module.usmHMACMD5AuthProtocol = object()
        module.usmHMACSHAAuthProtocol = object()
        module.usmHMAC128SHA224AuthProtocol = object()
        module.usmHMAC192SHA256AuthProtocol = object()
        module.usmHMAC256SHA384AuthProtocol = object()
        module.usmHMAC384SHA512AuthProtocol = object()
        module.usmNoPrivProtocol = object()
        module.usmDESPrivProtocol = object()
        module.usm3DESEDEPrivProtocol = object()
        module.usmAesCfb128Protocol = object()
        module.usmAesCfb192Protocol = object()
        module.usmAesCfb256Protocol = object()
        module.CommunityData = lambda *args, **kwargs: (args, kwargs)
        module.ContextData = object
        module.ObjectIdentity = lambda value: value
        module.ObjectType = lambda value: value
        module.SnmpEngine = object
        module.UdpTransportTarget = _TransportTarget
        module.UsmUserData = _UsmUserData

        async def get_cmd(*args: object) -> tuple[None, int, int, list[tuple[object, _Value]]]:
            object_count = max(0, len(args) - 4)
            if object_count == 3:
                return None, 0, 0, [
                    (object(), _Value("ACCESS-SW-01")),
                    (object(), _Value("Example Switch")),
                    (object(), _Value("Test lab")),
                ]
            return None, 0, 0, [(object(), _Value("0x001122334455"))]

        def bulk_walk_cmd(*_args: object, **_kwargs: object):
            async def delayed_responses():
                await asyncio.sleep(walk_delay)
                if False:
                    yield None

            return delayed_responses()

        module.get_cmd = get_cmd
        module.bulk_walk_cmd = bulk_walk_cmd
        return module


if __name__ == "__main__":
    unittest.main()

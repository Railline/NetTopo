from __future__ import annotations

import asyncio
import sys
import types
import unittest
from unittest.mock import patch

from lantopo.snmp_discovery import (
    DOT1Q_TP_FDB_PORT,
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

    def test_one_new_v3_session_only_for_timing_error(self):
        timing = "SNMP message timing parameters not in windows of trust"
        for version, indications, attempts, ok in (
            ("v3", [timing], 2, True),
            ("v3", [timing, timing], 2, False),
            ("v3", ["No SNMP response received before timeout"], 1, False),
            ("v2c", [timing], 1, False),
        ):
            with self.subTest(version=version, indications=indications):
                fake = self._fake_pysnmp_module(walk_delay=0)
                original = fake.get_cmd
                engines = []
                pending = iter(indications)

                async def get(engine, *args):
                    if len(args) == 6:
                        engines.append(engine)
                        if indication := next(pending, None):
                            return indication, 0, 0, []
                    return await original(engine, *args)

                fake.get_cmd = get
                with patch.dict(sys.modules, {"pysnmp.hlapi.v3arch.asyncio": fake}):
                    nodes, errors = discover(SnmpConfig(["192.0.2.1"], version=version))
                self.assertEqual(len(set(engines)), attempts)
                self.assertEqual(len(engines), attempts)
                self.assertEqual(bool(nodes), ok)
                self.assertEqual(bool(errors), not ok)

    def test_table_resync_restarts_only_the_failed_column(self):
        fake = self._fake_pysnmp_module(walk_delay=0)
        walks = []

        async def walk(engine, auth, transport, context, nonrep, reps, root, **kwargs):
            walks.append((engine, root))
            if len(walks) == 1:
                yield "notInTimeWindow", 0, 0, []

        fake.bulk_walk_cmd = walk
        with patch.dict(sys.modules, {"pysnmp.hlapi.v3arch.asyncio": fake}):
            nodes, errors = discover(SnmpConfig(["192.0.2.1"], version="v3"))
        self.assertEqual(errors, [])
        self.assertEqual(len(nodes), 1)
        self.assertTrue(nodes[0].metadata["snmp_collection_complete"])
        self.assertEqual(walks[0][1], walks[1][1])
        self.assertIsNot(walks[0][0], walks[1][0])

    def test_partial_vlan_fdb_requires_successful_single_step_fallback(self):
        prefix = tuple(map(int, DOT1Q_TP_FDB_PORT.split(".")))
        for fail in (True, False):
            with self.subTest(fail=fail):
                fake = self._fake_pysnmp_module(walk_delay=0)
                retried = []

                async def bulk(*args, **kwargs):
                    if args[-1] == DOT1Q_TP_FDB_PORT:
                        yield None, 0, 0, [(prefix + (7, 2, 0, 0, 0, 0, 1), _Value("3"))]
                        yield "timeout", 0, 0, []

                async def single(*args, **kwargs):
                    retried.append(args[-1])
                    for last in (1, 2):
                        yield None, 0, 0, [(prefix + (7, 2, 0, 0, 0, 0, last), _Value("3"))]
                    if fail:
                        yield "timeout", 0, 0, []

                fake.bulk_walk_cmd, fake.walk_cmd = bulk, single
                with patch.dict(sys.modules, {"pysnmp.hlapi.v3arch.asyncio": fake}):
                    nodes, errors = discover(SnmpConfig(["192.0.2.1"]))
                self.assertEqual(errors, [])
                self.assertEqual(retried, [DOT1Q_TP_FDB_PORT])
                self.assertEqual(nodes[0].metadata["mac_table_complete"], not fail)
                self.assertEqual(nodes[0].metadata["mac_table_count"], 2)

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
        module.walk_cmd = bulk_walk_cmd
        return module


if __name__ == "__main__":
    unittest.main()

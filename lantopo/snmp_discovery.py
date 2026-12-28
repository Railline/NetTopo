from __future__ import annotations

import asyncio
from dataclasses import dataclass
from ipaddress import ip_address
import re
from typing import Any, Callable

from lantopo.i18n import tr
from lantopo.models import Link, Node, Topology, class_for_role
from lantopo.oui import normalize_mac, vendor_for_mac
from lantopo.ports import port_key
from lantopo.vlans import EGRESS, UNTAGGED, VLAN_FDB, VLAN_NAME, vlan_inventory


SYS_DESCR = "1.3.6.1.2.1.1.1.0"
SYS_NAME = "1.3.6.1.2.1.1.5.0"
SYS_LOCATION = "1.3.6.1.2.1.1.6.0"
DOT1D_BASE_BRIDGE_ADDRESS = "1.3.6.1.2.1.17.1.1.0"
IF_NAME = "1.3.6.1.2.1.31.1.1.1.1"
IF_PHYS_ADDRESS = "1.3.6.1.2.1.2.2.1.6"
IF_HIGH_SPEED = "1.3.6.1.2.1.31.1.1.1.15"
IF_HC_IN_OCTETS = "1.3.6.1.2.1.31.1.1.1.6"
IF_HC_OUT_OCTETS = "1.3.6.1.2.1.31.1.1.1.10"
IF_DESCR = "1.3.6.1.2.1.2.2.1.2"
IP_NET_TO_MEDIA_PHYS = "1.3.6.1.2.1.4.22.1.2"
IP_NET_TO_MEDIA_NET = "1.3.6.1.2.1.4.22.1.3"
DOT1D_BASE_PORT_IF_INDEX = "1.3.6.1.2.1.17.1.4.1.2"
DOT1D_TP_FDB_ADDRESS = "1.3.6.1.2.1.17.4.3.1.1"
DOT1D_TP_FDB_PORT = "1.3.6.1.2.1.17.4.3.1.2"
DOT1D_TP_FDB_STATUS = "1.3.6.1.2.1.17.4.3.1.3"
DOT1Q_TP_FDB_PORT = "1.3.6.1.2.1.17.7.1.2.2.1.2"
DOT1Q_TP_FDB_STATUS = "1.3.6.1.2.1.17.7.1.2.2.1.3"
LLDP_LOC_PORT_ID = "1.0.8802.1.1.2.1.3.7.1.3"
LLDP_LOC_PORT_DESC = "1.0.8802.1.1.2.1.3.7.1.4"
LLDP_REM_CHASSIS_ID = "1.0.8802.1.1.2.1.4.1.1.5"
LLDP_REM_PORT_ID = "1.0.8802.1.1.2.1.4.1.1.7"
LLDP_REM_PORT_DESC = "1.0.8802.1.1.2.1.4.1.1.8"
LLDP_REM_SYS_NAME = "1.0.8802.1.1.2.1.4.1.1.9"
LLDP_REM_SYS_CAP_ENABLED = "1.0.8802.1.1.2.1.4.1.1.12"
CDP_CACHE_ADDRESS = "1.3.6.1.4.1.9.9.23.1.2.1.1.4"
CDP_CACHE_DEVICE_ID = "1.3.6.1.4.1.9.9.23.1.2.1.1.6"
CDP_CACHE_DEVICE_PORT = "1.3.6.1.4.1.9.9.23.1.2.1.1.7"


@dataclass
class SnmpConfig:
    targets: list[str]
    version: str = "v2c"
    community: str = "public"
    username: str = ""
    auth_key: str = ""
    privacy_key: str = ""
    auth_protocol: str = "SHA"
    privacy_protocol: str = "AES128"
    timeout: float = 1.5
    target_timeout: float = 900.0
    max_concurrency: int = 16

    def profile(self) -> dict[str, object]:
        return {
            "version": self.version,
            "community": self.community,
            "username": self.username,
            "auth_key": self.auth_key,
            "privacy_key": self.privacy_key,
            "auth_protocol": self.auth_protocol,
            "privacy_protocol": self.privacy_protocol,
            "timeout": self.timeout,
            "target_timeout": self.target_timeout,
            "max_concurrency": self.max_concurrency,
        }


def _discovery_target_budget(config: SnmpConfig) -> float:
    """Bound a full target scan without penalizing switches with large tables."""
    return max(60.0, min(7200.0, float(config.target_timeout)))


class _DiscoverySession:
    """Keep USM rediscovery local to one target and one collection deadline."""

    def __init__(self, factory, version, cancelled):
        self.factory = factory
        self.engine = factory()
        self.v3 = version == "v3"
        self.reopened = False
        self.cancelled = cancelled

    def close(self):
        if close := getattr(self.engine, "close_dispatcher", None):
            close()

    def resync(self, indication):
        if not indication or not self.v3 or self.cancelled():
            return False
        if type(indication).__name__ != "NotInTimeWindow" and str(indication).casefold() not in {
            "notintimewindow", "snmp message timing parameters not in windows of trust"
        }:
            return False
        if self.reopened:
            raise RuntimeError(tr("Fenêtre SNMPv3 invalide : vérifiez les compteurs engineBoots/engineTime du switch."))
        self.reopened = True
        self.close()
        self.engine = self.factory()
        return True


def describe_snmp_error(error: object) -> str:
    """Return a useful message even when PySNMP exposes an empty error object."""
    message = str(error).strip()
    if message:
        normalized = message.casefold()
        known_errors = (
            (
                "unknown usm user",
                "Utilisateur SNMPv3 inconnu ou non autorisé.",
            ),
            (
                "wrong snmp pdu digest",
                "Échec d'authentification SNMPv3 : vérifiez le mot de passe et le protocole d'authentification.",
            ),
            (
                "no snmp response received before timeout",
                "Aucune réponse SNMP reçue avant le délai d'attente.",
            ),
            (
                "decryption error",
                "Échec du déchiffrement SNMPv3 : vérifiez le mot de passe et le protocole de confidentialité.",
            ),
        )
        for marker, readable in known_errors:
            if marker in normalized:
                return tr(readable)
        return message
    error_type = type(error).__name__ or "UnknownError"
    return tr("Erreur SNMP sans détail ({type}).", type=error_type)


def discover(
    config: SnmpConfig,
    progress_callback: Callable[[str], None] | None = None,
    cancelled: Callable[[], bool] | None = None,
) -> tuple[list[Node], list[str]]:
    try:
        from pysnmp.hlapi.v3arch.asyncio import (  # type: ignore
            CommunityData,
            ContextData,
            ObjectIdentity,
            ObjectType,
            SnmpEngine,
            UdpTransportTarget,
            UsmUserData,
            bulk_walk_cmd,
            walk_cmd,
            get_cmd,
            usm3DESEDEPrivProtocol,
            usmAesCfb128Protocol,
            usmAesCfb192Protocol,
            usmAesCfb256Protocol,
            usmDESPrivProtocol,
            usmHMAC128SHA224AuthProtocol,
            usmHMAC192SHA256AuthProtocol,
            usmHMAC256SHA384AuthProtocol,
            usmHMAC384SHA512AuthProtocol,
            usmHMACMD5AuthProtocol,
            usmHMACSHAAuthProtocol,
            usmNoAuthProtocol,
            usmNoPrivProtocol,
        )
    except ImportError:
        return [], [tr("La dépendance pysnmp n'est pas installée.")]

    nodes: list[Node] = []
    errors: list[str] = []
    walk_cache: dict[tuple[Any, str], dict[tuple[int, ...], str]] = {}
    incomplete_columns: set[tuple[Any, str]] = set()

    def should_cancel() -> bool:
        return bool(cancelled and cancelled())

    def auth_protocol_value() -> Any:
        values = {
            "NONE": usmNoAuthProtocol,
            "MD5": usmHMACMD5AuthProtocol,
            "SHA": usmHMACSHAAuthProtocol,
            "SHA1": usmHMACSHAAuthProtocol,
            "SHA224": usmHMAC128SHA224AuthProtocol,
            "SHA256": usmHMAC192SHA256AuthProtocol,
            "SHA384": usmHMAC256SHA384AuthProtocol,
            "SHA512": usmHMAC384SHA512AuthProtocol,
        }
        if not config.auth_key:
            return usmNoAuthProtocol
        return values.get(config.auth_protocol.upper(), usmHMACSHAAuthProtocol)

    def privacy_protocol_value() -> Any:
        values = {
            "NONE": usmNoPrivProtocol,
            "DES": usmDESPrivProtocol,
            "3DES": usm3DESEDEPrivProtocol,
            "AES": usmAesCfb128Protocol,
            "AES128": usmAesCfb128Protocol,
            "AES192": usmAesCfb192Protocol,
            "AES256": usmAesCfb256Protocol,
        }
        if not config.privacy_key:
            return usmNoPrivProtocol
        return values.get(config.privacy_protocol.upper(), usmAesCfb128Protocol)

    def auth_data() -> Any:
        if config.version == "v2c":
            return CommunityData(config.community, mpModel=1)
        return UsmUserData(
            config.username,
            config.auth_key or None,
            config.privacy_key or None,
            authProtocol=auth_protocol_value(),
            privProtocol=privacy_protocol_value(),
        )

    def oid_startswith(oid: Any, root: str) -> bool:
        oid_text = ".".join(str(part) for part in tuple(oid))
        return oid_text.startswith(root + ".") or oid_text == root

    def oid_suffix(oid: Any, root: str) -> tuple[int, ...]:
        oid_parts = tuple(int(part) for part in tuple(oid))
        root_parts = tuple(int(part) for part in root.split("."))
        return oid_parts[len(root_parts):]

    async def session_get(session, *args):
        while True:
            response = await get_cmd(session.engine, *args)
            if not session.resync(response[0]):
                return response

    async def walk_oid(
        engine: Any,
        auth: Any,
        transport: Any,
        root: str,
        max_rows: int = 5000,
        single_step: bool = False,
    ) -> dict[tuple[int, ...], str]:
        cache_key = (engine, root)
        cached = walk_cache.get(cache_key)
        if cached is not None:
            return cached
        values: dict[tuple[int, ...], str] = {}
        previous_oid: tuple[int, ...] | None = None
        max_repetitions = 25
        max_calls = max(2, (max_rows + max_repetitions - 1) // max_repetitions + 2)
        max_calls = min(max_rows + 1, 512) if single_step else max_calls
        walk = walk_cmd if single_step else bulk_walk_cmd
        responses = walk(
            engine.engine,
            auth,
            transport,
            ContextData(),
            *(() if single_step else (0, max_repetitions)),
            ObjectType(ObjectIdentity(root)),
            lexicographicMode=False,
            lookupMib=False,
            maxCalls=max_calls,
        )
        calls = 0
        async for error_indication, error_status, _error_index, var_binds in responses:
            calls += 1
            if should_cancel():
                incomplete_columns.add(cache_key)
                walk_cache[cache_key] = values
                return values
            if error_indication or error_status:
                if engine.resync(error_indication):
                    # Discard partial rows and restart this column, not the entire scan.
                    return await walk_oid(engine, auth, transport, root, max_rows, single_step)
                if not single_step and root in {DOT1D_TP_FDB_PORT, DOT1Q_TP_FDB_PORT}:
                    return await walk_oid(engine, auth, transport, root, max_rows, True)
                incomplete_columns.add(cache_key)
                break
            for oid, value in var_binds:
                oid_tuple = tuple(int(part) for part in tuple(oid))
                if previous_oid is not None and oid_tuple <= previous_oid:
                    if not single_step and root in {DOT1D_TP_FDB_PORT, DOT1Q_TP_FDB_PORT}:
                        return await walk_oid(engine, auth, transport, root, max_rows, True)
                    incomplete_columns.add(cache_key)
                    walk_cache[cache_key] = values
                    return values
                previous_oid = oid_tuple
                if not oid_startswith(oid, root):
                    walk_cache[cache_key] = values
                    return values
                values[oid_suffix(oid, root)] = (
                    value.asOctets().hex() if root in {EGRESS, UNTAGGED} else value.prettyPrint()
                )
                if len(values) >= max_rows:
                    incomplete_columns.add(cache_key)
                    walk_cache[cache_key] = values
                    return values
        if calls >= max_calls:
            incomplete_columns.add(cache_key)
        walk_cache[cache_key] = values
        return values

    async def query_lldp_neighbors(
        engine: Any,
        auth: Any,
        transport: Any,
    ) -> tuple[list[dict[str, str]], str]:
        interface_speeds = await query_interface_speeds(engine, auth, transport)
        local_port_ids = await walk_oid(engine, auth, transport, LLDP_LOC_PORT_ID)
        local_port_descs = await walk_oid(engine, auth, transport, LLDP_LOC_PORT_DESC)
        rem_chassis_ids = await walk_oid(engine, auth, transport, LLDP_REM_CHASSIS_ID)
        rem_names = await walk_oid(engine, auth, transport, LLDP_REM_SYS_NAME)
        rem_caps = await walk_oid(engine, auth, transport, LLDP_REM_SYS_CAP_ENABLED)
        rem_ports = await walk_oid(engine, auth, transport, LLDP_REM_PORT_ID)
        rem_port_descs = await walk_oid(engine, auth, transport, LLDP_REM_PORT_DESC)

        neighbors: list[dict[str, str]] = []
        neighbor_indexes = set(rem_chassis_ids) | set(rem_names) | set(rem_ports) | set(rem_port_descs)
        for index in neighbor_indexes:
            if len(index) < 3:
                continue
            remote_name = _decode_snmp_text(rem_names.get(index, ""))
            chassis_id = normalize_mac(decode_snmp_identifier(rem_chassis_ids.get(index, "")))
            local_port_num = (index[-2],)
            local_port = _decode_snmp_text(
                local_port_descs.get(local_port_num)
                or local_port_ids.get(local_port_num)
                or str(index[-2])
            )
            remote_port = decode_snmp_identifier(
                rem_port_descs.get(index) or rem_ports.get(index) or ""
            )
            speed = interface_speeds.get(_port_key(local_port), "")
            capabilities = rem_caps.get(index, "")
            device_class = classify_neighbor(remote_name, chassis_id, capabilities, "lldp")
            neighbors.append(
                {
                    "protocol": "lldp",
                    "remote_name": remote_name,
                    "remote_chassis_id": chassis_id,
                    "remote_vendor": vendor_for_mac(chassis_id) if chassis_id else "",
                    "capabilities": capabilities,
                    "device_class": device_class,
                    "local_port": local_port,
                    "remote_port": remote_port,
                    "speed": speed,
                }
            )
        has_local_table = bool(local_port_ids or local_port_descs)
        has_remote_table = bool(
            rem_chassis_ids
            or rem_names
            or rem_caps
            or rem_ports
            or rem_port_descs
        )
        if has_remote_table:
            mib_status = "available"
        elif has_local_table:
            mib_status = "available-empty"
        else:
            mib_status = "unavailable"
        return neighbors, mib_status

    async def query_cdp_neighbors(engine: Any, auth: Any, transport: Any) -> list[dict[str, str]]:
        interface_speeds = await query_interface_speeds(engine, auth, transport)
        if_names = await walk_oid(engine, auth, transport, IF_NAME)
        if_descrs = await walk_oid(engine, auth, transport, IF_DESCR)
        rem_addresses = await walk_oid(engine, auth, transport, CDP_CACHE_ADDRESS)
        rem_names = await walk_oid(engine, auth, transport, CDP_CACHE_DEVICE_ID)
        rem_ports = await walk_oid(engine, auth, transport, CDP_CACHE_DEVICE_PORT)

        neighbors: list[dict[str, str]] = []
        neighbor_indexes = set(rem_addresses) | set(rem_names) | set(rem_ports)
        for index in neighbor_indexes:
            if len(index) < 2:
                continue
            local_if_index = (index[-2],)
            local_port = if_names.get(local_if_index) or if_descrs.get(local_if_index) or str(index[-2])
            speed = interface_speeds.get(str(index[-2]), "") or interface_speeds.get(_port_key(local_port), "")
            neighbors.append(
                {
                    "protocol": "cdp",
                    "remote_name": _decode_snmp_text(rem_names.get(index, "")),
                    "remote_ip": _format_cdp_address(rem_addresses.get(index, "")),
                    "device_class": "network",
                    "local_port": local_port,
                    "remote_port": decode_snmp_identifier(rem_ports.get(index, "")),
                    "speed": speed,
                }
            )
        return neighbors

    async def query_mac_table(engine: Any, auth: Any, transport: Any, metadata: dict) -> list[dict[str, str]]:
        if_names = await walk_oid(engine, auth, transport, IF_NAME)
        if_descrs = await walk_oid(engine, auth, transport, IF_DESCR)
        bridge_to_if = await walk_oid(engine, auth, transport, DOT1D_BASE_PORT_IF_INDEX)
        port_names = {str(k[-1]): if_names.get((int(v),)) or if_descrs.get((int(v),)) or str(k[-1])
                      for k, v in bridge_to_if.items() if k and v.isdigit()}
        tables = [await walk_oid(engine, auth, transport, oid)
                  for oid in (VLAN_NAME, VLAN_FDB, EGRESS, UNTAGGED)]
        catalog, ports, fdb = vlan_inventory(*tables, port_names)
        metadata.update(vlan_catalog=catalog, vlan_ports=ports)
        fdb_addresses = await walk_oid(engine, auth, transport, DOT1D_TP_FDB_ADDRESS)
        fdb_ports = await walk_oid(engine, auth, transport, DOT1D_TP_FDB_PORT)
        fdb_statuses = await walk_oid(engine, auth, transport, DOT1D_TP_FDB_STATUS)
        q_fdb_ports = await walk_oid(engine, auth, transport, DOT1Q_TP_FDB_PORT)
        q_fdb_statuses = await walk_oid(engine, auth, transport, DOT1Q_TP_FDB_STATUS)

        table: list[dict[str, str]] = []
        seen: set[tuple[str, str, str]] = set()
        dot1d_indexes = set(fdb_addresses) | set(fdb_ports)
        for index in dot1d_indexes:
            raw_mac = fdb_addresses.get(index, "")
            bridge_port = fdb_ports.get(index, "")
            if_index = bridge_to_if.get((int(bridge_port),), "") if bridge_port.isdigit() else ""
            if_tuple = (int(if_index),) if if_index.isdigit() else ()
            port_name = if_names.get(if_tuple) or if_descrs.get(if_tuple) or bridge_port
            mac = _mac_from_value_or_index(raw_mac, index)
            row_key = (mac, port_name, "")
            if not mac or row_key in seen:
                continue
            seen.add(row_key)
            table.append(
                {
                    "mac": mac,
                    "vendor": vendor_for_mac(mac),
                    "port": port_name,
                    "vlan": "",
                    "status": fdb_statuses.get(index, ""),
                }
            )
        for index, bridge_port in q_fdb_ports.items():
            if len(index) < 7:
                continue
            vlan = fdb.get(str(index[0]), "")
            mac = ":".join(f"{part:02X}" for part in index[-6:])
            if_index = bridge_to_if.get((int(bridge_port),), "") if bridge_port.isdigit() else ""
            if_tuple = (int(if_index),) if if_index.isdigit() else ()
            port_name = if_names.get(if_tuple) or if_descrs.get(if_tuple) or bridge_port
            row_key = (mac, port_name, vlan)
            if row_key in seen:
                continue
            seen.add(row_key)
            table.append(
                {
                    "mac": mac,
                    "vendor": vendor_for_mac(mac),
                    "port": port_name,
                    "vlan": vlan,
                    "status": q_fdb_statuses.get(index, ""),
                }
            )
        metadata["mac_table_complete"] = (
            any(row["port"] not in {"", "0"} for row in table)
            and all((engine, root) not in incomplete_columns for root in
                    (DOT1D_TP_FDB_PORT, DOT1Q_TP_FDB_PORT))
        )
        return table

    async def query_arp_table(engine: Any, auth: Any, transport: Any) -> dict[str, str]:
        phys = await walk_oid(engine, auth, transport, IP_NET_TO_MEDIA_PHYS)
        nets = await walk_oid(engine, auth, transport, IP_NET_TO_MEDIA_NET)
        arp: dict[str, str] = {}
        for index in set(phys) | set(nets):
            mac = normalize_mac(phys.get(index, ""))
            ip = nets.get(index, "")
            if not ip and len(index) >= 5:
                ip = ".".join(str(part) for part in index[-4:])
            if mac and len(mac) == 17 and ip:
                arp[mac.upper()] = ip
        return arp

    async def query_device_mac(engine: Any, auth: Any, transport: Any) -> str:
        base_mac = await get_scalar(engine, auth, transport, DOT1D_BASE_BRIDGE_ADDRESS)
        normalized = normalize_mac(base_mac)
        if normalized and len(normalized) == 17:
            return normalized
        if_phys = await walk_oid(engine, auth, transport, IF_PHYS_ADDRESS)
        for value in if_phys.values():
            normalized = normalize_mac(value)
            if normalized and len(normalized) == 17:
                return normalized
        return ""

    async def get_scalar(engine: Any, auth: Any, transport: Any, oid: str) -> str:
        error_indication, error_status, _error_index, var_binds = await session_get(
            engine,
            auth,
            transport,
            ContextData(),
            ObjectType(ObjectIdentity(oid)),
        )
        if error_indication or error_status or not var_binds:
            return ""
        return var_binds[0][1].prettyPrint()

    async def query_interface_speeds(engine: Any, auth: Any, transport: Any) -> dict[str, str]:
        if_names = await walk_oid(engine, auth, transport, IF_NAME)
        if_descrs = await walk_oid(engine, auth, transport, IF_DESCR)
        high_speeds = await walk_oid(engine, auth, transport, IF_HIGH_SPEED)
        speeds: dict[str, str] = {}
        for index, speed in high_speeds.items():
            if not speed or speed == "0":
                continue
            label = f"{speed} Mb/s"
            if index:
                speeds[str(index[-1])] = label
            for name in (if_names.get(index, ""), if_descrs.get(index, "")):
                key = _port_key(name)
                if key:
                    speeds[key] = label
        return speeds

    async def query_port_index_map(engine: Any, auth: Any, transport: Any) -> dict[str, str]:
        if_names = await walk_oid(engine, auth, transport, IF_NAME)
        if_descrs = await walk_oid(engine, auth, transport, IF_DESCR)
        index_map: dict[str, str] = {}
        for index, name in if_names.items():
            if index:
                index_map[_port_key(name)] = str(index[-1])
        for index, descr in if_descrs.items():
            if index:
                index_map[_port_key(descr)] = str(index[-1])
        return index_map

    async def query_target(ip: str, engine: _DiscoverySession) -> None:
        if should_cancel():
            return
        auth = auth_data()
        transport = await UdpTransportTarget.create(
            (ip, 161),
            timeout=config.timeout,
            retries=1,
        )
        error_indication, error_status, _error_index, var_binds = await session_get(
            engine,
            auth,
            transport,
            ContextData(),
            ObjectType(ObjectIdentity(SYS_NAME)),
            ObjectType(ObjectIdentity(SYS_DESCR)),
            ObjectType(ObjectIdentity(SYS_LOCATION)),
        )
        if error_indication:
            errors.append(f"{ip}: {describe_snmp_error(error_indication)}")
            return
        if error_status:
            errors.append(f"{ip}: {describe_snmp_error(error_status.prettyPrint())}")
            return
        if should_cancel():
            return

        values = [_decode_snmp_text(value.prettyPrint()) for _, value in var_binds]
        name = values[0] if values and values[0] else ip
        descr = values[1] if len(values) > 1 else ""
        location = values[2] if len(values) > 2 else ""
        metadata: dict[str, object] = {
            "device_class": "network",
            "snmp_sys_name": name,
            "snmp_profile": config.profile(),
            "snmp_collection_complete": False,
            "mac_table_complete": False,
            "snmp_collection_stage": "system",
        }
        node = Node(
            name=name,
            ip=ip,
            model=descr[:120],
            location=location,
            role="access",
            metadata=metadata,
        )
        nodes.append(node)

        device_mac = await query_device_mac(engine, auth, transport)
        metadata.update(
            {
                "mac_address": device_mac,
                "oui_vendor": vendor_for_mac(device_mac) if device_mac else "",
                "snmp_collection_stage": "identity",
            }
        )
        if should_cancel():
            return

        interface_speeds = await query_interface_speeds(engine, auth, transport)
        port_index_map = await query_port_index_map(engine, auth, transport)
        metadata.update(
            {
                "port_index_map": port_index_map,
                "interface_speeds": interface_speeds,
                "snmp_collection_stage": "interfaces",
            }
        )
        if should_cancel():
            return

        lldp_neighbors, lldp_mib_status = await query_lldp_neighbors(engine, auth, transport)
        metadata.update(
            {
                "lldp_neighbors": lldp_neighbors,
                "lldp_neighbor_count": len(lldp_neighbors),
                "lldp_mib_status": lldp_mib_status,
                "snmp_collection_stage": "lldp",
            }
        )
        if should_cancel():
            return
        cdp_neighbors = await query_cdp_neighbors(engine, auth, transport)
        metadata.update(
            {
                "cdp_neighbors": cdp_neighbors,
                "cdp_neighbor_count": len(cdp_neighbors),
                "snmp_collection_stage": "neighbors",
            }
        )
        if should_cancel():
            return

        arp_table = await query_arp_table(engine, auth, transport)
        metadata.update({"arp_table": arp_table, "snmp_collection_stage": "arp"})
        if should_cancel():
            return
        mac_table = await query_mac_table(engine, auth, transport, metadata)
        for row in mac_table:
            mac = str(row.get("mac", "")).upper()
            if mac in arp_table:
                row["ip"] = arp_table[mac]
            row["speed"] = interface_speeds.get(_port_key(str(row.get("port", ""))), "")
        for neighbor in lldp_neighbors + cdp_neighbors:
            mac = str(neighbor.get("remote_chassis_id", "")).upper()
            if mac in arp_table and not neighbor.get("remote_ip"):
                neighbor["remote_ip"] = arp_table[mac]
            local_port = str(neighbor.get("local_port", ""))
            neighbor["local_if_index"] = port_index_map.get(_port_key(local_port), "")
        metadata.update(
            {
                "mac_table": mac_table,
                "mac_table_count": len(mac_table),
                "snmp_collection_complete": True,
                "snmp_collection_stage": "complete",
            }
        )

    async def run_all() -> None:
        semaphore = asyncio.Semaphore(max(1, int(config.max_concurrency)))

        async def guarded_query(target: str) -> None:
            async with semaphore:
                if should_cancel():
                    return
                try:
                    target_budget = _discovery_target_budget(config)
                    async with asyncio.timeout(target_budget):
                        session = _DiscoverySession(SnmpEngine, config.version, should_cancel)
                        try:
                            await query_target(target, session)
                        finally:
                            session.close()
                except TimeoutError:
                    partial = next((node for node in nodes if node.ip == target), None)
                    if partial is not None:
                        errors.append(
                            tr(
                                "{target} : collecte SNMP partielle après {seconds:.0f} s "
                                "(étape : {stage})",
                                target=target,
                                seconds=target_budget,
                                stage=partial.metadata.get("snmp_collection_stage", "system"),
                            )
                        )
                    else:
                        errors.append(
                            tr(
                                "{target} : délai global de découverte dépassé ({seconds:.0f} s)",
                                target=target,
                                seconds=target_budget,
                            )
                        )
                except Exception as exc:
                    partial = next((node for node in nodes if node.ip == target), None)
                    if partial is not None:
                        errors.append(
                            tr(
                                "{target} : collecte SNMP partielle interrompue à l'étape "
                                "{stage} : {error}",
                                target=target,
                                stage=partial.metadata.get("snmp_collection_stage", "system"),
                                error=describe_snmp_error(exc),
                            )
                        )
                    else:
                        errors.append(f"{target}: {describe_snmp_error(exc)}")
                finally:
                    if progress_callback is not None:
                        progress_callback(target)

        await asyncio.gather(*(guarded_query(target) for target in config.targets))

    asyncio.run(run_all())
    return nodes, errors


def build_lldp_links(
    topology: Topology,
    create_unresolved_neighbors: bool = True,
    source_node_ids: set[str] | None = None,
) -> list[Link]:
    links: list[Link] = []
    nodes_by_alias = _build_node_aliases(topology.nodes)
    existing_pairs = {
        frozenset((link.source, link.target))
        for link in topology.links
        if link.source and link.target and link.protocol != "mac-table"
    }
    new_pairs: set[frozenset[str]] = set()
    used_ports = _used_lldp_ports(topology.links)

    for source in topology.nodes:
        if source_node_ids is not None and source.id not in source_node_ids:
            continue
        neighbors = []
        for key in ("lldp_neighbors", "cdp_neighbors"):
            value = source.metadata.get(key, [])
            if isinstance(value, list):
                neighbors.extend(value)
        for neighbor in neighbors:
            if not isinstance(neighbor, dict):
                continue
            target = _find_neighbor_node(nodes_by_alias, neighbor)
            if not target and create_unresolved_neighbors:
                target = _create_unresolved_neighbor(topology, source, neighbor)
                if target is None:
                    continue
                for alias in _node_aliases(target):
                    nodes_by_alias[alias] = target
            elif target:
                _update_neighbor_node(target, neighbor)
            if not target or target.id == source.id:
                continue
            source_port_key = _port_key(str(neighbor.get("local_port", "")))
            target_port_key = _port_key(str(neighbor.get("remote_port", "")))
            if source_port_key and (source.id, source_port_key) in used_ports:
                continue
            if target_port_key and (target.id, target_port_key) in used_ports:
                continue
            pair = frozenset((source.id, target.id))
            if pair in existing_pairs or pair in new_pairs:
                continue
            links.append(
                Link(
                    source=source.id,
                    target=target.id,
                    source_port=str(neighbor.get("local_port", "")),
                    target_port=str(neighbor.get("remote_port", "")),
                    speed=str(neighbor.get("speed", "")),
                    protocol=str(neighbor.get("protocol", "snmp")),
                    metadata={
                        "source_if_index": str(neighbor.get("local_if_index", "")),
                        "target_if_index": "",
                    },
                )
            )
            new_pairs.add(pair)
            if source_port_key:
                used_ports.add((source.id, source_port_key))
            if target_port_key:
                used_ports.add((target.id, target_port_key))
    return links


def prune_conflicting_discovery_links(topology: Topology) -> int:
    grouped: dict[tuple[str, str], list[Link]] = {}
    for link in topology.links:
        if link.protocol not in {"lldp", "cdp"} or link.metadata.get("snmp_missing"):
            continue
        if link.source and link.source_port:
            grouped.setdefault((link.source, _port_key(link.source_port)), []).append(link)
        if link.target and link.target_port:
            grouped.setdefault((link.target, _port_key(link.target_port)), []).append(link)
    duplicates = {key: links for key, links in grouped.items() if len(links) > 1}
    if not duplicates:
        return 0

    keep_ids: set[str] = set()
    remove_ids: set[str] = set()
    for (_source_id, _port), links in duplicates.items():
        best = sorted(links, key=lambda link: _current_lldp_link_score(topology, link))[0]
        keep_ids.add(best.id)
        remove_ids.update(link.id for link in links if link.id != best.id)
    before = len(topology.links)
    topology.links = [
        link for link in topology.links
        if link.id not in remove_ids or link.id in keep_ids
    ]
    return before - len(topology.links)


def prune_stale_discovery_links(
    topology: Topology,
    validated_node_ids: set[str] | None = None,
) -> int:
    """Remove LLDP/CDP links contradicted by a node's current neighbor table."""
    before = len(topology.links)
    retained: list[Link] = []
    for link in topology.links:
        if link.protocol not in {"lldp", "cdp"}:
            retained.append(link)
            continue
        source = topology.node_by_id(link.source)
        target = topology.node_by_id(link.target)
        if not source or not target:
            retained.append(link)
            continue
        source_state = (
            _discovery_link_side_state(source, link.source_port, target)
            if (validated_node_ids is None or source.id in validated_node_ids)
            and not (link.protocol == "lldp" and source.metadata.get("lldp_mib_status") == "unavailable")
            else "unknown"
        )
        target_state = (
            _discovery_link_side_state(target, link.target_port, source)
            if validated_node_ids is None or target.id in validated_node_ids
            else "unknown"
        )
        if "supported" in {source_state, target_state}:
            clear_missing_link(link)
            retained.append(link)
        elif link.metadata.get("snmp_missing") or (validated_node_ids is not None and source_state == "unknown"):
            retained.append(link)
        elif source_state in {"absent", "conflicting"}:
            continue
        elif target_state == "conflicting":
            continue
        else:
            retained.append(link)
    topology.links = retained
    return before - len(topology.links)


def clear_missing_link(link: Link) -> None:
    for key in ("snmp_missing", "snmp_missing_ignored", "snmp_stale_reason", "mac_missing_scans"):
        link.metadata.pop(key, None)


def _discovery_link_side_state(node: Node, local_port: str, remote: Node) -> str:
    if not local_port:
        return "unknown"
    neighbors: list[dict[str, object]] = []
    has_current_table = False
    for key in ("lldp_neighbors", "cdp_neighbors"):
        if key == "lldp_neighbors" and node.metadata.get("lldp_mib_status") == "unavailable":
            continue
        if key not in node.metadata:
            continue
        value = node.metadata.get(key)
        if not isinstance(value, list):
            continue
        has_current_table = True
        neighbors.extend(item for item in value if isinstance(item, dict))
    if not has_current_table:
        return "unknown"
    same_port = [
        neighbor for neighbor in neighbors
        if _port_key(str(neighbor.get("local_port", ""))) == _port_key(local_port)
    ]
    remote_aliases = _node_aliases(remote)
    for neighbor in same_port:
        values = {
            str(neighbor.get("remote_name", "")),
            str(neighbor.get("remote_ip", "")),
            str(neighbor.get("remote_chassis_id", "")),
            decode_snmp_identifier(str(neighbor.get("remote_port", ""))),
        }
        if any(_normalize_name(value) in remote_aliases for value in values if value):
            return "supported"
    return "conflicting" if same_port else "absent"


def _used_lldp_ports(links: list[Link]) -> set[tuple[str, str]]:
    ports: set[tuple[str, str]] = set()
    for link in links:
        if link.protocol not in {"lldp", "cdp"} or link.metadata.get("snmp_missing"):
            continue
        if link.source and link.source_port:
            ports.add((link.source, _port_key(link.source_port)))
        if link.target and link.target_port:
            ports.add((link.target, _port_key(link.target_port)))
    return ports


def build_mac_endpoint_nodes(topology: Topology, max_macs_per_edge_port: int = 3) -> list[Link]:
    nodes_by_mac = {
        normalize_mac(str(node.metadata.get("mac_address", ""))).upper(): node
        for node in topology.nodes
        if normalize_mac(str(node.metadata.get("mac_address", "")))
    }
    network_macs = {
        mac for mac, node in nodes_by_mac.items()
        if node_device_class_value(node) == "network"
    }
    port_mac_counts = _mac_count_by_switch_port(topology)
    network_link_ports = _network_link_ports(topology)
    existing_pairs = {
        frozenset((link.source, link.target))
        for link in topology.links
        if link.source and link.target
    }
    new_links: list[Link] = []

    for source in list(topology.nodes):
        if node_device_class_value(source) != "network" or not usable_mac_snapshot(source):
            continue
        mac_table = source.metadata.get("mac_table", [])
        if not isinstance(mac_table, list):
            continue
        for row in mac_table:
            if not isinstance(row, dict):
                continue
            mac = normalize_mac(str(row.get("mac", ""))).upper()
            port = str(row.get("port", ""))
            if not mac or mac == normalize_mac(str(source.metadata.get("mac_address", ""))).upper():
                continue
            if mac in network_macs:
                continue
            if _port_key(port) in network_link_ports.get(source.id, set()):
                continue
            if port_mac_counts.get((source.id, _port_key(port)), 0) > max_macs_per_edge_port:
                continue
            target = nodes_by_mac.get(mac)
            if target is None:
                target = Node(
                    name=str(row.get("ip", "")) or mac,
                    ip=str(row.get("ip", "")),
                    role="endpoint",
                    x=source.x + 260,
                    y=source.y + 120,
                    metadata={
                        "device_class": "terminal",
                        "mac_address": mac,
                        "oui_vendor": vendor_for_mac(mac),
                        "source": "mac-table",
                    },
                )
                topology.nodes.append(target)
                nodes_by_mac[mac] = target
            elif not target.ip and row.get("ip"):
                target.ip = str(row.get("ip", ""))
            pair = frozenset((source.id, target.id))
            if pair in existing_pairs:
                continue
            new_links.append(
                Link(
                    source=source.id,
                    target=target.id,
                    source_port=port,
                    target_port="",
                    speed=str(row.get("speed", "")) or _speed_for_port(source, port),
                    protocol="mac-table",
                    metadata={"edge_inferred": True, "evidence_mac": mac},
                )
            )
            existing_pairs.add(pair)
    return new_links


def build_mac_network_links(
    topology: Topology,
    source_node_ids: set[str] | None = None,
) -> list[Link]:
    """Infer only unambiguous switch links from BRIDGE/Q-BRIDGE forwarding data."""
    candidates = _network_mac_candidates_by_port(topology)
    existing_pairs = {
        frozenset((link.source, link.target))
        for link in topology.links
        if link.source and link.target
    }
    occupied_ports = _network_link_ports(topology)
    new_links: list[Link] = []

    for (source_id, port_key), targets in candidates.items():
        if source_node_ids is not None and source_id not in source_node_ids:
            continue
        if len(targets) != 1 or port_key in occupied_ports.get(source_id, set()):
            continue
        target_id, evidence = next(iter(targets.items()))
        pair = frozenset((source_id, target_id))
        if pair in existing_pairs:
            continue
        source = topology.node_by_id(source_id)
        target = topology.node_by_id(target_id)
        if not source or not target:
            continue
        port = str(evidence.get("port", ""))
        mac = normalize_mac(str(evidence.get("mac", ""))).upper()
        new_links.append(
            Link(
                source=source.id,
                target=target.id,
                source_port=port,
                target_port="",
                speed=str(evidence.get("speed", "")) or _speed_for_port(source, port),
                protocol="mac-table",
                metadata={
                    "network_inferred": True,
                    "fallback_source": "bridge-mib",
                    "evidence_mac": mac,
                },
            )
        )
        existing_pairs.add(pair)
        occupied_ports.setdefault(source_id, set()).add(port_key)
    return new_links


def usable_mac_snapshot(node: Node) -> bool:
    rows = node.metadata.get("mac_table")
    return (node.metadata.get("mac_table_complete") is not False
            and node.metadata.get("snmp_collection_complete") is not False
            and isinstance(rows, list) and bool(rows))


def link_observed_mac(link: Link, target: Node) -> str:
    for value in (link.metadata.get("evidence_mac"), link.target_port,
                  target.metadata.get("mac_address"), target.name):
        if mac := normalize_mac(str(value or "")):
            return mac
    return ""


def prune_mac_table_links(
    topology: Topology,
    max_macs_per_edge_port: int = 3,
    validate_current_table: bool = False,
    validated_node_ids: set[str] | None = None,
) -> int:
    port_mac_counts = _mac_count_by_switch_port(topology)
    network_link_ports = _network_link_ports(topology)
    discovery_pairs = {
        frozenset((link.source, link.target))
        for link in topology.links
        if link.protocol in {"lldp", "cdp"} and not link.metadata.get("snmp_missing")
        and link.source and link.target
    }
    network_candidates = (
        _network_mac_candidates_by_port(topology)
        if validate_current_table
        else {}
    )
    before = len(topology.links)
    retained: list[Link] = []
    for link in topology.links:
        if link.protocol != "mac-table":
            retained.append(link)
            continue
        source = topology.node_by_id(link.source)
        network_inferred = bool(link.metadata.get("network_inferred"))
        source_port = _port_key(link.source_port)
        pair = frozenset((link.source, link.target))
        if pair in discovery_pairs:
            continue
        if link.metadata.get("snmp_missing") or link.metadata.get("mac_missing_scans"):
            retained.append(link)
            continue
        if not network_inferred and source_port in network_link_ports.get(link.source, set()):
            continue
        if source and not usable_mac_snapshot(source):
            retained.append(link)
            continue
        if (
            not network_inferred
            and port_mac_counts.get((link.source, source_port), 0) > max_macs_per_edge_port
        ):
            continue
        target = topology.node_by_id(link.target)
        can_validate_source = (
            validate_current_table
            and source
            and target
            and "mac_table" in source.metadata
            and (validated_node_ids is None or source.id in validated_node_ids)
        )
        if can_validate_source:
            mac_table = source.metadata.get("mac_table")
            target_mac = link_observed_mac(link, target)
            if isinstance(mac_table, list) and target_mac:
                rows = [
                    row for row in mac_table
                    if isinstance(row, dict)
                    and normalize_mac(str(row.get("mac", ""))).upper() == target_mac
                ]
                if not rows and link.metadata.get("mac_missing_scans", 0) < 2:
                    retained.append(link)
                    continue
                ports = {_port_key(str(row.get("port", ""))) for row in rows}
                if rows and ports & {"", "0"} and source_port not in ports:
                    retained.append(link)
                    continue
                if source_port not in ports:
                    continue
            if network_inferred:
                candidates = network_candidates.get(
                    (source.id, source_port),
                    {},
                )
                if set(candidates) != {target.id}:
                    continue
        # A MAC or IP identifies the endpoint; it is not a physical remote port.
        link.target_port = ""
        retained.append(link)
    topology.links = retained
    # A link can disappear before its replacement is built. Keep the inventory
    # (including manual edits) until the user explicitly removes a device.
    return before - len(topology.links)


def _current_lldp_link_score(topology: Topology, link: Link) -> tuple[int, str]:
    source = topology.node_by_id(link.source)
    target = topology.node_by_id(link.target)
    if not source or not target:
        return (4, link.id)
    target_aliases = _node_aliases(target)
    neighbors = []
    for key in ("lldp_neighbors", "cdp_neighbors"):
        value = source.metadata.get(key, [])
        if isinstance(value, list):
            neighbors.extend(item for item in value if isinstance(item, dict))
    same_port = [
        neighbor for neighbor in neighbors
        if _port_key(str(neighbor.get("local_port", ""))) == _port_key(link.source_port)
    ]
    for neighbor in same_port:
        values = {
            str(neighbor.get("remote_name", "")),
            str(neighbor.get("remote_ip", "")),
            str(neighbor.get("remote_chassis_id", "")),
            str(neighbor.get("remote_port", "")),
        }
        if any(_normalize_name(value) in target_aliases for value in values if value):
            return (0, link.id)
    if same_port:
        return (2, link.id)
    return (3, link.id)


def _mac_count_by_switch_port(topology: Topology) -> dict[tuple[str, str], int]:
    counts: dict[tuple[str, str], set[str]] = {}
    for node in topology.nodes:
        mac_table = node.metadata.get("mac_table", [])
        if not isinstance(mac_table, list):
            continue
        for row in mac_table:
            if not isinstance(row, dict):
                continue
            port = _port_key(str(row.get("port", "")))
            mac = normalize_mac(str(row.get("mac", ""))).upper()
            if not port or not mac:
                continue
            counts.setdefault((node.id, port), set()).add(mac)
    return {key: len(value) for key, value in counts.items()}


def _network_mac_candidates_by_port(
    topology: Topology,
) -> dict[tuple[str, str], dict[str, dict[str, object]]]:
    network_nodes_by_mac = {
        normalize_mac(str(node.metadata.get("mac_address", ""))).upper(): node
        for node in topology.nodes
        if node_device_class_value(node) == "network"
        and normalize_mac(str(node.metadata.get("mac_address", "")))
    }
    candidates: dict[tuple[str, str], dict[str, dict[str, object]]] = {}
    for source in topology.nodes:
        if node_device_class_value(source) != "network" or not usable_mac_snapshot(source):
            continue
        source_mac = normalize_mac(str(source.metadata.get("mac_address", ""))).upper()
        mac_table = source.metadata.get("mac_table", [])
        if not isinstance(mac_table, list):
            continue
        for row in mac_table:
            if not isinstance(row, dict):
                continue
            mac = normalize_mac(str(row.get("mac", ""))).upper()
            port = _port_key(str(row.get("port", "")))
            target = network_nodes_by_mac.get(mac)
            if not target or target.id == source.id or mac == source_mac or not port:
                continue
            candidates.setdefault((source.id, port), {}).setdefault(target.id, row)
    return candidates


def _network_link_ports(topology: Topology) -> dict[str, set[str]]:
    ports: dict[str, set[str]] = {}
    for link in topology.links:
        if link.metadata.get("snmp_missing"):
            continue
        source = topology.node_by_id(link.source)
        target = topology.node_by_id(link.target)
        is_network_link = bool(
            source
            and target
            and node_device_class_value(source) == "network"
            and node_device_class_value(target) == "network"
            and (
                link.protocol in {"lldp", "cdp"}
                or bool(link.metadata.get("network_inferred"))
            )
        )
        if not is_network_link:
            continue
        if source and node_device_class_value(source) == "network" and link.source_port:
            ports.setdefault(source.id, set()).add(_port_key(link.source_port))
        if target and node_device_class_value(target) == "network" and link.target_port:
            ports.setdefault(target.id, set()).add(_port_key(link.target_port))
    return ports


def node_device_class_value(node: Node) -> str:
    value = str(node.metadata.get("device_class", "")).lower()
    if value:
        return value
    return class_for_role(node.role)


def replace_node_snmp_profile(existing: Node, discovered: Node) -> bool:
    profile = discovered.metadata.get("snmp_profile")
    if not isinstance(profile, dict) or not profile:
        return False
    previous = existing.metadata.get("snmp_profile")
    existing.metadata["snmp_profile"] = dict(profile)
    existing.metadata.pop("snmp_profiles", None)
    return previous != profile


def _speed_for_port(node: Node, port: str) -> str:
    speeds = node.metadata.get("interface_speeds", {})
    if not isinstance(speeds, dict):
        return ""
    return str(speeds.get(_port_key(port), "") or speeds.get(str(port).strip(), ""))


def _build_node_aliases(nodes: list[Node]) -> dict[str, Node]:
    aliases: dict[str, Node] = {}
    for node in nodes:
        for alias in _node_aliases(node):
            aliases.setdefault(alias, node)
    return aliases


def _node_aliases(node: Node) -> set[str]:
    values = {
        node.name,
        node.ip,
        str(node.metadata.get("snmp_sys_name", "")),
        str(node.metadata.get("lldp_placeholder_key", "")),
        str(node.metadata.get("mac_address", "")),
    }
    return {_normalize_name(value) for value in values if _normalize_name(value)}


def _find_neighbor_node(nodes_by_alias: dict[str, Node], neighbor: dict[str, object]) -> Node | None:
    aliases = [
        str(neighbor.get("remote_name", "")),
        str(neighbor.get("remote_ip", "")),
        str(neighbor.get("remote_chassis_id", "")),
        decode_snmp_identifier(str(neighbor.get("remote_port", ""))),
    ]
    for alias in aliases:
        node = nodes_by_alias.get(_normalize_name(alias))
        if node:
            return node
    return None


def _create_unresolved_neighbor(topology: Topology, source: Node, neighbor: dict[str, object]) -> Node | None:
    remote_name = _decode_snmp_text(str(neighbor.get("remote_name", "")))
    remote_ip = str(neighbor.get("remote_ip", "")).strip()
    chassis_id = str(neighbor.get("remote_chassis_id", "")).strip()
    remote_port = decode_snmp_identifier(str(neighbor.get("remote_port", "")))
    remote_mac = normalize_mac(chassis_id)
    if not remote_mac or len(remote_mac) != 17:
        remote_mac = normalize_mac(remote_port)
    key = remote_name or remote_ip or chassis_id
    if not key:
        return None

    node = Node(
        name=remote_name or remote_ip or chassis_id or "Voisin",
        ip=remote_ip,
        role="endpoint" if str(neighbor.get("device_class", "")) == "terminal" else "other",
        x=source.x + 230,
        y=source.y + 110,
        notes="Voisin detecte via SNMP, mais non resolu dans le scan.",
        metadata={
            "device_class": str(neighbor.get("device_class", "terminal")),
            "lldp_placeholder_key": key,
            "remote_port": remote_port,
            "mac_address": remote_mac if remote_mac and len(remote_mac) == 17 else chassis_id,
            "oui_vendor": vendor_for_mac(remote_mac) if remote_mac and len(remote_mac) == 17 else (vendor_for_mac(chassis_id) if chassis_id else ""),
            "source": "snmp-unresolved-neighbor",
        },
    )
    topology.nodes.append(node)
    return node


def normalize_topology_snmp_text(topology: Topology) -> int:
    changed = 0

    def update_text(container: object, key: str, identifier: bool = False) -> None:
        nonlocal changed
        if not isinstance(container, dict) or key not in container:
            return
        original = str(container.get(key, ""))
        decoded = decode_snmp_identifier(original) if identifier else decode_snmp_text(original)
        if decoded != original:
            container[key] = decoded
            changed += 1

    for node in topology.nodes:
        for attribute in ("name", "model", "location"):
            original = str(getattr(node, attribute, ""))
            decoded = decode_snmp_text(original)
            if decoded != original:
                setattr(node, attribute, decoded)
                changed += 1
        update_text(node.metadata, "snmp_sys_name")
        for key in ("remote_port", "lldp_remote_port", "lldp_placeholder_key"):
            update_text(node.metadata, key, identifier=True)
        for collection_key in ("lldp_neighbors", "cdp_neighbors"):
            neighbors = node.metadata.get(collection_key, [])
            if not isinstance(neighbors, list):
                continue
            for neighbor in neighbors:
                for key in ("remote_name", "local_port"):
                    update_text(neighbor, key)
                for key in ("remote_port", "remote_chassis_id"):
                    update_text(neighbor, key, identifier=True)
        mac = normalize_mac(str(node.metadata.get("mac_address", "")))
        if mac and _is_text_derived_placeholder_mac(node, mac):
            node.metadata.pop("mac_address", None)
            node.metadata.pop("oui_vendor", None)
            changed += 1
    for link in topology.links:
        for attribute in ("source_port", "target_port"):
            original = str(getattr(link, attribute, ""))
            decoded = decode_snmp_identifier(original)
            if decoded != original:
                setattr(link, attribute, decoded)
                changed += 1
    return changed


def reconcile_discovery_nodes(topology: Topology) -> int:
    normalize_topology_snmp_text(topology)
    nodes_by_alias = _build_node_aliases(topology.nodes)
    for source in list(topology.nodes):
        for collection_key in ("lldp_neighbors", "cdp_neighbors"):
            neighbors = source.metadata.get(collection_key, [])
            if not isinstance(neighbors, list):
                continue
            for neighbor in neighbors:
                if not isinstance(neighbor, dict):
                    continue
                neighbor["device_class"] = classify_neighbor(
                    str(neighbor.get("remote_name", "")),
                    str(neighbor.get("remote_chassis_id", "")),
                    str(neighbor.get("capabilities", "")),
                    str(neighbor.get("protocol", collection_key.removesuffix("_neighbors"))),
                )
                target = _find_neighbor_node(nodes_by_alias, neighbor)
                if not target or target.id == source.id:
                    continue
                _update_neighbor_node(target, neighbor)
                for alias in _node_aliases(target):
                    nodes_by_alias.setdefault(alias, target)
    merged = merge_duplicate_nodes(topology)
    prune_conflicting_discovery_links(topology)
    prune_mac_table_links(topology)
    return merged


def merge_duplicate_nodes(topology: Topology) -> int:
    if len(topology.nodes) < 2:
        return 0
    nodes_by_id = {node.id: node for node in topology.nodes}
    parent = {node.id: node.id for node in topology.nodes}

    def find(node_id: str) -> str:
        while parent[node_id] != node_id:
            parent[node_id] = parent[parent[node_id]]
            node_id = parent[node_id]
        return node_id

    def union(first_id: str, second_id: str) -> None:
        first_root = find(first_id)
        second_root = find(second_id)
        if first_root != second_root:
            parent[second_root] = first_root

    ip_owner: dict[str, str] = {}
    mac_owner: dict[str, str] = {}
    name_owner: dict[str, str] = {}
    for node in topology.nodes:
        if node.ip:
            owner = ip_owner.setdefault(node.ip.strip().lower(), node.id)
            union(owner, node.id)
        mac = normalize_mac(str(node.metadata.get("mac_address", ""))).upper()
        if mac and not _is_text_derived_placeholder_mac(node, mac):
            owner = mac_owner.setdefault(mac, node.id)
            union(owner, node.id)
        name = _normalize_name(node.name)
        if name and name not in {"switch", "voisin", "unknown", "endpoint"}:
            owner_id = name_owner.get(name)
            if owner_id:
                owner = nodes_by_id[owner_id]
                if _is_discovery_placeholder(owner) or _is_discovery_placeholder(node):
                    union(owner.id, node.id)
            else:
                name_owner[name] = node.id

    groups: dict[str, list[Node]] = {}
    for node in topology.nodes:
        groups.setdefault(find(node.id), []).append(node)
    duplicate_groups = [group for group in groups.values() if len(group) > 1]
    if not duplicate_groups:
        return 0

    replacement: dict[str, str] = {}
    removed_ids: set[str] = set()
    for group in duplicate_groups:
        canonical = max(group, key=_canonical_node_score)
        for duplicate in group:
            replacement[duplicate.id] = canonical.id
            if duplicate.id == canonical.id:
                continue
            _merge_node_data(canonical, duplicate)
            removed_ids.add(duplicate.id)
        if canonical.metadata.get("snmp_profile"):
            canonical.metadata.pop("source", None)

    for link in topology.links:
        link.source = replacement.get(link.source, link.source)
        link.target = replacement.get(link.target, link.target)
    topology.nodes = [node for node in topology.nodes if node.id not in removed_ids]
    topology.links = _deduplicate_remapped_links(topology.links)
    return len(removed_ids)


def _update_neighbor_node(node: Node, neighbor: dict[str, object]) -> None:
    remote_name = decode_snmp_text(str(neighbor.get("remote_name", ""))).strip()
    remote_ip = str(neighbor.get("remote_ip", "")).strip()
    remote_port = decode_snmp_identifier(str(neighbor.get("remote_port", ""))).strip()
    remote_mac = normalize_mac(str(neighbor.get("remote_chassis_id", "")))
    if not remote_mac:
        remote_mac = normalize_mac(remote_port)
    if remote_name and (not node.name or node.name.lower().startswith("voisin")):
        node.name = remote_name
    if remote_ip and not node.ip:
        node.ip = remote_ip
    if remote_port:
        node.metadata["remote_port"] = remote_port
    if remote_mac:
        node.metadata["mac_address"] = remote_mac
        vendor = vendor_for_mac(remote_mac)
        if vendor != "OUI inconnu":
            node.metadata["oui_vendor"] = vendor

    if node.metadata.get("classification_manual"):
        return
    if node.metadata.get("snmp_profile"):
        node.metadata["device_class"] = "network"
        node.role = "access" if node.role in {"", "other", "endpoint"} else node.role
        return
    device_class = str(neighbor.get("device_class", "unknown")).lower()
    if device_class not in {"network", "terminal", "unknown"}:
        device_class = "unknown"
    node.metadata["device_class"] = device_class
    if device_class == "terminal":
        node.role = "endpoint"
    elif device_class == "network":
        node.role = "other" if not node.ip else "access"
    else:
        node.role = "other"


def _is_discovery_placeholder(node: Node) -> bool:
    return str(node.metadata.get("source", "")) == "snmp-unresolved-neighbor"


def _is_text_derived_placeholder_mac(node: Node, mac: str) -> bool:
    if not _is_discovery_placeholder(node):
        return False
    vendor = str(node.metadata.get("oui_vendor", "")).strip()
    if vendor and vendor != "OUI inconnu":
        return False
    try:
        raw = bytes(int(part, 16) for part in mac.split(":"))
        decoded = raw.decode("latin-1")
    except (ValueError, UnicodeDecodeError):
        return False
    return sum(character.isprintable() for character in decoded) >= 5


def _canonical_node_score(node: Node) -> tuple[int, int, int, int, str]:
    return (
        1 if node.metadata.get("snmp_profile") else 0,
        1 if node.ip else 0,
        1 if node.metadata.get("classification_manual") else 0,
        0 if _is_discovery_placeholder(node) else 1,
        node.id,
    )


def _merge_node_data(canonical: Node, duplicate: Node) -> None:
    if _name_is_identifier(canonical.name) and not _name_is_identifier(duplicate.name):
        canonical.name = duplicate.name
    for attribute in ("name", "ip", "model", "serial", "location", "notes", "icon"):
        if not getattr(canonical, attribute, None) and getattr(duplicate, attribute, None):
            setattr(canonical, attribute, getattr(duplicate, attribute))
    if not canonical.interfaces and duplicate.interfaces:
        canonical.interfaces = duplicate.interfaces
    for key, value in duplicate.metadata.items():
        if key not in canonical.metadata or canonical.metadata.get(key) in (None, "", [], {}):
            canonical.metadata[key] = value
    if duplicate.metadata.get("classification_manual"):
        canonical.metadata["classification_manual"] = True
        canonical.metadata["device_class"] = duplicate.metadata.get("device_class", canonical.metadata.get("device_class"))
        canonical.role = duplicate.role


def _name_is_identifier(value: str) -> bool:
    text = str(value).strip()
    if not text:
        return True
    if normalize_mac(text):
        return True
    try:
        ip_address(text)
        return True
    except ValueError:
        return text.lower() in {"switch", "voisin", "unknown", "endpoint"}


def _deduplicate_remapped_links(links: list[Link]) -> list[Link]:
    deduplicated: list[Link] = []
    seen: set[tuple[str, str, str, str, str]] = set()
    for link in links:
        if not link.source or not link.target or link.source == link.target:
            continue
        if link.source <= link.target:
            key = (
                link.source,
                _port_key(link.source_port),
                link.target,
                _port_key(link.target_port),
                link.protocol,
            )
        else:
            key = (
                link.target,
                _port_key(link.target_port),
                link.source,
                _port_key(link.source_port),
                link.protocol,
            )
        if key in seen:
            continue
        seen.add(key)
        deduplicated.append(link)
    return deduplicated


def _normalize_name(value: str) -> str:
    text = value.strip()
    if not text:
        return ""
    mac = normalize_mac(text)
    if mac:
        return mac.lower()
    try:
        return str(ip_address(text)).lower()
    except ValueError:
        return text.split(".")[0].lower()


def _port_key(value: str) -> str:
    return port_key(value)


def _mac_from_value_or_index(value: str, index: tuple[int, ...]) -> str:
    mac = normalize_mac(value)
    if mac and len(mac) == 17:
        return mac
    if len(index) >= 6:
        return ":".join(f"{part:02X}" for part in index[-6:])
    return ""


def _format_cdp_address(value: str) -> str:
    text = value.strip()
    try:
        if ip_address(text).version == 4:
            return text
    except ValueError:
        pass
    compact_match = re.fullmatch(r"0x([0-9a-fA-F]{8})", text)
    if compact_match:
        raw = compact_match.group(1)
        return ".".join(str(int(raw[index:index + 2], 16)) for index in range(0, 8, 2))
    parts = text.replace("0x", "").replace(":", " ").replace(".", " ").split()
    if len(parts) == 4:
        try:
            return ".".join(str(int(part, 16)) for part in parts)
        except ValueError:
            return value
    return value


def classify_neighbor(remote_name: str, chassis_id: str, capabilities: str, protocol: str) -> str:
    if protocol == "cdp":
        return "network"
    caps = capabilities.lower()
    if any(token in caps for token in ("bridge", "router", "wlan", "repeater")):
        return "network"
    if any(token in caps for token in ("station", "telephone", "docsis")):
        return "terminal"
    hex_caps = re.fullmatch(r"0x([0-9a-f]+)", caps.strip())
    if hex_caps:
        raw = bytes.fromhex(hex_caps.group(1).zfill(len(hex_caps.group(1)) + len(hex_caps.group(1)) % 2))
        if any(value & 0x78 for value in raw):
            return "network"
        if any(value & 0x07 for value in raw):
            return "terminal"
    name = _decode_snmp_text(remote_name).strip().lower()
    if name.startswith(("sw", "switch", "rtr", "router", "fw", "firewall")):
        return "network"
    vendor = vendor_for_mac(chassis_id).lower() if chassis_id else ""
    if any(token in vendor for token in (
        "cisco", "aruba", "juniper", "fortinet", "netgear", "zyxel",
        "ubiquiti", "extreme networks", "huawei",
    )):
        return "network"
    if chassis_id:
        return "terminal"
    return "unknown"


def decode_snmp_text(value: str) -> str:
    text = str(value).strip()
    for _pass in range(3):
        match = re.fullmatch(r"0x([0-9a-fA-F]+)", text)
        if not match or len(match.group(1)) % 2:
            return text
        raw = bytes.fromhex(match.group(1))
        decoded = ""
        for encoding in ("utf-8", "latin-1"):
            try:
                candidate = raw.decode(encoding).strip("\x00 ")
            except UnicodeDecodeError:
                continue
            if candidate and sum(character.isprintable() for character in candidate) / len(candidate) >= 0.85:
                decoded = candidate
                break
        if not decoded:
            if len(raw) == 6:
                return ":".join(f"{part:02X}" for part in raw)
            if len(raw) == 4:
                return ".".join(str(part) for part in raw)
            return f"ID LLDP ({len(raw)} octets)"
        if decoded == text:
            return text
        text = decoded
    return text


def decode_snmp_identifier(value: str) -> str:
    """Decode textual or binary LLDP/CDP port and chassis identifiers."""
    text = decode_snmp_text(value)
    normalized = normalize_mac(text)
    if normalized:
        return normalized
    if len(text) != 6 or any(ord(character) > 0xFF for character in text):
        return text
    raw = bytes(ord(character) for character in text)
    control_count = sum(value < 0x20 or value == 0x7F for value in raw)
    non_ascii_count = sum(value > 0x7E for value in raw)
    if control_count or non_ascii_count >= 2:
        return ":".join(f"{part:02X}" for part in raw)
    return text


_decode_snmp_text = decode_snmp_text

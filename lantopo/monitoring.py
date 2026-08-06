from __future__ import annotations

import asyncio
import time
from collections import defaultdict
from dataclasses import dataclass
from typing import Any, Callable

from lantopo.i18n import tr
from lantopo.models import Link, Node, Topology
from lantopo.ports import port_key
from lantopo.snmp_discovery import IF_HC_IN_OCTETS, IF_HC_OUT_OCTETS, SnmpConfig

IF_OPER_STATUS = "1.3.6.1.2.1.2.2.1.8"


@dataclass
class CounterSample:
    timestamp: float
    in_octets: int
    out_octets: int


def poll_link_counters(
    config: SnmpConfig | list[SnmpConfig],
    topology: Topology,
    cancelled: Callable[[], bool] | None = None,
) -> tuple[dict[str, tuple[int, int, bool]], list[str], set[str]]:
    try:
        from pysnmp.hlapi.v3arch.asyncio import (  # type: ignore
            CommunityData,
            ContextData,
            ObjectIdentity,
            ObjectType,
            SnmpEngine,
            UdpTransportTarget,
            UsmUserData,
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
        return {}, [tr("La dépendance pysnmp n'est pas installée.")], set()

    results: dict[str, tuple[int, int, bool]] = {}
    errors: list[str] = []
    failed_links: set[str] = set()
    configs = config if isinstance(config, list) else [config]
    configs = [item for item in configs if item.targets]
    if not configs:
        return {}, [], set()
    config_by_target = {
        target: item
        for item in configs
        for target in item.targets
    }
    default_config = configs[0]

    def auth_data(item: SnmpConfig) -> Any:
        if item.version == "v2c":
            return CommunityData(item.community, mpModel=1)
        auth_protocols = {
            "NONE": usmNoAuthProtocol,
            "MD5": usmHMACMD5AuthProtocol,
            "SHA": usmHMACSHAAuthProtocol,
            "SHA1": usmHMACSHAAuthProtocol,
            "SHA224": usmHMAC128SHA224AuthProtocol,
            "SHA256": usmHMAC192SHA256AuthProtocol,
            "SHA384": usmHMAC256SHA384AuthProtocol,
            "SHA512": usmHMAC384SHA512AuthProtocol,
        }
        privacy_protocols = {
            "NONE": usmNoPrivProtocol,
            "DES": usmDESPrivProtocol,
            "3DES": usm3DESEDEPrivProtocol,
            "AES": usmAesCfb128Protocol,
            "AES128": usmAesCfb128Protocol,
            "AES192": usmAesCfb192Protocol,
            "AES256": usmAesCfb256Protocol,
        }
        return UsmUserData(
            item.username,
            item.auth_key or None,
            item.privacy_key or None,
            authProtocol=auth_protocols.get(item.auth_protocol.upper(), usmHMACSHAAuthProtocol)
            if item.auth_key else usmNoAuthProtocol,
            privProtocol=privacy_protocols.get(item.privacy_protocol.upper(), usmAesCfb128Protocol)
            if item.privacy_key else usmNoPrivProtocol,
        )

    endpoints_by_link, links_by_endpoint = _monitor_plan(topology)
    endpoint_results: dict[tuple[str, str], tuple[int, int, bool]] = {}
    failed_endpoints: set[tuple[str, str]] = set()

    async def poll_endpoint(endpoint: tuple[str, str]) -> None:
        if cancelled and cancelled():
            return
        node_ip, if_index = endpoint
        item = config_by_target.get(node_ip, default_config)
        transport = await UdpTransportTarget.create(
            (node_ip, 161),
            timeout=item.timeout,
            retries=0,
        )
        error_indication, error_status, _error_index, var_binds = await get_cmd(
            SnmpEngine(),
            auth_data(item),
            transport,
            ContextData(),
            ObjectType(ObjectIdentity(f"{IF_HC_IN_OCTETS}.{if_index}")),
            ObjectType(ObjectIdentity(f"{IF_HC_OUT_OCTETS}.{if_index}")),
            ObjectType(ObjectIdentity(f"{IF_OPER_STATUS}.{if_index}")),
        )
        if cancelled and cancelled():
            return
        if error_indication:
            errors.append(f"{node_ip}: {error_indication}")
            failed_endpoints.add(endpoint)
            return
        if error_status:
            errors.append(f"{node_ip}: {error_status.prettyPrint()}")
            failed_endpoints.add(endpoint)
            return
        try:
            endpoint_results[endpoint] = (
                int(var_binds[0][1]),
                int(var_binds[1][1]),
                str(var_binds[2][1]) == "1",
            )
        except (IndexError, ValueError, TypeError):
            failed_endpoints.add(endpoint)

    async def run_all() -> None:
        semaphore = asyncio.Semaphore(max(1, max(item.max_concurrency for item in configs)))

        async def guarded_poll(endpoint: tuple[str, str]) -> None:
            async with semaphore:
                if not cancelled or not cancelled():
                    await poll_endpoint(endpoint)

        await asyncio.gather(*(guarded_poll(endpoint) for endpoint in links_by_endpoint))

    asyncio.run(run_all())
    for link in topology.links:
        endpoints = endpoints_by_link.get(link.id, [])
        samples = [endpoint_results[endpoint] for endpoint in endpoints if endpoint in endpoint_results]
        failed = any(endpoint in failed_endpoints for endpoint in endpoints)
        if samples:
            in_octets, out_octets, _oper_up = next(
                (sample for sample in samples if sample[2]),
                samples[0],
            )
            results[link.id] = (
                in_octets,
                out_octets,
                any(sample[2] for sample in samples),
            )
        elif failed:
            failed_links.add(link.id)
    return results, errors, failed_links


def _monitor_endpoints(
    topology: Topology,
    link: Link,
    nodes_by_id: dict[str, Node] | None = None,
) -> list[tuple[str, str]]:
    node_lookup = nodes_by_id or {node.id: node for node in topology.nodes}
    candidates = [
        (link.source, link.source_port, str(link.metadata.get("source_if_index", ""))),
        (link.target, link.target_port, str(link.metadata.get("target_if_index", ""))),
    ]
    endpoints: list[tuple[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for node_id, port, explicit_index in candidates:
        node = node_lookup.get(node_id)
        if not node or not node.ip:
            continue
        if_index = explicit_index
        if not if_index:
            port_map = node.metadata.get("port_index_map", {})
            if isinstance(port_map, dict):
                if_index = str(port_map.get(_port_key(port), ""))
        if if_index and (node.ip, if_index) not in seen:
            seen.add((node.ip, if_index))
            endpoints.append((node.ip, if_index))
    return endpoints


def _monitor_plan(
    topology: Topology,
) -> tuple[dict[str, list[tuple[str, str]]], dict[tuple[str, str], set[str]]]:
    nodes_by_id = {node.id: node for node in topology.nodes}
    endpoints_by_link = {
        link.id: _monitor_endpoints(topology, link, nodes_by_id)
        for link in topology.links
    }
    links_by_endpoint: dict[tuple[str, str], set[str]] = defaultdict(set)
    for link_id, endpoints in endpoints_by_link.items():
        for endpoint in endpoints:
            links_by_endpoint[endpoint].add(link_id)
    return endpoints_by_link, dict(links_by_endpoint)


def rates_from_samples(
    previous: dict[str, CounterSample],
    current: dict[str, tuple[int, int, bool]],
) -> tuple[dict[str, str], dict[str, CounterSample], set[str]]:
    now = time.time()
    rates: dict[str, str] = {}
    updated: dict[str, CounterSample] = {}
    offline: set[str] = set()
    for link_id, (in_octets, out_octets, oper_up) in current.items():
        if not oper_up:
            offline.add(link_id)
            continue
        updated[link_id] = CounterSample(now, in_octets, out_octets)
        old = previous.get(link_id)
        if not old:
            continue
        elapsed = max(now - old.timestamp, 0.001)
        in_bps = max(in_octets - old.in_octets, 0) * 8 / elapsed
        out_bps = max(out_octets - old.out_octets, 0) * 8 / elapsed
        rates[link_id] = f"{_format_bps(in_bps)} / {_format_bps(out_bps)}"
    return rates, updated, offline


def _format_bps(value: float) -> str:
    if value >= 1_000_000_000:
        return f"{value / 1_000_000_000:.2f} Gb/s"
    if value >= 1_000_000:
        return f"{value / 1_000_000:.1f} Mb/s"
    if value >= 1_000:
        return f"{value / 1_000:.1f} kb/s"
    return f"{value:.0f} b/s"


def _port_key(value: str) -> str:
    return port_key(value)

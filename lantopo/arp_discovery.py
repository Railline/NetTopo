from __future__ import annotations

import json
import os
import platform
import re
import struct
import subprocess
from concurrent.futures import ThreadPoolExecutor
from collections.abc import Callable
from dataclasses import dataclass
from ipaddress import IPv4Address, IPv4Network, ip_address, ip_network
from pathlib import Path
from tempfile import gettempdir
from threading import Lock

from lantopo.i18n import tr
from lantopo.models import Node, Topology, node_ip_addresses
from lantopo.oui import normalize_mac

MAX_ARP_TARGETS = 4096
MAX_ADVANCED_SCANNER_CACHE_BYTES = 64 * 1024 * 1024
IpAddressValue = str | list[str] | tuple[str, ...] | set[str]
IpAddressTable = dict[str, list[str]]


@dataclass(frozen=True)
class IpMacDiscoveryStats:
    local_arp_entries: int = 0
    advanced_scanner_entries: int = 0
    advanced_scanner_names: int = 0
    active_targets: int = 0
    skipped_remote_targets: int = 0
    unresolved_target_macs: int = 0

    @property
    def active_scan_used(self) -> bool:
        return self.active_targets > 0


@dataclass(frozen=True)
class AdvancedIpScannerRecord:
    ip: str
    mac: str
    name: str = ""


@dataclass(frozen=True)
class IpMacApplyResult:
    ip_updates: int = 0
    name_updates: int = 0
    changed_node_ids: frozenset[str] = frozenset()


def discover_ip_mac(
    networks: list[str],
    timeout_ms: int = 250,
    max_workers: int = 64,
    cancelled: Callable[[], bool] | None = None,
    target_macs: set[str] | None = None,
    local_networks: list[str] | None = None,
    progress_callback: Callable[[str, int, int], None] | None = None,
) -> tuple[IpAddressTable, dict[str, str], list[str], IpMacDiscoveryStats]:
    errors: list[str] = []

    def report(phase: str, completed: int = 0, total: int = 0) -> None:
        if progress_callback:
            progress_callback(phase, completed, total)

    # Passive sources are always read first. The live Windows ARP table wins
    # over Advanced IP Scanner's historical cache when both contain a MAC.
    report("arp_cache")
    local_arp, arp_errors = read_arp_cache()
    report("scanner_cache")
    scanner_cache, scanner_names, scanner_errors = read_advanced_ip_scanner_cache()
    errors.extend(arp_errors)
    errors.extend(scanner_errors)
    local_arp = _canonical_address_table(local_arp)
    scanner_cache = _canonical_address_table(scanner_cache)
    merged = _merge_address_tables(local_arp, scanner_cache)

    normalized_targets = _normalize_target_macs(target_macs)
    needs_active_scan = target_macs is None or bool(normalized_targets - merged.keys())
    active_targets: list[str] = []
    skipped_remote_targets = 0

    if networks and needs_active_scan and not (cancelled and cancelled()):
        expanded = _expand_networks(networks, errors, MAX_ARP_TARGETS)
        connected = read_local_ipv4_networks() if local_networks is None else _parse_networks(local_networks)
        if connected:
            active_targets, skipped_remote_targets = _filter_local_targets(expanded, connected)
            if skipped_remote_targets:
                errors.append(
                    tr(
                        "{count} cible(s) hors des sous-réseaux directement connectés ignorée(s) : ARP ne traverse pas les routeurs.",
                        count=skipped_remote_targets,
                    )
                )
        else:
            active_targets = expanded

        if active_targets:
            total_targets = len(active_targets)
            completed_targets = 0
            progress_step = max(1, total_targets // 100)
            progress_lock = Lock()
            report("active_scan", 0, total_targets)

            def ping_target(ip: str) -> None:
                nonlocal completed_targets
                if not cancelled or not cancelled():
                    _ping(ip, timeout_ms)
                with progress_lock:
                    completed_targets += 1
                    if completed_targets == total_targets or completed_targets % progress_step == 0:
                        report("active_scan", completed_targets, total_targets)

            with ThreadPoolExecutor(max_workers=max(1, max_workers)) as executor:
                list(executor.map(ping_target, active_targets))

            if not (cancelled and cancelled()):
                refreshed_arp, refresh_errors = read_arp_cache()
                errors.extend(refresh_errors)
                local_arp = _merge_address_tables(refreshed_arp, local_arp)
                merged = _merge_address_tables(local_arp, scanner_cache)

    report("finalizing")
    stats = IpMacDiscoveryStats(
        local_arp_entries=len(local_arp),
        advanced_scanner_entries=len(scanner_cache),
        advanced_scanner_names=len(scanner_names),
        active_targets=len(active_targets),
        skipped_remote_targets=skipped_remote_targets,
        unresolved_target_macs=len(normalized_targets - merged.keys()),
    )
    return merged, scanner_names, errors, stats


def scan_arp(
    networks: list[str],
    timeout_ms: int = 250,
    max_workers: int = 64,
    cancelled: Callable[[], bool] | None = None,
    target_macs: set[str] | None = None,
) -> tuple[IpAddressTable, list[str]]:
    table, _names, errors, _stats = discover_ip_mac(
        networks,
        timeout_ms,
        max_workers,
        cancelled=cancelled,
        target_macs=target_macs,
    )
    return table, errors


def read_arp_cache() -> tuple[IpAddressTable, list[str]]:
    try:
        result = subprocess.run(
            ["arp", "-a"],
            capture_output=True,
            text=True,
            timeout=12,
            check=False,
            **_hidden_process_options(),
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return {}, [tr("Lecture de la table ARP impossible : {error}", error=exc)]
    text = "\n".join([result.stdout, result.stderr])
    return parse_arp_output(text), []


def parse_arp_output(text: str) -> IpAddressTable:
    table: IpAddressTable = {}
    for line in text.splitlines():
        match = re.search(
            r"(\d{1,3}(?:\.\d{1,3}){3})\s+([0-9a-fA-F]{2}(?:[:-][0-9a-fA-F]{2}){5})",
            line,
        )
        if not match:
            continue
        ip = match.group(1)
        mac = normalize_mac(match.group(2)).upper()
        if not mac or mac in {"FF:FF:FF:FF:FF:FF", "00:00:00:00:00:00"}:
            continue
        _append_address(table, mac, ip)
    return table


def advanced_ip_scanner_cache_paths() -> list[Path]:
    temp_dir = Path(gettempdir())
    bases = [
        Path.home(),
        Path.cwd(),
        temp_dir,
        temp_dir / "Advanced IP Scanner 2",
        temp_dir / "Advanced Port Scanner 2",
    ]
    user_profile = os.environ.get("USERPROFILE")
    if user_profile:
        bases.append(Path(user_profile))

    paths: list[Path] = []
    seen: set[str] = set()
    for base in bases:
        path = base / "advanced_ip_scanner_MAC.bin"
        key = str(path).casefold()
        if key not in seen and path.is_file():
            seen.add(key)
            paths.append(path)
    return paths


def read_advanced_ip_scanner_cache(
    paths: list[Path] | None = None,
) -> tuple[IpAddressTable, dict[str, str], list[str]]:
    address_candidates: IpAddressTable = {}
    name_candidates: dict[str, set[str]] = {}
    errors: list[str] = []
    for path in paths if paths is not None else advanced_ip_scanner_cache_paths():
        try:
            if path.stat().st_size > MAX_ADVANCED_SCANNER_CACHE_BYTES:
                raise ValueError(tr("fichier trop volumineux"))
            records = parse_advanced_ip_scanner_records(path.read_bytes())
        except (OSError, ValueError, struct.error) as exc:
            errors.append(
                tr(
                    "Cache Advanced IP Scanner illisible ({path}) : {error}",
                    path=path,
                    error=exc,
                )
            )
            continue
        for record in records:
            _append_address(address_candidates, record.mac, record.ip)
            if record.name:
                name_candidates.setdefault(record.mac, set()).add(record.name)

    names = {
        mac: next(iter(values))
        for mac, values in name_candidates.items()
        if len(values) == 1
    }
    return address_candidates, names, errors


def parse_advanced_ip_scanner_cache(data: bytes) -> IpAddressTable:
    candidates: IpAddressTable = {}
    for record in parse_advanced_ip_scanner_records(data):
        _append_address(candidates, record.mac, record.ip)
    return candidates


def parse_advanced_ip_scanner_records(data: bytes) -> list[AdvancedIpScannerRecord]:
    if len(data) < 4:
        raise ValueError(tr("fichier trop court"))
    if len(data) > MAX_ADVANCED_SCANNER_CACHE_BYTES:
        raise ValueError(tr("fichier trop volumineux"))

    position = 0

    def read_u32() -> int:
        nonlocal position
        if position + 4 > len(data):
            raise ValueError(tr("fin de fichier inattendue"))
        value = struct.unpack_from(">I", data, position)[0]
        position += 4
        return value

    def read_variant() -> tuple[int, bytes | str | None]:
        nonlocal position
        type_id = read_u32()
        if position >= len(data):
            raise ValueError(tr("fin de fichier inattendue"))
        is_null = data[position]
        position += 1
        size = read_u32()
        if size == 0xFFFFFFFF or is_null:
            return type_id, None
        if size > len(data) - position:
            raise ValueError(tr("taille de champ invalide"))
        raw = data[position:position + size]
        position += size
        if type_id == 12:  # QMetaType::QByteArray
            return type_id, raw
        if type_id == 10:  # QMetaType::QString
            if size % 2:
                raise ValueError(tr("chaîne UTF-16 invalide"))
            return type_id, raw.decode("utf-16-be")
        raise ValueError(tr("type de champ Qt inconnu : {type_id}", type_id=type_id))

    record_count = read_u32()
    if record_count > 1_000_000:
        raise ValueError(tr("nombre d'entrées invalide"))

    records: list[AdvancedIpScannerRecord] = []
    for _index in range(record_count):
        ip = str(IPv4Address(read_u32()))
        value_count = read_u32()
        if value_count > 16:
            raise ValueError(tr("nombre de champs invalide"))
        values = [read_variant() for _value in range(value_count)]
        mac = next(
            (
                ":".join(f"{octet:02X}" for octet in value)
                for type_id, value in values
                if type_id == 12 and isinstance(value, bytes) and len(value) == 6
            ),
            "",
        )
        raw_name = next(
            (
                value.strip()
                for type_id, value in values
                if type_id == 10 and isinstance(value, str) and value.strip()
            ),
            "",
        )
        if mac:
            records.append(
                AdvancedIpScannerRecord(
                    ip=ip,
                    mac=mac,
                    name=_usable_scanner_name(raw_name, ip, mac),
                )
            )

    if position != len(data):
        raise ValueError(tr("données supplémentaires inattendues"))
    return records


def apply_ip_mac_to_topology(
    topology: Topology,
    arp_table: dict[str, IpAddressValue],
    hostnames: dict[str, str] | None = None,
) -> tuple[int, int]:
    result = apply_ip_mac_changes(topology, arp_table, hostnames)
    return result.ip_updates, result.name_updates


def apply_ip_mac_changes(
    topology: Topology,
    arp_table: dict[str, IpAddressValue],
    hostnames: dict[str, str] | None = None,
) -> IpMacApplyResult:
    ip_updates = 0
    name_updates = 0
    changed_node_ids: set[str] = set()
    hostnames = hostnames or {}
    for node in topology.nodes:
        mac = _node_mac(topology, node)
        if not mac:
            continue
        if mac in arp_table:
            discovered_ips = _address_values(arp_table[mac])
            previous_ips = node_ip_addresses(node)
            previous_primary = node.ip
            discovered_primary = bool(node.metadata.get("arp_discovered_ip"))
            if discovered_ips and (not node.ip or discovered_primary):
                node.ip = discovered_ips[0]
                node.metadata["arp_discovered_ip"] = node.ip
            combined = _unique_addresses([node.ip, *discovered_ips])
            if discovered_ips:
                node.metadata["arp_discovered_ips"] = discovered_ips
                node.metadata["ip_addresses"] = combined
            if previous_primary != node.ip or previous_ips != combined:
                ip_updates += 1
                changed_node_ids.add(node.id)

        hostname = hostnames.get(mac, "").strip()
        if not hostname:
            continue
        name_changed = False
        if node.metadata.get("hostname") != hostname:
            node.metadata["hostname"] = hostname
            name_changed = True
        if _node_name_is_placeholder(node, mac):
            if node.name != hostname:
                node.name = hostname
                name_changed = True
        if name_changed:
            name_updates += 1
            changed_node_ids.add(node.id)
    return IpMacApplyResult(
        ip_updates=ip_updates,
        name_updates=name_updates,
        changed_node_ids=frozenset(changed_node_ids),
    )


def apply_arp_to_topology(topology: Topology, arp_table: dict[str, IpAddressValue]) -> int:
    ip_updates, _name_updates = apply_ip_mac_to_topology(topology, arp_table)
    return ip_updates


def topology_macs_requiring_ip(topology: Topology) -> set[str]:
    required: set[str] = set()
    for node in topology.nodes:
        if node.ip and not node.metadata.get("arp_discovered_ip"):
            continue
        mac = _node_mac(topology, node)
        if mac:
            required.add(mac)
    return required


def _node_mac(topology: Topology, node: Node) -> str:
    candidates = [
        str(node.metadata.get("mac_address", "")),
        str(node.metadata.get("remote_port", "")),
        str(node.metadata.get("lldp_remote_port", "")),
        str(node.metadata.get("lldp_placeholder_key", "")),
        node.name,
    ]
    for link in topology.links:
        if link.source == node.id:
            candidates.append(link.source_port)
            candidates.append(link.target_port)
        elif link.target == node.id:
            candidates.append(link.target_port)
            candidates.append(link.source_port)
    for value in candidates:
        mac = normalize_mac(value).upper()
        if mac and len(mac) == 17:
            node.metadata["mac_address"] = mac
            return mac
    return ""


def _node_name_is_placeholder(node: Node, mac: str) -> bool:
    if str(node.metadata.get("device_class", "unknown")) == "network":
        return False
    name = node.name.strip()
    normalized = name.casefold()
    vendor = str(node.metadata.get("oui_vendor", "")).strip().casefold()
    generic_names = {
        "",
        "terminal",
        "endpoint",
        "device",
        "équipement",
        "equipement",
        "unknown",
        "inconnu",
        "other",
        "autre",
    }
    return (
        normalized in generic_names
        or normalize_mac(name).upper() == mac
        or (node.ip and name == node.ip)
        or normalized.startswith(("voisin ", "neighbor "))
        or (vendor and normalized == vendor)
    )


def _usable_scanner_name(value: str, ip: str, mac: str) -> str:
    name = value.strip()
    if not name or name in {"-", "?"} or name == ip:
        return ""
    try:
        ip_address(name)
        return ""
    except ValueError:
        pass
    if normalize_mac(name).upper() == mac:
        return ""
    if not any(character.isalpha() for character in name):
        return ""
    return name


def infer_default_networks(topology: Topology) -> list[str]:
    networks: list[str] = []
    seen: set[str] = set()
    for node in topology.nodes:
        for node_ip in node_ip_addresses(node):
            try:
                address = ip_address(node_ip)
            except ValueError:
                continue
            if address.version != 4:
                continue
            parts = node_ip.split(".")
            network = ".".join(parts[:3] + ["0"]) + "/24"
            if network not in seen:
                seen.add(network)
                networks.append(network)
    return networks


def _append_address(table: IpAddressTable, mac: str, address: str) -> None:
    values = table.setdefault(mac, [])
    if address and address not in values:
        values.append(address)


def _address_values(value: IpAddressValue | object) -> list[str]:
    raw_values = value if isinstance(value, (list, tuple, set)) else [value]
    addresses: list[str] = []
    for raw in raw_values:
        text = str(raw).strip()
        try:
            address = ip_address(text)
        except ValueError:
            continue
        if address.version == 4 and str(address) not in addresses:
            addresses.append(str(address))
    return addresses


def _canonical_address_table(table: dict[str, IpAddressValue]) -> IpAddressTable:
    canonical: IpAddressTable = {}
    for mac, value in table.items():
        normalized = normalize_mac(str(mac)).upper()
        if not normalized:
            continue
        for address in _address_values(value):
            _append_address(canonical, normalized, address)
    return canonical


def _merge_address_tables(*tables: dict[str, IpAddressValue]) -> IpAddressTable:
    merged: IpAddressTable = {}
    for table in tables:
        canonical = _canonical_address_table(table)
        for mac, addresses in canonical.items():
            for address in addresses:
                _append_address(merged, mac, address)
    return merged


def _unique_addresses(values: list[str]) -> list[str]:
    addresses: list[str] = []
    for value in values:
        text = str(value).strip()
        if text and text not in addresses:
            addresses.append(text)
    return addresses


def _expand_networks(
    networks: list[str],
    errors: list[str],
    max_targets: int = MAX_ARP_TARGETS,
) -> list[str]:
    targets: list[str] = []
    seen: set[str] = set()
    limit_reached = False
    for raw in networks:
        item = raw.strip()
        if not item:
            continue
        try:
            if "/" in item:
                hosts = (str(ip) for ip in ip_network(item, strict=False).hosts())
            else:
                hosts = (str(ip_address(item)),)
        except ValueError as exc:
            errors.append(tr("Cible ARP ignorée '{target}' : {error}", target=item, error=exc))
            continue
        for host in hosts:
            if host not in seen:
                seen.add(host)
                targets.append(host)
                if len(targets) >= max_targets:
                    limit_reached = True
                    break
        if limit_reached:
            break
    if limit_reached:
        errors.append(
            tr(
                "Analyse ARP limitée à {count} adresses. Découpez les grands réseaux en sous-réseaux plus petits.",
                count=max_targets,
            )
        )
    return targets


def _normalize_target_macs(values: set[str] | None) -> set[str]:
    if values is None:
        return set()
    return {
        normalized
        for value in values
        if (normalized := normalize_mac(value).upper()) and len(normalized) == 17
    }


def read_local_ipv4_networks() -> list[IPv4Network]:
    if platform.system().lower() != "windows":
        return []
    command = [
        "powershell.exe",
        "-NoProfile",
        "-NonInteractive",
        "-Command",
        (
            "Get-NetIPAddress -AddressFamily IPv4 | "
            "Where-Object {$_.AddressState -eq 'Preferred' -and $_.IPAddress -ne '127.0.0.1'} | "
            "Select-Object IPAddress,PrefixLength | ConvertTo-Json -Compress"
        ),
    ]
    try:
        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
            **_hidden_process_options(),
        )
        if result.returncode != 0 or not result.stdout.strip():
            return []
        payload = json.loads(result.stdout)
    except (OSError, subprocess.SubprocessError, json.JSONDecodeError):
        return []

    items = payload if isinstance(payload, list) else [payload]
    networks: list[IPv4Network] = []
    seen: set[str] = set()
    for item in items:
        if not isinstance(item, dict):
            continue
        try:
            network = ip_network(
                f"{item.get('IPAddress', '')}/{int(item.get('PrefixLength', 32))}",
                strict=False,
            )
        except (TypeError, ValueError):
            continue
        if isinstance(network, IPv4Network) and str(network) not in seen:
            seen.add(str(network))
            networks.append(network)
    return networks


def _parse_networks(values: list[str]) -> list[IPv4Network]:
    networks: list[IPv4Network] = []
    for value in values:
        try:
            network = ip_network(value, strict=False)
        except ValueError:
            continue
        if isinstance(network, IPv4Network):
            networks.append(network)
    return networks


def _filter_local_targets(
    targets: list[str],
    local_networks: list[IPv4Network],
) -> tuple[list[str], int]:
    local: list[str] = []
    skipped = 0
    for target in targets:
        address = IPv4Address(target)
        if any(address in network for network in local_networks):
            local.append(target)
        else:
            skipped += 1
    return local, skipped


def _ping(ip: str, timeout_ms: int) -> None:
    timeout_ms = max(50, timeout_ms)
    system = platform.system().lower()
    if system == "windows":
        command = ["ping", "-n", "1", "-w", str(timeout_ms), ip]
    else:
        command = ["ping", "-c", "1", "-W", str(max(1, round(timeout_ms / 1000))), ip]
    try:
        subprocess.run(
            command,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=max(1, timeout_ms / 1000 + 1),
            **_hidden_process_options(),
        )
    except (OSError, subprocess.SubprocessError):
        return


def _hidden_process_options() -> dict[str, object]:
    if platform.system().lower() != "windows":
        return {}
    startup_info = subprocess.STARTUPINFO()
    startup_info.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    startup_info.wShowWindow = 0
    return {
        "creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0),
        "startupinfo": startup_info,
    }

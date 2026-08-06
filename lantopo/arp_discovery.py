from __future__ import annotations

import platform
import re
import subprocess
from concurrent.futures import ThreadPoolExecutor
from collections.abc import Callable
from ipaddress import ip_address, ip_network

from lantopo.i18n import tr
from lantopo.models import Node, Topology
from lantopo.oui import normalize_mac

MAX_ARP_TARGETS = 4096


def scan_arp(
    networks: list[str],
    timeout_ms: int = 250,
    max_workers: int = 64,
    cancelled: Callable[[], bool] | None = None,
) -> tuple[dict[str, str], list[str]]:
    errors: list[str] = []
    targets = _expand_networks(networks, errors, MAX_ARP_TARGETS)
    if targets:
        def ping_target(ip: str) -> None:
            if not cancelled or not cancelled():
                _ping(str(ip), timeout_ms)

        with ThreadPoolExecutor(max_workers=max(1, max_workers)) as executor:
            list(executor.map(ping_target, targets))
    if cancelled and cancelled():
        return {}, errors
    arp_table, parse_errors = read_arp_cache()
    errors.extend(parse_errors)
    return arp_table, errors


def read_arp_cache() -> tuple[dict[str, str], list[str]]:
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


def parse_arp_output(text: str) -> dict[str, str]:
    table: dict[str, str] = {}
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
        table[mac] = ip
    return table


def apply_arp_to_topology(topology: Topology, arp_table: dict[str, str]) -> int:
    updated = 0
    for node in topology.nodes:
        mac = _node_mac(topology, node)
        if not mac or mac not in arp_table:
            continue
        ip = arp_table[mac]
        if node.ip == ip:
            continue
        if node.ip and not node.metadata.get("arp_discovered_ip"):
            continue
        node.ip = ip
        node.metadata["arp_discovered_ip"] = ip
        updated += 1
    return updated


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


def infer_default_networks(topology: Topology) -> list[str]:
    networks: list[str] = []
    seen: set[str] = set()
    for node in topology.nodes:
        if not node.ip:
            continue
        try:
            address = ip_address(node.ip)
        except ValueError:
            continue
        if address.version != 4:
            continue
        parts = node.ip.split(".")
        network = ".".join(parts[:3] + ["0"]) + "/24"
        if network not in seen:
            seen.add(network)
            networks.append(network)
    return networks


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

from __future__ import annotations

from dataclasses import asdict, dataclass, field, fields
from typing import Any
from uuid import uuid4


def new_id(prefix: str) -> str:
    return f"{prefix}-{uuid4().hex[:10]}"


def class_for_role(role: str) -> str:
    if role in {"access", "distribution", "core", "router", "firewall"}:
        return "network"
    if role in {"endpoint", "server"}:
        return "terminal"
    return "unknown"


@dataclass
class Interface:
    name: str
    description: str = ""
    status: str = "unknown"
    speed: str = ""
    mac: str = ""


@dataclass
class Node:
    id: str = field(default_factory=lambda: new_id("sw"))
    name: str = "Switch"
    ip: str = ""
    model: str = ""
    serial: str = ""
    location: str = ""
    role: str = "access"
    notes: str = ""
    icon: str = ""
    x: float = 120.0
    y: float = 120.0
    interfaces: list[Interface] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Node":
        if not isinstance(data, dict):
            return cls()
        allowed = {item.name for item in fields(cls)}
        values = {key: value for key, value in data.items() if key in allowed}
        interface_fields = {item.name for item in fields(Interface)}
        raw_interfaces = values.get("interfaces", [])
        values["interfaces"] = [
            Interface(**{key: value for key, value in interface.items() if key in interface_fields})
            for interface in raw_interfaces
            if isinstance(interface, dict)
        ] if isinstance(raw_interfaces, list) else []
        if not isinstance(values.get("metadata", {}), dict):
            values["metadata"] = {}
        for coordinate in ("x", "y"):
            try:
                values[coordinate] = float(values.get(coordinate, 120.0))
            except (TypeError, ValueError):
                values[coordinate] = 120.0
        return cls(**values)


@dataclass
class Link:
    id: str = field(default_factory=lambda: new_id("lnk"))
    source: str = ""
    target: str = ""
    source_port: str = ""
    target_port: str = ""
    speed: str = ""
    protocol: str = "manual"
    notes: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Link":
        if not isinstance(data, dict):
            return cls()
        allowed = {item.name for item in fields(cls)}
        values = {key: value for key, value in data.items() if key in allowed}
        if not isinstance(values.get("metadata", {}), dict):
            values["metadata"] = {}
        return cls(**values)


@dataclass
class Topology:
    name: str = "Nouvelle topologie"
    nodes: list[Node] = field(default_factory=list)
    links: list[Link] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "version": 1,
            "name": self.name,
            "metadata": self.metadata,
            "nodes": [asdict(node) for node in self.nodes],
            "links": [asdict(link) for link in self.links],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Topology":
        if not isinstance(data, dict):
            return cls()
        raw_nodes = data.get("nodes", [])
        raw_links = data.get("links", [])
        metadata = data.get("metadata", {})
        return cls(
            name=data.get("name", "Topologie"),
            metadata=metadata if isinstance(metadata, dict) else {},
            nodes=[Node.from_dict(item) for item in raw_nodes if isinstance(item, dict)]
            if isinstance(raw_nodes, list) else [],
            links=[Link.from_dict(item) for item in raw_links if isinstance(item, dict)]
            if isinstance(raw_links, list) else [],
        )

    def node_by_id(self, node_id: str) -> Node | None:
        return next((node for node in self.nodes if node.id == node_id), None)

    def remove_node(self, node_id: str) -> None:
        self.nodes = [node for node in self.nodes if node.id != node_id]
        self.links = [
            link for link in self.links
            if link.source != node_id and link.target != node_id
        ]


def node_ip_addresses(node: Node) -> list[str]:
    """Return the primary and additional cached addresses without duplicates."""
    addresses: list[str] = []

    def append(value: object) -> None:
        text = str(value).strip()
        if text and text not in addresses:
            addresses.append(text)

    append(node.ip)
    stored = node.metadata.get("ip_addresses", [])
    if isinstance(stored, (list, tuple, set)):
        for value in stored:
            append(value)
    elif stored:
        append(stored)
    return addresses


def node_ip_text(node: Node, separator: str = ", ") -> str:
    return separator.join(node_ip_addresses(node))

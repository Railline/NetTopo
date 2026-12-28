from __future__ import annotations

from copy import deepcopy
from collections import defaultdict
from collections.abc import Callable
from ipaddress import ip_address

from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import QDialog, QLineEdit, QTableWidget, QTableWidgetItem, QVBoxLayout

from lantopo.layout import auto_layout
from lantopo.i18n import tr
from lantopo.models import Link, Node, Topology, node_ip_text
from lantopo.oui import vendor_for_mac
from lantopo.ports import port_key
from lantopo.vlans import observation_index
from lantopo.ui.canvas import TopologyScene, TopologyView, node_device_class, node_mac_address


class TerminalCanvasDialog(QDialog):
    def __init__(
        self,
        topology: Topology,
        switch: Node,
        parent=None,
        initial_query: str = "",
        blink_node_id: str = "",
        edit_group: Callable[[set[str]], bool] | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("Terminaux connectés à {name}", name=switch.name))
        self.resize(1100, 760)
        self.switch = switch
        self.observations = observation_index(switch)
        self.source_topology = topology
        self.source_nodes_by_id = {node.id: node for node in topology.nodes}
        self.mac_rows_by_mac, self.mac_rows_by_port = self._build_mac_table_indexes()
        self.blink_node_id = blink_node_id
        self.search = QLineEdit(initial_query)
        self.search.setPlaceholderText(tr("Rechercher par MAC, OUI, IP ou nom..."))
        self.table = QTableWidget()
        self.scene = TopologyScene()
        if hasattr(parent, "scene"):
            self.scene.layers = parent.scene.layers
        self.view = TopologyView(self.scene)
        self.view.on_node_double_clicked = None
        if edit_group:
            def reclassify(ids: set[str]) -> None:
                if edit_group(ids):
                    if node_device_class(self.switch) != "network":
                        self.accept()
                    else:
                        self.apply_search(self.search.text())
            self.view.on_group_edit = reclassify

        layout = QVBoxLayout(self)
        layout.addWidget(self.search)
        layout.addWidget(self.view, 1)
        layout.addWidget(self.table)

        self.terminal_topology = self._build_terminal_topology(initial_query.strip().lower())
        auto_layout(self.terminal_topology)
        self.scene.set_topology(self.terminal_topology)
        self.refresh_table()
        if blink_node_id:
            self.scene.blink_node(blink_node_id)
        self.view.fit_topology(self.scene.itemsBoundingRect())
        self.search_timer = QTimer(self)
        self.search_timer.setSingleShot(True)
        self.search_timer.setInterval(180)
        self.search_timer.timeout.connect(lambda: self.apply_search(self.search.text()))
        self.search.textChanged.connect(lambda _text: self.search_timer.start())

    def apply_search(self, text: str) -> None:
        self.terminal_topology = self._build_terminal_topology(text.strip().lower())
        auto_layout(self.terminal_topology)
        self.scene.set_topology(self.terminal_topology)
        self.refresh_table()
        if self.blink_node_id:
            self.scene.blink_node(self.blink_node_id)
        self.view.fit_topology(self.scene.itemsBoundingRect())

    def _build_terminal_topology(self, query: str) -> Topology:
        switch_copy = deepcopy(self.switch)
        switch_copy.x = 120
        switch_copy.y = 120
        nodes = [switch_copy]
        links: list[Link] = []
        added_ids = {switch_copy.id}

        for link in self.source_topology.links:
            if link.source == self.switch.id:
                terminal = self.source_nodes_by_id.get(link.target)
                source_port = link.source_port
                terminal_port = link.target_port
            elif link.target == self.switch.id:
                terminal = self.source_nodes_by_id.get(link.source)
                source_port = link.target_port
                terminal_port = link.source_port
            else:
                continue
            if not terminal or node_device_class(terminal) != "terminal":
                continue
            terminal_copy = deepcopy(terminal)
            if link.metadata.get("snmp_missing"):
                terminal_copy.metadata["snmp_missing"] = True
            self._enrich_terminal(terminal_copy, link, source_port)
            vids = self.observations.get((node_mac_address(terminal_copy).upper(), port_key(source_port)), set())
            if self.scene.layers.vlan and self.scene.layers.vlan not in vids and terminal.id != self.blink_node_id:
                continue
            terminal_copy.metadata["observed_vlans"] = ", ".join(sorted(vids, key=int))
            if query and not self._matches(terminal_copy, query):
                continue
            terminal_copy.x = 420 + (len(nodes) % 5) * 230
            terminal_copy.y = 120 + (len(nodes) // 5) * 190
            nodes.append(terminal_copy)
            added_ids.add(terminal_copy.id)
            links.append(
                Link(
                    source=switch_copy.id,
                    target=terminal_copy.id,
                    source_port=source_port,
                    target_port="" if link.protocol == "mac-table" else terminal_port,
                    protocol=link.protocol,
                    speed=link.speed,
                    metadata=dict(link.metadata),
                )
            )
        return Topology(name=tr("Terminaux connectés à {name}", name=self.switch.name), nodes=nodes, links=links)

    def _matches(self, node: Node, query: str) -> bool:
        mac = node_mac_address(node)
        vendor = self._vendor(node)
        haystack = " ".join([node.name, node_ip_text(node), mac, vendor]).lower()
        return query in haystack

    def refresh_table(self) -> None:
        terminals = [
            node for node in self.terminal_topology.nodes
            if node_device_class(node) == "terminal"
        ]
        self.table.setRowCount(len(terminals))
        self.table.setColumnCount(6)
        self.table.setHorizontalHeaderLabels([tr("Nom"), "IP", "MAC", "OUI", tr("Port du switch"), "VLAN"])
        for row, node in enumerate(terminals):
            port = str(node.metadata.get("switch_port", "")) or "-"
            if node.metadata.get("snmp_missing"):
                port += " (" + tr("Dernier raccordement connu") + ")"
            values = [
                node.name,
                node_ip_text(node) or "-",
                node_mac_address(node) or "-",
                self._vendor(node) or "-",
                port,
                node.metadata.get("observed_vlans") or tr("VLAN inconnu"),
            ]
            for column, value in enumerate(values):
                item = QTableWidgetItem(value)
                item.setFlags(item.flags() | Qt.ItemIsSelectable | Qt.ItemIsEnabled)
                self.table.setItem(row, column, item)
        self.table.resizeColumnsToContents()

    def _enrich_terminal(self, node: Node, link: Link, switch_port: str) -> None:
        mac = node_mac_address(node)
        if not mac:
            remote_value = link.target_port if link.source == self.switch.id else link.source_port
            mac = node_mac_address(Node(name=remote_value, metadata={"mac_address": remote_value}))
        # A new device on the old port must not supply the missing device's IP or OUI.
        missing = link.metadata.get("snmp_missing") or link.metadata.get("mac_missing_scans")
        mac_row = {} if missing else self._mac_table_row(mac, switch_port)
        if mac:
            node.metadata["mac_address"] = mac
        if not node.ip:
            candidate = str(mac_row.get("ip", "")) if mac_row else ""
            if not candidate:
                candidate = link.target_port if link.source == self.switch.id else link.source_port
            if _is_ip(candidate):
                node.ip = candidate
        vendor = str(mac_row.get("vendor", "")) if mac_row else ""
        if not vendor:
            vendor = self._vendor(node)
        if vendor:
            node.metadata["oui_vendor"] = vendor
        speed = str(mac_row.get("speed", "")) if mac_row else ""
        if speed and not link.speed:
            link.speed = speed
        node.metadata["switch_port"] = switch_port

    def _vendor(self, node: Node) -> str:
        mac = node_mac_address(node)
        vendor = str(node.metadata.get("oui_vendor", ""))
        if (not vendor or vendor == "OUI inconnu") and mac:
            vendor = vendor_for_mac(mac)
        return "" if vendor == "OUI inconnu" else vendor

    def _mac_table_row(self, mac: str, switch_port: str) -> dict[str, str]:
        clean_mac = mac.upper().strip()
        clean_port = switch_port.strip().lower().replace(" ", "")
        if clean_mac and clean_mac in self.mac_rows_by_mac:
            return self.mac_rows_by_mac[clean_mac]
        return self.mac_rows_by_port.get(clean_port, {}) if clean_port else {}

    def _build_mac_table_indexes(self) -> tuple[dict[str, dict[str, str]], dict[str, dict[str, str]]]:
        rows = self.switch.metadata.get("mac_table", [])
        if not isinstance(rows, list):
            return {}, {}
        by_mac: dict[str, dict[str, str]] = {}
        by_port_rows: dict[str, list[dict[str, str]]] = defaultdict(list)
        for raw_row in rows:
            if not isinstance(raw_row, dict):
                continue
            row = {str(key): str(value) for key, value in raw_row.items()}
            mac = row.get("mac", "").upper().strip()
            port = row.get("port", "").strip().lower().replace(" ", "")
            if mac:
                by_mac[mac] = row
            if port:
                by_port_rows[port].append(row)
        unique_ports = {
            port: port_rows[0]
            for port, port_rows in by_port_rows.items()
            if len(port_rows) == 1
        }
        return by_mac, unique_ports


def _is_ip(value: str) -> bool:
    try:
        ip_address(value)
    except ValueError:
        return False
    return True

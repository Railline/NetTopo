from __future__ import annotations

from collections.abc import Callable
from math import atan2, degrees, hypot

from PySide6.QtCore import QPoint, QPointF, QRectF, QSignalBlocker, QTimer, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtSvgWidgets import QGraphicsSvgItem
from PySide6.QtWidgets import (
    QApplication,
    QGraphicsItem,
    QGraphicsPathItem,
    QGraphicsPixmapItem,
    QGraphicsScene,
    QGraphicsTextItem,
    QGraphicsView,
    QMenu,
)

from lantopo.assets import resolve_icon_path
from lantopo.i18n import role_label, tr
from lantopo.link_style import speed_color
from lantopo.models import Link, Node, Topology, class_for_role, node_ip_text
from lantopo.vlans import Layers, observation_index, port_vlans
from lantopo.oui import normalize_mac, vendor_for_mac
from lantopo.ports import port_key
from lantopo.snmp_discovery import decode_snmp_identifier, decode_snmp_text
from lantopo.ui.theme import CANVAS_BACKGROUND


class NodeItem(QGraphicsItem):
    DEFAULT_WIDTH = 170
    DEFAULT_HEIGHT = 132

    def __init__(self, node: Node) -> None:
        super().__init__()
        self.node = node
        self.ensure_minimum_size()
        self.icon_item: QGraphicsPixmapItem | QGraphicsSvgItem | None = None
        self._resizing = False
        self._resize_start_pos = QPointF()
        self._resize_start_size = (self.width, self.height)
        self.setFlags(
            QGraphicsItem.ItemIsMovable
            | QGraphicsItem.ItemIsSelectable
            | QGraphicsItem.ItemSendsGeometryChanges
        )
        self.setAcceptHoverEvents(True)
        self.setPos(node.x, node.y)

    def boundingRect(self) -> QRectF:
        return QRectF(-self.width / 2, -self.height / 2, self.width, self.height)

    @property
    def width(self) -> float:
        return float(self.node.metadata.get("node_width", self.DEFAULT_WIDTH))

    @property
    def height(self) -> float:
        return float(self.node.metadata.get("node_height", self.DEFAULT_HEIGHT))

    def ensure_minimum_size(self) -> None:
        lines = _node_display_lines(self.node)
        longest = max((len(line) for line in lines if line), default=12)
        min_width = max(self.DEFAULT_WIDTH, min(760.0, longest * 7.2 + 34))
        line_count = max(2, len([line for line in lines if line]))
        min_height = max(self.DEFAULT_HEIGHT, 72.0 + line_count * 20.0)
        if self.width < min_width:
            self.node.metadata["node_width"] = min_width
        if self.height < min_height:
            self.node.metadata["node_height"] = min_height

    def refresh_from_model(self) -> None:
        self.prepareGeometryChange()
        self.ensure_minimum_size()
        self.update()

    def paint(self, painter: QPainter, option, widget=None) -> None:
        rect = self.boundingRect()
        selected = self.isSelected()
        blink = bool(self.node.metadata.get("_blink_on"))
        bg = QColor("#18202a") if not selected else QColor("#20375a")
        border = QColor("#ff9f1c") if blink else (QColor("#3a4a5b") if not selected else QColor("#4f92ff"))
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setBrush(bg)
        painter.setPen(QPen(border, 3 if blink else 1.4))
        painter.drawRoundedRect(rect, 7, 7)
        if self.isSelected():
            painter.setBrush(QColor("#4f92ff"))
            painter.setPen(Qt.NoPen)
            painter.drawRect(QRectF(rect.right() - 12, rect.bottom() - 12, 8, 8))

        text_width = self.width - 18
        icon_size = max(44.0, min(self.width * 0.38, self.height * 0.38, 96.0))
        icon_rect = QRectF(-icon_size / 2, rect.top() + 10, icon_size, icon_size)
        text_top = icon_rect.bottom() + 6
        icon_path = resolve_icon_path(self.node.icon)
        if icon_path:
            pixmap = QPixmap(str(icon_path))
            if not pixmap.isNull():
                target = _fit_rect(pixmap.width(), pixmap.height(), icon_rect)
                painter.drawPixmap(target.toRect(), pixmap, pixmap.rect())
            else:
                self._draw_default_icon(painter, icon_rect)
        else:
            self._draw_default_icon(painter, icon_rect)

        mac = node_mac_address(self.node)
        vendor = str(self.node.metadata.get("oui_vendor", ""))
        if (not vendor or vendor == "OUI inconnu") and mac:
            vendor = vendor_for_mac(mac)
        if vendor == "OUI inconnu":
            vendor = ""
        ip = node_ip_text(self.node)
        painter.setPen(QColor("#edf4fa"))
        font = QFont("Segoe UI", 9)
        font.setBold(True)
        painter.setFont(font)
        if mac and node_device_class(self.node) == "terminal":
            headline = _clean_terminal_name(self.node.name, mac) or mac
            painter.drawText(QRectF(-text_width / 2, text_top, text_width, 20), Qt.AlignCenter, headline)
            painter.setPen(QColor("#9fb0bf"))
            painter.setFont(QFont("Segoe UI", 8))
            painter.drawText(QRectF(-text_width / 2, text_top + 22, text_width, 16), Qt.AlignCenter, ip or "-")
            painter.drawText(QRectF(-text_width / 2, text_top + 40, text_width, 16), Qt.AlignCenter, vendor or "-")
            painter.drawText(QRectF(-text_width / 2, text_top + 58, text_width, 16), Qt.AlignCenter, mac)
        elif node_device_class(self.node) == "network":
            painter.drawText(QRectF(-text_width / 2, text_top, text_width, 20), Qt.AlignCenter, self.node.name)
            painter.setPen(QColor("#9fb0bf"))
            painter.setFont(QFont("Segoe UI", 8))
            painter.drawText(
                QRectF(-text_width / 2, text_top + 22, text_width, 16),
                Qt.AlignCenter,
                self.node.model or role_label(self.node.role),
            )
            painter.drawText(QRectF(-text_width / 2, text_top + 40, text_width, 16), Qt.AlignCenter, mac or ip)
            if mac and ip:
                painter.drawText(QRectF(-text_width / 2, text_top + 58, text_width, 16), Qt.AlignCenter, ip)
        elif vendor or mac:
            painter.drawText(QRectF(-text_width / 2, text_top, text_width, 20), Qt.AlignCenter, self.node.name)
            painter.setPen(QColor("#9fb0bf"))
            painter.setFont(QFont("Segoe UI", 8))
            first_detail = vendor or mac
            painter.drawText(QRectF(-text_width / 2, text_top + 22, text_width, 16), Qt.AlignCenter, first_detail)
            painter.drawText(QRectF(-text_width / 2, text_top + 40, text_width, 16), Qt.AlignCenter, ip or (mac if first_detail != mac else ""))
        else:
            painter.drawText(QRectF(-text_width / 2, text_top, text_width, 20), Qt.AlignCenter, self.node.name)
            painter.setPen(QColor("#9fb0bf"))
            painter.setFont(QFont("Segoe UI", 8))
            subtitle = self.node.model or ip or role_label(self.node.role)
            painter.drawText(QRectF(-text_width / 2, text_top + 24, text_width, 18), Qt.AlignCenter, subtitle)

    def _draw_default_icon(self, painter: QPainter, rect: QRectF) -> None:
        painter.setBrush(QColor("#276ef1"))
        painter.setPen(Qt.NoPen)
        painter.drawRoundedRect(rect, 6, 6)
        painter.setPen(QPen(QColor("#d9e8ff"), 2))
        y_values = [rect.top() + 14, rect.top() + 24, rect.top() + 34]
        for y in y_values:
            painter.drawLine(rect.left() + 10, y, rect.right() - 10, y)

    def itemChange(self, change: QGraphicsItem.GraphicsItemChange, value):
        if change == QGraphicsItem.ItemPositionChange:
            scene = self.scene()
            if isinstance(scene, TopologyScene):
                return scene.snap_position(self, value)
        if change == QGraphicsItem.ItemPositionHasChanged:
            pos = self.pos()
            self.node.x = pos.x()
            self.node.y = pos.y()
            scene = self.scene()
            if isinstance(scene, TopologyScene):
                scene.update_links_for_node(self.node.id)
        return super().itemChange(change, value)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.LeftButton and self._resize_handle_rect().contains(event.pos()):
            self._resizing = True
            self._resize_start_pos = event.scenePos()
            self._resize_start_size = (self.width, self.height)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._resizing:
            delta = event.scenePos() - self._resize_start_pos
            self.prepareGeometryChange()
            self.node.metadata["node_width"] = max(self.DEFAULT_WIDTH, self._resize_start_size[0] + delta.x())
            self.node.metadata["node_height"] = max(self.DEFAULT_HEIGHT, self._resize_start_size[1] + delta.y())
            self.ensure_minimum_size()
            self.update()
            scene = self.scene()
            if isinstance(scene, TopologyScene):
                scene.update_links_for_node(self.node.id)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if self._resizing:
            self._resizing = False
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def _resize_handle_rect(self) -> QRectF:
        rect = self.boundingRect()
        return QRectF(rect.right() - 18, rect.bottom() - 18, 18, 18)


class LinkItem(QGraphicsPathItem):
    def __init__(self, link: Link, source: NodeItem, target: NodeItem, layers=Layers(), observations=None) -> None:
        super().__init__()
        self.link = link
        self.source = source
        self.target = target
        self.layers = layers
        ends = [(source.node, link.source_port), (target.node, link.target_port)]
        groups = [port_vlans(node, port) for node, port in ends]
        self.trunk = any(len(g) > 1 and "tagged" in g.values() for g in groups)
        known = [set(g) for g in groups if g]
        self.vids = set.intersection(*known) if known else set()
        for i, (node, _) in enumerate(ends):
            if node_device_class(node) == "terminal":
                switch, port = ends[1-i]
                index = observations.get(switch.id, {}) if observations is not None else observation_index(switch)
                self.vids = index.get((node_mac_address(node).upper(), port_key(port)), set())
                self.trunk = False
        self.setToolTip("\n".join(f"{n.name} · {p or '?'}: " +
                        (", ".join(f"{v} ({tr({'tagged': 'tagué', 'untagged': 'non tagué', 'member': 'membre'}.get(kind, kind))})" for v, kind in g.items()) or tr("VLAN inconnu"))
                        for (n, p), g in zip(ends, groups)))
        self.source_label = self._make_label()
        self.target_label = self._make_label()
        self.speed_label = self._make_label()
        self.setZValue(-10)
        self.refresh()

    def _make_label(self) -> QGraphicsTextItem:
        label = QGraphicsTextItem(self)
        label.setDefaultTextColor(QColor("#edf4fa"))
        label_font = QFont("Segoe UI", 11)
        label_font.setBold(True)
        label.setFont(label_font)
        label.setZValue(20)
        return label

    def refresh(self) -> None:
        src = self.source.pos()
        dst = self.target.pos()
        path = QPainterPath(src)
        path.lineTo(dst)
        self.setPath(path)
        missing = self.link.metadata.get("snmp_missing")
        if missing:
            self.setPen(QPen(QColor("#f5ad48"), 3, Qt.DashLine))
        elif self.link.metadata.get("offline"):
            self.setPen(QPen(QColor("#e05260"), 3, Qt.DashLine))
        else:
            color = speed_color(self.link.speed) if self.layers.mode == "speed" else "#84939e"
            if self.layers.mode == "vlan" and self.vids and (
                not self.layers.vlan or self.layers.vlan in self.vids
            ):
                color = self.layers.accent
            self.setPen(QPen(QColor(color), 3))
        self.source_label.setPlainText(decode_snmp_identifier(self.link.source_port) if self.layers.ports else "")
        self.target_label.setPlainText(decode_snmp_identifier(self.link.target_port) if self.layers.ports else "")
        self.speed_label.setPlainText("")
        traffic = str(self.link.metadata.get("traffic", ""))
        badges = []
        if self.layers.trunks and self.trunk:
            badges.append("Trunk")
        if self.layers.mode == "vlan":
            badges.append("VLAN " + ", ".join(sorted(self.vids, key=int)) if 0 < len(self.vids) <= 3
                          else f"{len(self.vids)} VLAN" if self.vids else tr("VLAN inconnu"))
        if missing:
            badges.append(tr("Dernier raccordement connu"))
        elif traffic and self.layers.traffic:
            badges.append(traffic)
        self.speed_label.setPlainText(" · ".join(badges))
        normal_offset = max(
            16.0,
            (self.source_label.boundingRect().height() + self.target_label.boundingRect().height()) / 4 + 5.0,
        )
        self._position_endpoint_label(self.source_label, self.source, src, dst, normal_offset)
        self._position_endpoint_label(self.target_label, self.target, dst, src, normal_offset)
        self._position_center_label(self.speed_label)

    def _position_endpoint_label(
        self,
        label: QGraphicsTextItem,
        node: NodeItem,
        origin: QPointF,
        other: QPointF,
        normal_offset: float,
    ) -> None:
        label.setVisible(bool(label.toPlainText()))
        if not label.isVisible():
            return
        dx = other.x() - origin.x()
        dy = other.y() - origin.y()
        length = hypot(dx, dy) or 1.0
        ux = dx / length
        uy = dy / length
        edge_distance = _node_edge_distance(node, ux, uy)
        rect = label.boundingRect()
        # The label is rotated along the link, so its width always occupies the
        # link axis. Using its unrotated height here made vertical labels enter
        # the node rectangle.
        half_label_along_link = rect.width() / 2
        distance = edge_distance + 8.0 + half_label_along_link
        center = QPointF(origin.x() + ux * distance, origin.y() + uy * distance)
        center += QPointF(-uy * normal_offset, ux * normal_offset)
        angle = degrees(atan2(dy, dx))
        if angle > 90 or angle < -90:
            angle += 180
        label.setTransformOriginPoint(rect.center())
        label.setRotation(angle)
        label.setPos(center - QPointF(rect.width() / 2, rect.height() / 2))

    def _position_center_label(self, label: QGraphicsTextItem) -> None:
        label.setVisible(bool(label.toPlainText()))
        if not label.isVisible():
            return
        path = self.path()
        center = path.pointAtPercent(0.5)
        before = path.pointAtPercent(0.49)
        after = path.pointAtPercent(0.51)
        dx = after.x() - before.x()
        dy = after.y() - before.y()
        length = hypot(dx, dy) or 1.0
        offset = QPointF((-dy / length) * 34, (dx / length) * 34)
        rect = label.boundingRect()
        label.setPos(center + offset - QPointF(rect.width() / 2, rect.height() / 2))


class TopologyScene(QGraphicsScene):
    def __init__(self) -> None:
        super().__init__()
        self.base_rect = QRectF(-2500, -1800, 5000, 3600)
        self.setSceneRect(self.base_rect)
        self.topology = Topology()
        self.layers = Layers()
        self.observations = {}
        self.node_items: dict[str, NodeItem] = {}
        self.link_items: dict[str, LinkItem] = {}
        self.show_network = True
        self.show_terminals = True
        self.show_unknown = True
        self.alignment_guides: tuple[float | None, float | None] = (None, None)

    def set_topology(self, topology: Topology) -> None:
        selected = ({item.node.id for item in self.selectedItems() if isinstance(item, NodeItem)}
                    if topology is self.topology else set())
        self.clear()
        self.topology = topology
        self.observations = {n.id: observation_index(n) for n in topology.nodes}
        self.node_items.clear()
        self.link_items.clear()
        for node in topology.nodes:
            if self._node_is_enabled(node):
                self.add_node_item(node)
        for link in topology.links:
            self.add_link_item(link)
        if selected:
            with QSignalBlocker(self):
                for node_id in selected & self.node_items.keys():
                    self.node_items[node_id].setSelected(True)
            self.selectionChanged.emit()
        self.expand_to_items()

    def add_node_item(self, node: Node) -> NodeItem:
        item = NodeItem(node)
        self.node_items[node.id] = item
        self.addItem(item)
        self.expand_to_include(item.sceneBoundingRect())
        return item

    def add_link_item(self, link: Link) -> LinkItem | None:
        source = self.node_items.get(link.source)
        target = self.node_items.get(link.target)
        if not source or not target:
            return None
        item = LinkItem(link, source, target, self.layers, self.observations)
        self.link_items[link.id] = item
        self.addItem(item)
        return item

    def refresh(self) -> None:
        self.set_topology(self.topology)

    def set_layers(self, layers: Layers) -> None:
        self.layers = layers
        for item in self.link_items.values():
            item.layers = layers
            item.refresh()

    def refresh_nodes(self, node_ids: set[str] | frozenset[str]) -> None:
        if not node_ids:
            return
        visible_ids: set[str] = set()
        for node_id in node_ids:
            item = self.node_items.get(node_id)
            if item:
                item.refresh_from_model()
                visible_ids.add(node_id)
        if not visible_ids:
            return
        for item in self.link_items.values():
            if item.link.source in visible_ids or item.link.target in visible_ids:
                item.refresh()
        for node_id in visible_ids:
            self.expand_to_include(self.node_items[node_id].sceneBoundingRect())
        self.update()

    def refresh_links(self) -> None:
        for item in self.link_items.values():
            item.refresh()
        self.update()

    def blink_node(self, node_id: str, duration_ms: int = 3000) -> None:
        item = self.node_items.get(node_id)
        if not item:
            return
        ticks = max(1, duration_ms // 250)
        state = {"count": 0}

        def toggle() -> None:
            state["count"] += 1
            item.node.metadata["_blink_on"] = not bool(item.node.metadata.get("_blink_on"))
            item.update()
            if state["count"] >= ticks:
                timer.stop()
                item.node.metadata.pop("_blink_on", None)
                item.update()

        timer = QTimer(self)
        timer.timeout.connect(toggle)
        timer.start(250)
        toggle()

    def set_filters(self, show_network: bool, show_terminals: bool, show_unknown: bool) -> None:
        changed = (
            self.show_network != show_network
            or self.show_terminals != show_terminals
            or self.show_unknown != show_unknown
        )
        self.show_network = show_network
        self.show_terminals = show_terminals
        self.show_unknown = show_unknown
        if changed:
            self.set_topology(self.topology)
        else:
            self.apply_filters()

    def _node_is_enabled(self, node: Node) -> bool:
        node_type = node_device_class(node)
        return (
            (node_type == "network" and self.show_network)
            or (node_type == "terminal" and self.show_terminals)
            or (node_type == "unknown" and self.show_unknown)
        )

    def apply_filters(self) -> None:
        visible_nodes: set[str] = set()
        for node_id, item in self.node_items.items():
            node_type = node_device_class(item.node)
            visible = (
                (node_type == "network" and self.show_network)
                or (node_type == "terminal" and self.show_terminals)
                or (node_type == "unknown" and self.show_unknown)
            )
            item.setVisible(visible)
            if visible:
                visible_nodes.add(node_id)
        for link_id, item in self.link_items.items():
            item.setVisible(item.link.source in visible_nodes and item.link.target in visible_nodes)
        self.expand_to_items()

    def update_links_for_node(self, node_id: str) -> None:
        for link in self.topology.links:
            if link.source == node_id or link.target == node_id:
                item = self.link_items.get(link.id)
                if item:
                    item.refresh()
        node_item = self.node_items.get(node_id)
        if node_item:
            self.expand_to_include(node_item.sceneBoundingRect())

    def snap_position(self, moving_item: NodeItem, position: QPointF) -> QPointF:
        threshold = 12
        snapped = QPointF(position)
        guide_x: float | None = None
        guide_y: float | None = None
        for item in self.node_items.values():
            if item is moving_item or not item.isVisible():
                continue
            other = item.pos()
            if abs(position.x() - other.x()) <= threshold:
                snapped.setX(other.x())
                guide_x = other.x()
            if abs(position.y() - other.y()) <= threshold:
                snapped.setY(other.y())
                guide_y = other.y()
        self.alignment_guides = (guide_x, guide_y)
        self.expand_to_include(QRectF(snapped.x() - moving_item.width, snapped.y() - moving_item.height, moving_item.width * 2, moving_item.height * 2))
        self.update()
        return snapped

    def expand_to_items(self, margin: float = 1000.0) -> None:
        items_rect = self.visible_items_bounding_rect()
        if items_rect.isEmpty():
            self.setSceneRect(self.base_rect)
            return
        target = self.base_rect.united(items_rect.adjusted(-margin, -margin, margin, margin))
        self.setSceneRect(target)

    def visible_items_bounding_rect(self) -> QRectF:
        bounds = QRectF()
        for item in self.items():
            if not item.isVisibleTo(None):
                continue
            item_rect = item.sceneBoundingRect()
            bounds = item_rect if bounds.isNull() else bounds.united(item_rect)
        return bounds

    def expand_to_include(self, rect: QRectF, margin: float = 900.0) -> None:
        if rect.isEmpty():
            return
        current = self.sceneRect()
        target = current.united(rect.adjusted(-margin, -margin, margin, margin))
        if target != current:
            self.setSceneRect(target)

    def expand_for_view_pan(self, view_rect: QRectF, delta: QPoint) -> None:
        current = self.sceneRect()
        extra = 800.0
        target = QRectF(current)
        if delta.x() > 0 and view_rect.left() <= current.left() + 20:
            target.setLeft(current.left() - extra)
        elif delta.x() < 0 and view_rect.right() >= current.right() - 20:
            target.setRight(current.right() + extra)
        if delta.y() > 0 and view_rect.top() <= current.top() + 20:
            target.setTop(current.top() - extra)
        elif delta.y() < 0 and view_rect.bottom() >= current.bottom() - 20:
            target.setBottom(current.bottom() + extra)
        if target != current:
            self.setSceneRect(target)

    def drawForeground(self, painter: QPainter, rect: QRectF) -> None:
        super().drawForeground(painter, rect)
        guide_x, guide_y = self.alignment_guides
        if guide_x is not None or guide_y is not None:
            painter.setPen(QPen(QColor("#4f92ff"), 1.2, Qt.DashLine))
            if guide_x is not None:
                painter.drawLine(guide_x, rect.top(), guide_x, rect.bottom())
            if guide_y is not None:
                painter.drawLine(rect.left(), guide_y, rect.right(), guide_y)


def node_device_class(node: Node) -> str:
    value = str(node.metadata.get("device_class", "")).lower()
    if value in {"network", "terminal"}:
        return value
    return class_for_role(node.role)


def node_mac_address(node: Node) -> str:
    candidates = [
        str(node.metadata.get("mac_address", "")),
        str(node.metadata.get("remote_port", "")),
        str(node.metadata.get("lldp_remote_port", "")),
        str(node.metadata.get("lldp_placeholder_key", "")),
        node.name,
    ]
    for candidate in candidates:
        normalized = normalize_mac(candidate)
        if normalized and len(normalized) == 17:
            return normalized
    return ""


def _clean_terminal_name(name: str, mac: str) -> str:
    lower_name = name.lower()
    if "voisin" in lower_name or normalize_mac(name) == mac:
        return ""
    return name


def _node_display_lines(node: Node) -> list[str]:
    mac = node_mac_address(node)
    ip_text = node_ip_text(node)
    vendor = str(node.metadata.get("oui_vendor", ""))
    if (not vendor or vendor == "OUI inconnu") and mac:
        vendor = vendor_for_mac(mac)
    if vendor == "OUI inconnu":
        vendor = ""
    if node_device_class(node) == "terminal" and mac:
        return [
            decode_snmp_text(_clean_terminal_name(node.name, mac)) or mac,
            ip_text or "-",
            vendor or "-",
            mac,
        ]
    if node_device_class(node) == "network":
        lines = [decode_snmp_text(node.name), decode_snmp_text(node.model) or role_label(node.role), mac or ip_text]
        if mac and ip_text:
            lines.append(ip_text)
        return lines
    return [
        decode_snmp_text(node.name),
        vendor or mac or node.model or ip_text or role_label(node.role),
        ip_text or (mac if vendor else ""),
    ]


def _fit_rect(source_width: int, source_height: int, target: QRectF) -> QRectF:
    if source_width <= 0 or source_height <= 0:
        return target
    scale = min(target.width() / source_width, target.height() / source_height)
    width = source_width * scale
    height = source_height * scale
    return QRectF(
        target.center().x() - width / 2,
        target.center().y() - height / 2,
        width,
        height,
    )


def _node_edge_distance(node: NodeItem, ux: float, uy: float) -> float:
    half_width = max(node.width / 2, 1.0)
    half_height = max(node.height / 2, 1.0)
    return half_width * abs(ux) + half_height * abs(uy)


class TopologyView(QGraphicsView):
    DEFAULT_MIN_ZOOM = 0.08
    MAX_ZOOM = 8.0

    def __init__(self, scene: TopologyScene) -> None:
        super().__init__(scene)
        self._min_zoom = self.DEFAULT_MIN_ZOOM
        self.on_node_double_clicked: Callable[[Node], None] | None = None
        self.on_node_raw_details: Callable[[Node], None] | None = None
        self.on_node_edit: Callable[[Node], None] | None = None
        self.on_group_edit: Callable[[set[str]], object] | None = None
        self.on_node_delete: Callable[[Node], None] | None = None
        self.on_node_terminals: Callable[[Node], None] | None = None
        self.on_node_refresh: Callable[[Node], None] | None = None
        self.on_node_snmp_profile: Callable[[Node], None] | None = None
        self._middle_pan_active = False
        self._middle_pan_pos = QPoint()
        self.setRenderHint(QPainter.Antialiasing)
        self.setDragMode(QGraphicsView.RubberBandDrag)
        self.setViewportUpdateMode(QGraphicsView.BoundingRectViewportUpdate)
        self.setOptimizationFlag(QGraphicsView.DontSavePainterState, True)
        self.setBackgroundBrush(QColor(CANVAS_BACKGROUND))

    def fit_topology(self, bounds: QRectF) -> None:
        self.fitInView(bounds.adjusted(-160, -160, 160, 160), Qt.KeepAspectRatio)
        self._min_zoom = min(self.DEFAULT_MIN_ZOOM, self.transform().m11())

    def wheelEvent(self, event) -> None:
        delta = event.angleDelta().y()
        if not delta:
            event.ignore()
            return
        current = self.transform().m11()
        factor = 1.15 if delta > 0 else 1 / 1.15
        target = max(self._min_zoom, min(self.MAX_ZOOM, current * factor))
        if target != current:
            self.scale(target / current, target / current)
        event.accept()

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.RightButton and self.group_ids_at(event.position().toPoint()):
            event.accept()
            return
        if event.button() == Qt.MiddleButton:
            self._middle_pan_active = True
            self._middle_pan_pos = event.position().toPoint()
            self.setCursor(Qt.ClosedHandCursor)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._middle_pan_active:
            current = event.position().toPoint()
            delta = current - self._middle_pan_pos
            self._middle_pan_pos = current
            scene = self.scene()
            if isinstance(scene, TopologyScene):
                view_rect = self.mapToScene(self.viewport().rect()).boundingRect()
                scene.expand_for_view_pan(view_rect, delta)
            self.horizontalScrollBar().setValue(self.horizontalScrollBar().value() - delta.x())
            self.verticalScrollBar().setValue(self.verticalScrollBar().value() - delta.y())
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MiddleButton and self._middle_pan_active:
            self._middle_pan_active = False
            self.setCursor(Qt.ArrowCursor)
            scene = self.scene()
            if isinstance(scene, TopologyScene):
                scene.alignment_guides = (None, None)
                scene.update()
            event.accept()
            return
        scene = self.scene()
        if isinstance(scene, TopologyScene):
            scene.alignment_guides = (None, None)
            scene.update()
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:
        item = self.itemAt(event.position().toPoint())
        while item and not isinstance(item, NodeItem):
            item = item.parentItem()
        if isinstance(item, NodeItem) and self.on_node_double_clicked:
            self.on_node_double_clicked(item.node)
            return
        super().mouseDoubleClickEvent(event)

    def selected_node_ids(self) -> set[str]:
        return {item.node.id for item in self.scene().selectedItems()
                if isinstance(item, NodeItem) and item.isVisible()}

    def group_ids_at(self, pos: QPoint) -> set[str]:
        if not self.on_group_edit:
            return set()
        selected = self.selected_node_ids()
        if len(selected) > 1:
            item = self.itemAt(pos)
            while item and not isinstance(item, NodeItem):
                item = item.parentItem()
            if isinstance(item, NodeItem) and item.node.id in selected:
                return selected
        return set()

    def contextMenuEvent(self, event) -> None:
        selected = self.group_ids_at(event.pos())
        if selected and self.on_group_edit:
            menu = QMenu(self)
            edit = menu.addAction(tr("Modifier le type de {count} équipements...", count=len(selected)))
            if menu.exec(event.globalPos()) == edit:
                self.on_group_edit(selected)
            event.accept()
            return
        item = self.itemAt(event.pos())
        while item and not isinstance(item, NodeItem):
            item = item.parentItem()
        if not isinstance(item, NodeItem):
            super().contextMenuEvent(event)
            return
        node = item.node
        node_type = node_device_class(node)
        menu = QMenu(self)
        details = None
        terminals = None
        refresh = None
        snmp_profile = None
        edit = None
        delete = None
        if node_type == "network" and self.on_node_refresh:
            refresh = menu.addAction(tr("Actualiser ce switch via SNMP"))
        if node_type == "network" and self.on_node_snmp_profile:
            snmp_profile = menu.addAction(tr("Modifier la connexion SNMP..."))
        if node_type == "network" and self.on_node_raw_details:
            details = menu.addAction(tr("Voir les données SNMP"))
        if node_type == "network" and self.on_node_terminals:
            terminals = menu.addAction(tr("Voir les terminaux connectés"))
        if self.on_node_edit:
            edit = menu.addAction(tr("Modifier l'équipement..."))
        if self.on_node_delete:
            delete = menu.addAction(tr("Supprimer l'équipement"))
        if menu.actions():
            menu.addSeparator()
        copy_ip = menu.addAction(tr("Copier l'adresse IP"))
        copy_mac = menu.addAction(tr("Copier l'adresse MAC"))
        copy_model = menu.addAction(tr("Copier le modèle"))
        copy_all = menu.addAction(tr("Copier toutes les informations"))
        action = menu.exec(event.globalPos())
        if not action:
            return
        if refresh and action == refresh and self.on_node_refresh:
            self.on_node_refresh(node)
            return
        if snmp_profile and action == snmp_profile and self.on_node_snmp_profile:
            self.on_node_snmp_profile(node)
            return
        if details and action == details and self.on_node_raw_details:
            self.on_node_raw_details(node)
            return
        if terminals and action == terminals and self.on_node_terminals:
            self.on_node_terminals(node)
            return
        if edit and action == edit and self.on_node_edit:
            self.on_node_edit(node)
            return
        if delete and action == delete and self.on_node_delete:
            self.on_node_delete(node)
            return
        mac = node_mac_address(node)
        values = {
            copy_ip: node_ip_text(node),
            copy_mac: mac,
            copy_model: node.model,
            copy_all: "\n".join(
                part for part in [
                    f"{tr('Nom')}: {node.name}",
                    f"IP: {node_ip_text(node)}" if node_ip_text(node) else "",
                    f"MAC: {mac}" if mac else "",
                    f"{tr('Modèle')}: {node.model}" if node.model else "",
                    f"{tr('Rôle')}: {role_label(node.role)}" if node.role else "",
                ] if part
            ),
        }
        QApplication.clipboard().setText(values.get(action, ""))

    def drawBackground(self, painter: QPainter, rect: QRectF) -> None:
        super().drawBackground(painter, rect)
        grid = 32
        if grid * self.transform().m11() < 4:
            return
        left = int(rect.left()) - (int(rect.left()) % grid)
        top = int(rect.top()) - (int(rect.top()) % grid)
        painter.setPen(QPen(QColor("#141b22"), 1))
        x = left
        while x < rect.right():
            painter.drawLine(x, rect.top(), x, rect.bottom())
            x += grid
        y = top
        while y < rect.bottom():
            painter.drawLine(rect.left(), y, rect.right(), y)
            y += grid

from __future__ import annotations

from ipaddress import ip_address, ip_network
from urllib.parse import urlparse

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QHeaderView,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTextEdit,
    QSpinBox,
    QDoubleSpinBox,
    QVBoxLayout,
    QWidget,
)

from lantopo.assets import cache_icon_url, icon_label, list_icons
from lantopo.models import Link, Node, Topology
from lantopo.oui import normalize_mac, vendor_for_mac


class NodeDialog(QDialog):
    def __init__(self, node: Node | None = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Equipement")
        self.node = node or Node()

        self.name = QLineEdit(self.node.name)
        self.ip = QLineEdit(self.node.ip)
        self.model = QLineEdit(self.node.model)
        self.serial = QLineEdit(self.node.serial)
        self.location = QLineEdit(self.node.location)
        self.role = QComboBox()
        self.role.addItems(["access", "distribution", "core", "router", "firewall", "server", "endpoint", "other"])
        self.role.setCurrentText(self.node.role)
        self.device_class = QComboBox()
        self.device_class.addItems(["network", "terminal", "unknown"])
        current_class = str(self.node.metadata.get("device_class", "")).lower()
        if current_class not in {"network", "terminal", "unknown"}:
            current_class = "network" if self.node.role in {"access", "distribution", "core", "router", "firewall"} else "unknown"
        self.device_class.setCurrentText(current_class)
        self.icon = QComboBox()
        self.icon.setEditable(True)
        self.icon.addItem("Aucune", "")
        for path in list_icons():
            self.icon.addItem(icon_label(path), str(path))
        if self.node.icon:
            index = self.icon.findData(self.node.icon)
            if index >= 0:
                self.icon.setCurrentIndex(index)
            else:
                self.icon.setCurrentText(self.node.icon)
        browse = QPushButton("Parcourir")
        browse.clicked.connect(self.pick_icon)
        self.notes = QTextEdit(self.node.notes)

        icon_row = QHBoxLayout()
        icon_row.addWidget(self.icon, 1)
        icon_row.addWidget(browse)

        form = QFormLayout()
        form.addRow("Nom", self.name)
        form.addRow("IP", self.ip)
        form.addRow("Modele", self.model)
        form.addRow("Serie", self.serial)
        form.addRow("Emplacement", self.location)
        form.addRow("Role", self.role)
        form.addRow("Classe", self.device_class)
        form.addRow("Icone", icon_row)
        form.addRow("Notes", self.notes)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(buttons)

    def pick_icon(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Choisir une icone",
            "",
            "Images (*.png *.jpg *.jpeg *.webp *.svg)",
        )
        if path:
            self.icon.setCurrentText(path)

    def get_node(self) -> Node:
        self.node.name = self.name.text().strip() or "Switch"
        self.node.ip = self.ip.text().strip()
        self.node.model = self.model.text().strip()
        self.node.serial = self.serial.text().strip()
        self.node.location = self.location.text().strip()
        self.node.role = self.role.currentText()
        self.node.metadata["device_class"] = self.device_class.currentText()
        self.node.metadata["classification_manual"] = True
        current_data = self.icon.currentData()
        current_text = self.icon.currentText().strip()
        if current_data:
            self.node.icon = str(current_data).strip()
        elif current_text and current_text != "Aucune":
            self.node.icon = current_text
            if urlparse(current_text).scheme in {"http", "https"}:
                cache_icon_url(current_text)
        else:
            self.node.icon = ""
        self.node.notes = self.notes.toPlainText().strip()
        return self.node


class LinkDialog(QDialog):
    def __init__(self, topology: Topology, link: Link | None = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Lien")
        self.topology = topology
        self.link = link or Link()

        self.source = QComboBox()
        self.target = QComboBox()
        for node in topology.nodes:
            label = f"{node.name} ({node.ip})" if node.ip else node.name
            self.source.addItem(label, node.id)
            self.target.addItem(label, node.id)

        self.source.setCurrentIndex(max(0, self.source.findData(self.link.source)))
        self.target.setCurrentIndex(max(0, self.target.findData(self.link.target)))

        self.source_port = QLineEdit(self.link.source_port)
        self.target_port = QLineEdit(self.link.target_port)
        self.speed = QLineEdit(self.link.speed)
        self.protocol = QComboBox()
        self.protocol.addItems(["manual", "lldp", "cdp", "mac-table"])
        self.protocol.setCurrentText(self.link.protocol)
        self.notes = QTextEdit(self.link.notes)

        form = QFormLayout()
        form.addRow("Source", self.source)
        form.addRow("Port source", self.source_port)
        form.addRow("Destination", self.target)
        form.addRow("Port destination", self.target_port)
        form.addRow("Vitesse", self.speed)
        form.addRow("Origine", self.protocol)
        form.addRow("Notes", self.notes)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.validate)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(buttons)

    def validate(self) -> None:
        if self.source.currentData() == self.target.currentData():
            QMessageBox.warning(self, "Lien invalide", "La source et la destination doivent etre differentes.")
            return
        self.accept()

    def get_link(self) -> Link:
        self.link.source = self.source.currentData()
        self.link.target = self.target.currentData()
        self.link.source_port = self.source_port.text().strip()
        self.link.target_port = self.target_port.text().strip()
        self.link.speed = self.speed.text().strip()
        self.link.protocol = self.protocol.currentText()
        self.link.notes = self.notes.toPlainText().strip()
        return self.link


class DiscoveryDialog(QDialog):
    def __init__(
        self,
        parent: QWidget | None = None,
        settings: dict[str, object] | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Decouverte SNMP")
        settings = settings or {}

        self.targets = QTextEdit()
        self.targets.setPlaceholderText("192.168.1.10\n192.168.1.20-192.168.1.30\n192.168.10.0/24")
        self.community = QLineEdit(str(settings.get("community", "public")))
        self.version = QComboBox()
        self.version.addItems(["v2c", "v3"])
        self.version.setCurrentText(str(settings.get("version", "v2c")))
        self.username = QLineEdit(str(settings.get("username", "")))
        self.auth_key = QLineEdit(str(settings.get("auth_key", "")))
        self.auth_key.setEchoMode(QLineEdit.Password)
        self.privacy_key = QLineEdit(str(settings.get("privacy_key", "")))
        self.privacy_key.setEchoMode(QLineEdit.Password)
        self.auth_protocol = QComboBox()
        self.auth_protocol.addItems(["SHA", "SHA256", "SHA384", "SHA512", "SHA224", "MD5", "None"])
        self.auth_protocol.setCurrentText(str(settings.get("auth_protocol", "SHA")))
        self.privacy_protocol = QComboBox()
        self.privacy_protocol.addItems(["AES128", "AES192", "AES256", "DES", "3DES", "None"])
        self.privacy_protocol.setCurrentText(str(settings.get("privacy_protocol", "AES128")))
        self.timeout = QLineEdit(str(settings.get("timeout", 1.5)))

        self.form = QFormLayout()
        self.form.addRow(QLabel("Cibles"), self.targets)
        self.form.addRow("Version", self.version)
        self.form.addRow("Community v2c", self.community)
        self.form.addRow("Utilisateur v3", self.username)
        self.form.addRow("Auth protocole v3", self.auth_protocol)
        self.form.addRow("Auth key v3", self.auth_key)
        self.form.addRow("Privacy protocole v3", self.privacy_protocol)
        self.form.addRow("Privacy key v3", self.privacy_key)
        self.form.addRow("Timeout", self.timeout)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addLayout(self.form)
        layout.addWidget(buttons)

        self.version.currentTextChanged.connect(self._update_version_fields)
        self._update_version_fields()

    def _set_form_field_visible(self, field: QWidget, visible: bool) -> None:
        field.setVisible(visible)
        label = self.form.labelForField(field)
        if label is not None:
            label.setVisible(visible)

    def _update_version_fields(self) -> None:
        is_v3 = self.version.currentText() == "v3"
        self._set_form_field_visible(self.community, not is_v3)
        for field in (
            self.username,
            self.auth_protocol,
            self.auth_key,
            self.privacy_protocol,
            self.privacy_key,
        ):
            self._set_form_field_visible(field, is_v3)

    def get_config(self) -> dict[str, object]:
        return {
            "targets": expand_targets(self.targets.toPlainText()),
            "version": self.version.currentText(),
            "community": self.community.text().strip(),
            "username": self.username.text().strip(),
            "auth_key": self.auth_key.text(),
            "privacy_key": self.privacy_key.text(),
            "auth_protocol": self.auth_protocol.currentText(),
            "privacy_protocol": self.privacy_protocol.currentText(),
            "timeout": float(self.timeout.text().strip() or "1.5"),
        }


def expand_targets(text: str) -> list[str]:
    targets: list[str] = []
    for raw in text.replace(",", "\n").splitlines():
        item = raw.strip()
        if not item:
            continue
        if "/" in item:
            network = ip_network(item, strict=False)
            targets.extend(str(ip) for ip in network.hosts())
        elif "-" in item:
            start_raw, end_raw = item.split("-", 1)
            start = ip_address(start_raw.strip())
            end = ip_address(end_raw.strip())
            targets.extend(str(ip_address(value)) for value in range(int(start), int(end) + 1))
        else:
            targets.append(str(ip_address(item)))
    return list(dict.fromkeys(targets))


class NodeDetailsDialog(QDialog):
    def __init__(self, node: Node, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"Details - {node.name}")
        self.resize(900, 620)

        tabs = QTabWidget()
        tabs.addTab(self._info_tab(node), "Infos")
        if str(node.metadata.get("device_class", "")).lower() != "terminal":
            tabs.addTab(self._neighbors_tab(node), "Voisins")
            tabs.addTab(self._mac_table_tab(node), "Table MAC")

        buttons = QDialogButtonBox(QDialogButtonBox.Close)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addWidget(tabs)
        layout.addWidget(buttons)

    def _info_tab(self, node: Node) -> QWidget:
        widget = QWidget()
        form = QFormLayout(widget)
        form.addRow("Nom", _copyable_text(node.name))
        form.addRow("IP", _copyable_text(node.ip or "-"))
        form.addRow("Role", _copyable_text(node.role or "-"))
        form.addRow("Modele", _copyable_text(node.model or "-"))
        form.addRow("Emplacement", _copyable_text(node.location or "-"))
        form.addRow("Classe", _copyable_text(str(node.metadata.get("device_class", "-"))))
        mac = _node_mac_address(node) or "-"
        oui = str(node.metadata.get("oui_vendor", "")) or (vendor_for_mac(mac) if mac != "-" else "-")
        if oui == "OUI inconnu":
            oui = "-"
        form.addRow("MAC", _copyable_text(mac))
        form.addRow("OUI", _copyable_text(oui))
        return widget

    def _neighbors_tab(self, node: Node) -> QWidget:
        rows = []
        for key in ("lldp_neighbors", "cdp_neighbors"):
            value = node.metadata.get(key, [])
            if isinstance(value, list):
                rows.extend(item for item in value if isinstance(item, dict))
        table = QTableWidget(len(rows), 8)
        table.setHorizontalHeaderLabels([
            "Protocole",
            "Nom",
            "IP",
            "MAC chassis",
            "OUI",
            "Port local",
            "Port distant",
            "Classe",
        ])
        for row, item in enumerate(rows):
            values = [
                item.get("protocol", ""),
                item.get("remote_name", ""),
                item.get("remote_ip", ""),
                item.get("remote_chassis_id", ""),
                item.get("remote_vendor", ""),
                item.get("local_port", ""),
                item.get("remote_port", ""),
                item.get("device_class", ""),
            ]
            for column, value in enumerate(values):
                table.setItem(row, column, QTableWidgetItem(str(value)))
        table.resizeColumnsToContents()
        return _table_tab(table)

    def _mac_table_tab(self, node: Node) -> QWidget:
        mac_table = node.metadata.get("mac_table", [])
        rows = mac_table if isinstance(mac_table, list) else []
        table = QTableWidget(len(rows), 6)
        table.setHorizontalHeaderLabels(["MAC", "IP", "OUI", "Port", "VLAN", "Statut"])
        for row, item in enumerate(rows):
            if not isinstance(item, dict):
                continue
            values = [
                item.get("mac", ""),
                item.get("ip", ""),
                item.get("vendor", ""),
                item.get("port", ""),
                item.get("vlan", ""),
                item.get("status", ""),
            ]
            for column, value in enumerate(values):
                table.setItem(row, column, QTableWidgetItem(str(value)))
        table.resizeColumnsToContents()
        return _table_tab(table)


def _table_tab(table: QTableWidget) -> QWidget:
    widget = QWidget()
    layout = QVBoxLayout(widget)
    layout.addWidget(table)
    return widget


def _copyable_text(value: str) -> QLineEdit:
    field = QLineEdit(value)
    field.setReadOnly(True)
    return field


def _node_mac_address(node: Node) -> str:
    candidates = [
        str(node.metadata.get("mac_address", "")),
        str(node.metadata.get("lldp_placeholder_key", "")),
        node.name,
    ]
    for candidate in candidates:
        normalized = normalize_mac(candidate)
        if normalized and len(normalized) == 17:
            return normalized
    return ""


class UnknownClassificationDialog(QDialog):
    def __init__(self, topology: Topology, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Classer les noeuds non classes")
        self.resize(720, 560)
        self.topology = topology
        self.list_widget = QListWidget()
        self.list_widget.setSelectionMode(QListWidget.MultiSelection)
        self.category = QComboBox()
        self.category.addItems(["network", "terminal", "unknown"])
        self.apply_button = QPushButton("Appliquer")
        self.apply_button.clicked.connect(self.apply_category)

        for node in topology.nodes:
            current_class = str(node.metadata.get("device_class", "")).lower()
            if current_class not in {"", "unknown"} or node.role not in {"other", "", "access"}:
                continue
            label = f"{node.name}  {node.ip}".strip()
            item = QListWidgetItem(label)
            item.setData(Qt.UserRole, node.id)
            self.list_widget.addItem(item)

        row = QHBoxLayout()
        row.addWidget(self.category, 1)
        row.addWidget(self.apply_button)

        buttons = QDialogButtonBox(QDialogButtonBox.Close)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Selectionne un ou plusieurs noeuds, puis attribue une categorie."))
        layout.addWidget(self.list_widget, 1)
        layout.addLayout(row)
        layout.addWidget(buttons)

    def apply_category(self) -> None:
        category = self.category.currentText()
        for item in self.list_widget.selectedItems():
            node = self.topology.node_by_id(item.data(Qt.UserRole))
            if not node:
                continue
            node.metadata["device_class"] = category
            node.metadata["classification_manual"] = True
            if category == "network":
                node.role = "access"
            elif category == "terminal":
                node.role = "endpoint"
            else:
                node.role = "other"
            self.list_widget.takeItem(self.list_widget.row(item))


class SettingsDialog(QDialog):
    def __init__(self, settings: dict[str, object], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Parametres")
        self.settings = settings

        self.version = QComboBox()
        self.version.addItems(["v2c", "v3"])
        self.version.setCurrentText(str(settings.get("version", "v2c")))
        self.community = QLineEdit(str(settings.get("community", "public")))
        self.username = QLineEdit(str(settings.get("username", "")))
        self.auth_key = QLineEdit(str(settings.get("auth_key", "")))
        self.auth_key.setEchoMode(QLineEdit.Password)
        self.privacy_key = QLineEdit(str(settings.get("privacy_key", "")))
        self.privacy_key.setEchoMode(QLineEdit.Password)
        self.auth_protocol = QComboBox()
        self.auth_protocol.addItems(["SHA", "SHA256", "SHA384", "SHA512", "SHA224", "MD5", "None"])
        self.auth_protocol.setCurrentText(str(settings.get("auth_protocol", "SHA")))
        self.privacy_protocol = QComboBox()
        self.privacy_protocol.addItems(["AES128", "AES192", "AES256", "DES", "3DES", "None"])
        self.privacy_protocol.setCurrentText(str(settings.get("privacy_protocol", "AES128")))
        self.timeout = QDoubleSpinBox()
        self.timeout.setRange(0.2, 30.0)
        self.timeout.setSingleStep(0.5)
        self.timeout.setValue(float(settings.get("timeout", 1.5)))
        self.threads = QSpinBox()
        self.threads.setRange(1, 128)
        self.threads.setValue(int(settings.get("max_concurrency", 16)))
        self.monitor_interval = QSpinBox()
        self.monitor_interval.setRange(2, 300)
        self.monitor_interval.setValue(int(settings.get("monitor_interval", 5)))

        self.form = QFormLayout()
        self.form.addRow("Version SNMP", self.version)
        self.form.addRow("Community v2c", self.community)
        self.form.addRow("Utilisateur v3", self.username)
        self.form.addRow("Auth protocole v3", self.auth_protocol)
        self.form.addRow("Auth key v3", self.auth_key)
        self.form.addRow("Privacy protocole v3", self.privacy_protocol)
        self.form.addRow("Privacy key v3", self.privacy_key)
        self.form.addRow("Timeout SNMP", self.timeout)
        self.form.addRow("Threads max", self.threads)
        self.form.addRow("Monitoring intervalle (s)", self.monitor_interval)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addLayout(self.form)
        layout.addWidget(buttons)

        self.version.currentTextChanged.connect(self._update_version_fields)
        self._update_version_fields()

    def _set_form_field_visible(self, field: QWidget, visible: bool) -> None:
        field.setVisible(visible)
        label = self.form.labelForField(field)
        if label is not None:
            label.setVisible(visible)

    def _update_version_fields(self) -> None:
        is_v3 = self.version.currentText() == "v3"
        self._set_form_field_visible(self.community, not is_v3)
        for field in (
            self.username,
            self.auth_protocol,
            self.auth_key,
            self.privacy_protocol,
            self.privacy_key,
        ):
            self._set_form_field_visible(field, is_v3)

    def get_settings(self) -> dict[str, object]:
        return {
            "version": self.version.currentText(),
            "community": self.community.text().strip(),
            "username": self.username.text().strip(),
            "auth_key": self.auth_key.text(),
            "privacy_key": self.privacy_key.text(),
            "auth_protocol": self.auth_protocol.currentText(),
            "privacy_protocol": self.privacy_protocol.currentText(),
            "timeout": self.timeout.value(),
            "max_concurrency": self.threads.value(),
            "monitor_interval": self.monitor_interval.value(),
        }


class ChangeReportDialog(QDialog):
    HEADERS = [
        ("type", "Type"),
        ("source_name", "Source"),
        ("source_ip", "IP source"),
        ("source_mac", "MAC source"),
        ("source_oui", "OUI source"),
        ("source_port", "Port source"),
        ("old_port", "Ancien port"),
        ("new_port", "Nouveau port"),
        ("target_name", "Cible"),
        ("target_ip", "IP cible"),
        ("target_mac", "MAC cible"),
        ("target_oui", "OUI cible"),
        ("target_port", "Port distant"),
        ("protocol", "Protocole"),
        ("speed", "Capacite"),
        ("reason", "Raison"),
    ]

    def __init__(self, title: str, rows: list[dict[str, str]], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(1500, 680)
        self.rows = rows
        self.report = self.rows_to_text(rows)

        summary = QLabel(f"{len(rows)} changement(s) detecte(s)")
        self.table = QTableWidget(len(rows), len(self.HEADERS))
        self.table.setHorizontalHeaderLabels([label for _key, label in self.HEADERS])
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setSelectionMode(QTableWidget.ExtendedSelection)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setStretchLastSection(True)

        for row_index, row_data in enumerate(rows):
            for column, (key, _label) in enumerate(self.HEADERS):
                item = QTableWidgetItem(str(row_data.get(key, "")))
                item.setFlags(item.flags() & ~Qt.ItemIsEditable)
                self.table.setItem(row_index, column, item)
        self.table.resizeColumnsToContents()
        self.table.horizontalHeader().setSectionResizeMode(len(self.HEADERS) - 1, QHeaderView.Stretch)
        self.table.setSortingEnabled(True)

        save_button = QPushButton("Enregistrer en TXT")
        close_button = QPushButton("Fermer")
        save_button.clicked.connect(self.save_report)
        close_button.clicked.connect(self.accept)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        buttons.addWidget(save_button)
        buttons.addWidget(close_button)

        layout = QVBoxLayout(self)
        layout.addWidget(summary)
        layout.addWidget(self.table, 1)
        layout.addLayout(buttons)

    def rows_to_text(self, rows: list[dict[str, str]]) -> str:
        labels = [label for _key, label in self.HEADERS]
        lines = ["\t".join(labels)]
        for row in rows:
            values = [str(row.get(key, "")).replace("\t", " ") for key, _label in self.HEADERS]
            lines.append("\t".join(values))
        return "\n".join(lines)

    def save_report(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Enregistrer le rapport", "", "Texte (*.txt)")
        if not path:
            return
        target = path if path.lower().endswith(".txt") else f"{path}.txt"
        with open(target, "w", encoding="utf-8") as handle:
            handle.write(self.report)

from __future__ import annotations

from ipaddress import ip_address, ip_network
from urllib.parse import urlparse

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QCheckBox,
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
from lantopo.i18n import DEVICE_CLASS_LABELS, ROLE_LABELS, device_class_label, role_label, tr
from lantopo.models import Link, Node, Topology, class_for_role, node_ip_text
from lantopo.oui import normalize_mac, vendor_for_mac


def _localize_dialog_buttons(buttons: QDialogButtonBox) -> None:
    labels = {
        QDialogButtonBox.Ok: "Valider",
        QDialogButtonBox.Cancel: "Annuler",
        QDialogButtonBox.Close: "Fermer",
    }
    for standard_button, label in labels.items():
        button = buttons.button(standard_button)
        if button is not None:
            button.setText(tr(label))


def _snmp_security_validation_error(
    version: str,
    community: str,
    username: str,
    auth_protocol: str,
    auth_key: str,
    privacy_protocol: str,
    privacy_key: str,
) -> str:
    if version != "v3":
        return "" if community else tr("La communauté SNMPv2c est obligatoire.")
    if not username:
        return tr("Le nom d'utilisateur SNMPv3 est obligatoire.")
    auth_enabled = auth_protocol.upper() != "NONE"
    privacy_enabled = privacy_protocol.upper() != "NONE"
    if auth_enabled and len(auth_key) < 8:
        return tr(
            "Le mot de passe d'authentification SNMPv3 doit contenir au moins 8 caractères."
        )
    if privacy_enabled and not auth_enabled:
        return tr("La confidentialité SNMPv3 nécessite un protocole d'authentification.")
    if privacy_enabled and len(privacy_key) < 8:
        return tr(
            "Le mot de passe de confidentialité SNMPv3 doit contenir au moins 8 caractères."
        )
    return ""


class NodeDialog(QDialog):
    def __init__(self, node: Node | None = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("Équipement"))
        self.node = node or Node()

        self.name = QLineEdit(self.node.name)
        self.ip = QLineEdit(self.node.ip)
        self.model = QLineEdit(self.node.model)
        self.serial = QLineEdit(self.node.serial)
        self.location = QLineEdit(self.node.location)
        self.role = QComboBox()
        for value in ROLE_LABELS:
            self.role.addItem(role_label(value), value)
        role_index = self.role.findData(self.node.role)
        self.role.setCurrentIndex(max(0, role_index))
        self.device_class = QComboBox()
        for value in DEVICE_CLASS_LABELS:
            self.device_class.addItem(device_class_label(value), value)
        current_class = str(self.node.metadata.get("device_class", "")).lower()
        if current_class not in {"network", "terminal", "unknown"}:
            current_class = class_for_role(self.node.role)
        self.device_class.setCurrentIndex(self.device_class.findData(current_class))
        self.initial_classification = (self.role.currentData(), current_class) if node else None
        self.role.currentIndexChanged.connect(self.sync_class_to_role)
        self.device_class.currentIndexChanged.connect(self.sync_role_to_class)
        self.icon = QComboBox()
        self.icon.setEditable(True)
        self.icon.addItem(tr("Aucune"), "")
        for path in list_icons():
            self.icon.addItem(icon_label(path), str(path))
        if self.node.icon:
            index = self.icon.findData(self.node.icon)
            if index >= 0:
                self.icon.setCurrentIndex(index)
            else:
                self.icon.setCurrentText(self.node.icon)
        browse = QPushButton(tr("Parcourir..."))
        browse.clicked.connect(self.pick_icon)
        self.notes = QTextEdit(self.node.notes)

        icon_row = QHBoxLayout()
        icon_row.addWidget(self.icon, 1)
        icon_row.addWidget(browse)

        form = QFormLayout()
        form.addRow(tr("Nom"), self.name)
        form.addRow("IP", self.ip)
        form.addRow(tr("Modèle"), self.model)
        form.addRow(tr("Numéro de série"), self.serial)
        form.addRow(tr("Emplacement"), self.location)
        form.addRow(tr("Rôle"), self.role)
        form.addRow(tr("Catégorie"), self.device_class)
        form.addRow(tr("Icône"), icon_row)
        form.addRow(tr("Notes"), self.notes)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        _localize_dialog_buttons(buttons)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(buttons)

    def pick_icon(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            tr("Choisir une icône"),
            "",
            f"{tr('Images')} (*.png *.jpg *.jpeg *.webp *.svg)",
        )
        if path:
            self.icon.setCurrentText(path)

    def sync_class_to_role(self) -> None:
        category = class_for_role(self.role.currentData())
        self.device_class.setCurrentIndex(self.device_class.findData(category))

    def sync_role_to_class(self) -> None:
        category = self.device_class.currentData()
        if class_for_role(self.role.currentData()) != category:
            role = {"network": "access", "terminal": "endpoint", "unknown": "other"}[category]
            self.role.setCurrentIndex(self.role.findData(role))

    def get_node(self) -> Node:
        self.node.name = self.name.text().strip() or "Switch"
        self.node.ip = self.ip.text().strip()
        self.node.model = self.model.text().strip()
        self.node.serial = self.serial.text().strip()
        self.node.location = self.location.text().strip()
        self.node.role = str(self.role.currentData())
        if (self.node.role, self.device_class.currentData()) != self.initial_classification:
            self.node.metadata["device_class"] = str(self.device_class.currentData())
            self.node.metadata["classification_manual"] = True
        current_data = self.icon.currentData()
        current_text = self.icon.currentText().strip()
        if current_data:
            self.node.icon = str(current_data).strip()
        elif current_text and current_text != tr("Aucune"):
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
        self.setWindowTitle(tr("Liaison"))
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
        form.addRow(tr("Source"), self.source)
        form.addRow(tr("Port source"), self.source_port)
        form.addRow(tr("Destination"), self.target)
        form.addRow(tr("Port de destination"), self.target_port)
        form.addRow(tr("Vitesse"), self.speed)
        form.addRow(tr("Origine"), self.protocol)
        form.addRow(tr("Notes"), self.notes)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        _localize_dialog_buttons(buttons)
        buttons.accepted.connect(self.validate)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(buttons)

    def validate(self) -> None:
        if self.source.currentData() == self.target.currentData():
            QMessageBox.warning(
                self,
                tr("Liaison invalide"),
                tr("La source et la destination doivent être différentes."),
            )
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
        self.setWindowTitle(tr("Découverte SNMP"))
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
        self.show_passwords = QCheckBox(tr("Afficher les mots de passe"))
        self.show_passwords.toggled.connect(self._update_password_visibility)
        self.auth_protocol = QComboBox()
        self.auth_protocol.addItems(["SHA", "SHA256", "SHA384", "SHA512", "SHA224", "MD5", "None"])
        self.auth_protocol.setCurrentText(str(settings.get("auth_protocol", "SHA")))
        self.privacy_protocol = QComboBox()
        self.privacy_protocol.addItems(["AES128", "AES192", "AES256", "DES", "3DES", "None"])
        self.privacy_protocol.setCurrentText(str(settings.get("privacy_protocol", "AES128")))
        self.timeout = QLineEdit(str(settings.get("timeout", 1.5)))
        self.target_timeout = QSpinBox()
        self.target_timeout.setRange(1, 120)
        target_timeout_minutes = round(float(settings.get("target_timeout", 900.0)) / 60.0)
        self.target_timeout.setValue(max(1, target_timeout_minutes))
        self.target_timeout.setToolTip(
            tr("Durée maximale accordée à la collecte complète d'un switch lent.")
        )

        self.form = QFormLayout()
        self.form.addRow(QLabel(tr("Cibles")), self.targets)
        self.form.addRow("Version", self.version)
        self.form.addRow(tr("Communauté v2c"), self.community)
        self.form.addRow(tr("Utilisateur v3"), self.username)
        self.form.addRow(tr("Protocole d'authentification v3"), self.auth_protocol)
        self.form.addRow(tr("Mot de passe d'authentification v3"), self.auth_key)
        self.form.addRow(tr("Protocole de confidentialité v3"), self.privacy_protocol)
        self.form.addRow(tr("Mot de passe de confidentialité v3"), self.privacy_key)
        self.form.addRow("", self.show_passwords)
        self.form.addRow(tr("Délai d'attente (s)"), self.timeout)
        self.form.addRow(tr("Durée maximale par switch (min)"), self.target_timeout)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        _localize_dialog_buttons(buttons)
        buttons.accepted.connect(self.validate)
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
            self.show_passwords,
        ):
            self._set_form_field_visible(field, is_v3)

    def _update_password_visibility(self, visible: bool) -> None:
        mode = QLineEdit.Normal if visible else QLineEdit.Password
        self.auth_key.setEchoMode(mode)
        self.privacy_key.setEchoMode(mode)

    def validate(self) -> None:
        try:
            targets = expand_targets(self.targets.toPlainText())
        except ValueError as error:
            QMessageBox.warning(
                self,
                tr("Configuration SNMP invalide"),
                tr("Cible SNMP invalide : {error}", error=error),
            )
            return
        if not targets:
            QMessageBox.warning(
                self,
                tr("Configuration SNMP invalide"),
                tr("Ajoutez au moins une cible SNMP valide."),
            )
            return
        error = _snmp_security_validation_error(
            self.version.currentText(),
            self.community.text().strip(),
            self.username.text().strip(),
            self.auth_protocol.currentText(),
            self.auth_key.text(),
            self.privacy_protocol.currentText(),
            self.privacy_key.text(),
        )
        if error:
            QMessageBox.warning(self, tr("Configuration SNMP invalide"), error)
            return
        self.accept()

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
            "target_timeout": float(self.target_timeout.value() * 60),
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
        self.setWindowTitle(tr("Détails - {name}", name=node.name))
        self.resize(900, 620)

        tabs = QTabWidget()
        tabs.addTab(self._info_tab(node), tr("Informations"))
        if str(node.metadata.get("device_class", "")).lower() != "terminal":
            tabs.addTab(self._neighbors_tab(node), tr("Voisins"))
            tabs.addTab(self._mac_table_tab(node), tr("Table MAC"))

        buttons = QDialogButtonBox(QDialogButtonBox.Close)
        _localize_dialog_buttons(buttons)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addWidget(tabs)
        layout.addWidget(buttons)

    def _info_tab(self, node: Node) -> QWidget:
        widget = QWidget()
        form = QFormLayout(widget)
        form.addRow(tr("Nom"), _copyable_text(node.name))
        form.addRow("IP", _copyable_text(node_ip_text(node) or "-"))
        form.addRow(tr("Rôle"), _copyable_text(role_label(node.role) if node.role else "-"))
        form.addRow(tr("Modèle"), _copyable_text(node.model or "-"))
        form.addRow(tr("Emplacement"), _copyable_text(node.location or "-"))
        node_class = str(node.metadata.get("device_class", "unknown"))
        form.addRow(tr("Catégorie"), _copyable_text(device_class_label(node_class)))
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
            tr("Protocole"),
            tr("Nom"),
            "IP",
            tr("MAC du châssis"),
            "OUI",
            tr("Port local"),
            tr("Port distant"),
            tr("Catégorie"),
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
        table.setHorizontalHeaderLabels(["MAC", "IP", "OUI", "Port", "VLAN", tr("Statut")])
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
        tab = _table_tab(table)
        if node.metadata.get("mac_table_complete") is False:
            tab.layout().insertWidget(0, QLabel(tr("Lecture MAC incomplète ou vide : ces données ne confirment pas une absence.")))
        return tab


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
        self.setWindowTitle(tr("Classer les équipements non classés"))
        self.resize(720, 560)
        self.topology = topology
        self.list_widget = QListWidget()
        self.list_widget.setSelectionMode(QListWidget.MultiSelection)
        self.category = QComboBox()
        for value in DEVICE_CLASS_LABELS:
            self.category.addItem(device_class_label(value), value)
        self.apply_button = QPushButton(tr("Appliquer"))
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
        _localize_dialog_buttons(buttons)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(tr("Sélectionnez un ou plusieurs équipements, puis attribuez une catégorie.")))
        layout.addWidget(self.list_widget, 1)
        layout.addLayout(row)
        layout.addWidget(buttons)

    def apply_category(self) -> None:
        category = str(self.category.currentData())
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
        self.setWindowTitle(tr("Réglages SNMP"))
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
        self.show_passwords = QCheckBox(tr("Afficher les mots de passe"))
        self.show_passwords.toggled.connect(self._update_password_visibility)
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
        self.form.addRow("SNMP", self.version)
        self.form.addRow(tr("Communauté v2c"), self.community)
        self.form.addRow(tr("Utilisateur v3"), self.username)
        self.form.addRow(tr("Protocole d'authentification v3"), self.auth_protocol)
        self.form.addRow(tr("Mot de passe d'authentification v3"), self.auth_key)
        self.form.addRow(tr("Protocole de confidentialité v3"), self.privacy_protocol)
        self.form.addRow(tr("Mot de passe de confidentialité v3"), self.privacy_key)
        self.form.addRow("", self.show_passwords)
        self.form.addRow(tr("Délai d'attente (s)"), self.timeout)
        self.form.addRow(tr("Nombre maximal de tâches simultanées"), self.threads)
        self.form.addRow(tr("Intervalle de surveillance (s)"), self.monitor_interval)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        _localize_dialog_buttons(buttons)
        buttons.accepted.connect(self.validate)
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
            self.show_passwords,
        ):
            self._set_form_field_visible(field, is_v3)

    def _update_password_visibility(self, visible: bool) -> None:
        mode = QLineEdit.Normal if visible else QLineEdit.Password
        self.auth_key.setEchoMode(mode)
        self.privacy_key.setEchoMode(mode)

    def validate(self) -> None:
        error = _snmp_security_validation_error(
            self.version.currentText(),
            self.community.text().strip(),
            self.username.text().strip(),
            self.auth_protocol.currentText(),
            self.auth_key.text(),
            self.privacy_protocol.currentText(),
            self.privacy_key.text(),
        )
        if error:
            QMessageBox.warning(self, tr("Configuration SNMP invalide"), error)
            return
        self.accept()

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
    absences_ignored = Signal(object)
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
        ("speed", "Capacité"),
        ("reason", "Raison"),
    ]

    def __init__(self, title: str, rows: list[dict[str, str]], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(1500, 680)
        self.rows = rows
        self.report = self.rows_to_text(rows)

        summary = QLabel(tr("{count} changement(s) détecté(s)", count=len(rows)))
        self.table = QTableWidget(len(rows), len(self.HEADERS))
        self.table.setHorizontalHeaderLabels([tr(label) for _key, label in self.HEADERS])
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setSelectionMode(QTableWidget.ExtendedSelection)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setStretchLastSection(True)

        for row_index, row_data in enumerate(rows):
            for column, (key, _label) in enumerate(self.HEADERS):
                item = QTableWidgetItem(str(row_data.get(key, "")))
                item.setFlags(item.flags() & ~Qt.ItemIsEditable)
                if key == "type" and row_data.get("missing_id"):
                    item.setData(Qt.UserRole, row_data["missing_id"])
                self.table.setItem(row_index, column, item)
        self.table.resizeColumnsToContents()
        self.table.horizontalHeader().setSectionResizeMode(len(self.HEADERS) - 1, QHeaderView.Stretch)
        self.table.setSortingEnabled(True)

        save_button = QPushButton(tr("Enregistrer en TXT..."))
        close_button = QPushButton(tr("Fermer"))
        save_button.clicked.connect(self.save_report)
        close_button.clicked.connect(self.accept)

        buttons = QHBoxLayout()
        if any(row.get("missing_id") for row in rows):
            self.ignore_button = QPushButton(tr("Ignorer la sélection"))
            self.ignore_button.setToolTip(tr("Ne plus signaler ces absences jusqu'au retour des équipements."))
            self.ignore_button.setAutoDefault(False)
            self.ignore_button.setEnabled(False)
            self.ignore_button.clicked.connect(self.ignore_absences)
            buttons.addWidget(self.ignore_button)
            self.table.itemSelectionChanged.connect(self.update_ignore_button)
        buttons.addStretch(1)
        buttons.addWidget(save_button)
        buttons.addWidget(close_button)
        close_button.setDefault(True)

        layout = QVBoxLayout(self)
        layout.addWidget(summary)
        layout.addWidget(self.table, 1)
        layout.addLayout(buttons)

    def selected_absences(self) -> list[QTableWidgetItem]:
        # IDs stay attached to their items when users sort the report.
        return [self.table.item(index.row(), 0) for index in self.table.selectionModel().selectedRows()
                if index.data(Qt.UserRole)]

    def update_ignore_button(self) -> None:
        self.ignore_button.setEnabled(bool(self.selected_absences()))

    def ignore_absences(self) -> None:
        items = self.selected_absences()
        if not items:
            return
        self.absences_ignored.emit({item.data(Qt.UserRole) for item in items})
        self.table.clearSelection()
        for item in items:
            item.setData(Qt.UserRole, None)
            item.setText(tr("IGNORÉ"))
        self.table.resizeColumnToContents(0)

    def rows_to_text(self, rows: list[dict[str, str]]) -> str:
        labels = [tr(label) for _key, label in self.HEADERS]
        lines = ["\t".join(labels)]
        for row in rows:
            values = [str(row.get(key, "")).replace("\t", " ") for key, _label in self.HEADERS]
            lines.append("\t".join(values))
        return "\n".join(lines)

    def save_report(self) -> None:
        path, _ = QFileDialog.getSaveFileName(
            self,
            tr("Enregistrer le rapport"),
            "",
            f"{tr('Texte')} (*.txt)",
        )
        if not path:
            return
        target = path if path.lower().endswith(".txt") else f"{path}.txt"
        with open(target, "w", encoding="utf-8") as handle:
            handle.write(self.report)

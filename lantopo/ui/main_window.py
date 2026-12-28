from __future__ import annotations

from pathlib import Path
from dataclasses import replace
from time import monotonic

from PySide6.QtCore import QRectF, QSignalBlocker, QSize, QThread, QTimer, Qt
from PySide6.QtGui import QAction, QActionGroup, QColor, QIcon, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QColorDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QMainWindow,
    QMenu,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QInputDialog,
    QToolBar,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from lantopo.arp_discovery import (
    IpAddressTable,
    IpMacDiscoveryStats,
    apply_ip_mac_changes,
    infer_default_networks,
    topology_macs_requiring_ip,
)
from lantopo.assets import ensure_asset_dirs
from lantopo.branding import APP_NAME, app_logo_path
from lantopo.credentials import CredentialLoadReport, CredentialProtectionError
from lantopo.diagnostics import log_exception
from lantopo.exporters import export_scene_png, export_scene_svg, export_topology_xlsx
from lantopo.i18n import ROLE_LABELS, current_language, role_label, set_language, tr
from lantopo.layout import auto_layout
from lantopo.link_style import SPEED_STYLES
from lantopo.monitoring import CounterSample
from lantopo.models import Link, Node, Topology, class_for_role, node_ip_addresses, node_ip_text
from lantopo.oui import normalize_mac, vendor_for_mac
from lantopo.ports import port_key
from lantopo.project_io import load_project, save_project, save_project_unencrypted
from lantopo.snmp_discovery import (
    SnmpConfig,
    build_lldp_links,
    build_mac_endpoint_nodes,
    build_mac_network_links,
    clear_missing_link,
    normalize_topology_snmp_text,
    prune_conflicting_discovery_links,
    prune_mac_table_links,
    prune_stale_discovery_links,
    reconcile_discovery_nodes,
    replace_node_snmp_profile,
    usable_mac_snapshot,
    link_observed_mac,
)
from lantopo.ui.canvas import NodeItem, TopologyScene, TopologyView, node_device_class
from lantopo.ui.canvas import node_mac_address
from lantopo.ui.dialogs import (
    DiscoveryDialog,
    ChangeReportDialog,
    LinkDialog,
    NodeDetailsDialog,
    NodeDialog,
    SettingsDialog,
    UnknownClassificationDialog,
)
from lantopo.ui.terminal_view import TerminalCanvasDialog
from lantopo.ui.theme import APP_STYLESHEET
from lantopo.ui.workers import ArpScanWorker, DiscoveryWorker, MonitoringWorker, OuiUpdateWorker


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        ensure_asset_dirs()
        self.setWindowTitle(APP_NAME)
        logo_path = app_logo_path()
        if logo_path.exists():
            self.setWindowIcon(QIcon(str(logo_path)))
        self.setStyleSheet(APP_STYLESHEET)
        self.project_path: Path | None = None
        self.snmp_settings: dict[str, object] = self.default_snmp_settings()
        self.last_snmp_config: SnmpConfig | None = None
        self.monitor_samples: dict[str, CounterSample] = {}
        self.monitor_timer = QTimer(self)
        self.monitor_timer.setInterval(int(self.snmp_settings["monitor_interval"]) * 1000)
        self.monitor_timer.timeout.connect(self.poll_monitoring)
        self.discovery_thread: QThread | None = None
        self.monitor_thread: QThread | None = None
        self.oui_thread: QThread | None = None
        self.arp_thread: QThread | None = None
        self.discovery_do_layout = True
        self._shutdown_started = False
        self.topology = Topology()
        self.scene = TopologyScene()
        self.scene.set_topology(self.topology)
        self.view = TopologyView(self.scene)
        self.view.on_node_double_clicked = self.show_node_details
        self.view.on_node_raw_details = self.show_raw_node_details
        self.view.on_node_terminals = self.show_terminal_canvas
        self.view.on_node_refresh = self.refresh_node_snmp
        self.view.on_node_snmp_profile = self.edit_node_snmp_profile
        self.view.on_node_edit = self.edit_node
        self.view.on_group_edit = self.edit_group_type
        self.view.on_node_delete = self.delete_node

        self.node_list = QListWidget()
        self.node_list.setSelectionMode(QListWidget.ExtendedSelection)
        self._node_rows = {}
        self.link_list = QListWidget()
        self.search = QLineEdit()
        self.search.setClearButtonEnabled(True)
        QShortcut(QKeySequence.Find, self, activated=self.focus_search)
        self.show_network = QCheckBox()
        self.show_terminals = QCheckBox()
        self.show_unknown = QCheckBox()
        self.status = QLabel()
        self.progress = QProgressBar()
        self.progress.setVisible(False)
        self.progress.setMaximumWidth(220)
        self.progress.setStyleSheet("""
            QProgressBar {
                border: 1px solid #33414f;
                border-radius: 6px;
                background: #0d1116;
                color: #edf4fa;
                text-align: center;
            }
            QProgressBar::chunk {
                border-radius: 5px;
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #7c3aed, stop:1 #276ef1);
            }
        """)

        self.setCentralWidget(self.view)
        self._build_actions()
        self._build_sidebar()
        self.retranslate_ui()
        self.status.setText(tr("Prêt"))
        self.statusBar().addWidget(self.status, 1)
        self.statusBar().addPermanentWidget(self.progress)
        self.apply_filters()
        self.refresh_lists()

    def _build_actions(self) -> None:
        self.toolbar = QToolBar(self)
        self.toolbar.setMovable(False)
        self.toolbar.setIconSize(QSize(22, 22))
        self.addToolBar(self.toolbar)

        handlers = {
            "new": self.new_project,
            "open": self.open_project,
            "save": self.save_project,
            "save_as": self.save_project_as,
            "export_plain_json": self.export_unencrypted_project,
            "add_node": self.add_node,
            "edit_selection": self.edit_selected_node,
            "add_link": self.add_link,
            "discover": self.run_discovery,
            "refresh": self.refresh_snmp,
            "monitor": self.toggle_monitoring,
            "optimize": self.optimize_layout,
            "cleanup": self.cleanup_mac_links,
            "arp": self.scan_arp_ips,
            "classify": self.classify_unknown_nodes,
            "settings": self.open_settings,
            "update_oui": self.update_oui_database,
            "export_png": self.export_png,
            "export_svg": self.export_svg,
            "export_xlsx": self.export_xlsx,
        }
        self.actions: dict[str, QAction] = {}
        for name, handler in handlers.items():
            action = QAction(self)
            action.triggered.connect(lambda checked=False, callback=handler: callback())
            self.actions[name] = action
        self.actions["monitor"].setCheckable(True)
        for name, shortcut in (("open", QKeySequence.Open), ("save", QKeySequence.Save),
                               ("save_as", QKeySequence.SaveAs)):
            self.actions[name].setShortcut(shortcut)
            self.addAction(self.actions[name])

        title = QLabel(APP_NAME)
        title.setObjectName("appTitle")
        logo_path = app_logo_path()
        if logo_path.exists():
            logo = QLabel()
            logo.setPixmap(QIcon(str(logo_path)).pixmap(28, 28))
            self.toolbar.addWidget(logo)
        self.toolbar.addWidget(title)
        self.toolbar.addSeparator()

        groups = {
            "project": ["new", "open", "save", "save_as", "export_plain_json"],
            "topology": ["add_node", "add_link", "edit_selection", "optimize", "cleanup", "classify"],
            "discovery": ["discover", "refresh", "monitor", "arp"],
            "export": ["export_png", "export_svg", "export_xlsx"],
            "preferences": ["settings", "update_oui"],
        }
        self.toolbar_buttons: dict[str, QToolButton] = {}
        for group_name, action_names in groups.items():
            button = self.build_toolbar_menu_button(
                "",
                [self.actions[name] for name in action_names],
                "",
            )
            self.toolbar_buttons[group_name] = button
            self.toolbar.addWidget(button)

        self.layers_button = self.build_toolbar_menu_button("", [], "")
        self.toolbar.addWidget(self.layers_button)
        menu = self.layers_button.menu()
        self.mode_group = QActionGroup(menu)
        self.layer_actions = {}
        for key, label in (("speed", "Couleur : vitesse"), ("vlan", "Couleur : VLAN"),
                           ("neutral", "Couleur : neutre"), ("ports", "Noms des ports"),
                           ("traffic", "Débits mesurés"), ("trunks", "Indiquer les trunks")):
            if key == "ports":
                menu.addSeparator()
            action = menu.addAction(label)
            self.layer_actions[key] = (action, label)
            action.setCheckable(True)
            if key in {"speed", "vlan", "neutral"}:
                self.mode_group.addAction(action)
                action.setChecked(key == "speed")
                action.triggered.connect(lambda _, k=key: self.update_layers(mode=k))
            else:
                action.setChecked(getattr(self.scene.layers, key))
                action.triggered.connect(lambda enabled, k=key: self.update_layers(**{k: enabled}))
        menu.addSeparator()
        self.accent_action = menu.addAction("")
        self.accent_action.triggered.connect(self.choose_vlan_color)

        self.language_group = QActionGroup(self)
        self.language_group.setExclusive(True)
        self.language_actions = {
            "fr": QAction("Français", self),
            "en": QAction("English", self),
        }
        self.language_menu = QMenu(self)
        for language, action in self.language_actions.items():
            action.setCheckable(True)
            self.language_group.addAction(action)
            self.language_menu.addAction(action)
            action.triggered.connect(
                lambda checked=False, code=language: self.change_language(code) if checked else None
            )
        preferences_menu = self.toolbar_buttons["preferences"].menu()
        if preferences_menu is not None:
            preferences_menu.addSeparator()
            preferences_menu.addMenu(self.language_menu)
        self.menuBar().setVisible(False)

    def retranslate_ui(self) -> None:
        action_texts = {
            "new": "Nouveau projet",
            "open": "Ouvrir un projet...",
            "save": "Enregistrer",
            "save_as": "Enregistrer sous...",
            "export_plain_json": "Exporter un JSON non chiffré...",
            "add_node": "Ajouter un équipement...",
            "edit_selection": "Modifier la sélection...",
            "add_link": "Ajouter une liaison...",
            "discover": "Découvrir via SNMP...",
            "refresh": "Actualiser les données SNMP",
            "monitor": "Arrêter la surveillance" if self.monitor_timer.isActive() else "Démarrer la surveillance",
            "optimize": "Réorganiser la vue",
            "cleanup": "Nettoyer les liaisons MAC",
            "arp": "Associer les IP (cache + ARP)...",
            "classify": "Classer les équipements...",
            "settings": "Réglages SNMP...",
            "update_oui": "Mettre à jour la base OUI",
            "export_png": "Exporter en PNG...",
            "export_svg": "Exporter en SVG...",
            "export_xlsx": "Exporter vers Excel...",
        }
        descriptions = {
            "new": "Créer une nouvelle topologie vide.",
            "open": "Ouvrir un projet de topologie JSON.",
            "save": "Enregistrer le projet courant.",
            "save_as": "Enregistrer une copie du projet courant.",
            "export_plain_json": "Exporter une copie portable contenant les identifiants SNMP en clair.",
            "add_node": "Ajouter manuellement un équipement réseau ou terminal.",
            "edit_selection": "Modifier un équipement ou le type du groupe sélectionné.",
            "add_link": "Ajouter manuellement une liaison entre deux équipements.",
            "discover": "Découvrir des équipements et leurs voisins par SNMP.",
            "refresh": "Actualiser les informations SNMP sans déplacer les nœuds.",
            "monitor": "Démarrer ou arrêter la surveillance des liaisons.",
            "optimize": "Réorganiser uniquement les nœuds actuellement visibles.",
            "cleanup": "Supprimer les liaisons erronées déduites des tables MAC.",
            "arp": "Lire les caches IP/MAC, puis analyser le réseau local uniquement si nécessaire.",
            "classify": "Attribuer une catégorie aux équipements non classés.",
            "settings": "Modifier les délais, la concurrence et les réglages SNMP par défaut.",
            "update_oui": "Télécharger la liste IEEE et actualiser la base OUI locale.",
            "export_png": "Exporter la topologie dans une image PNG.",
            "export_svg": "Exporter la topologie dans un fichier SVG.",
            "export_xlsx": "Exporter les équipements et terminaux dans un classeur Excel.",
        }
        for name, action in self.actions.items():
            action.setText(tr(action_texts[name]))
            description = tr(descriptions[name])
            action.setToolTip(description)
            action.setStatusTip(description)

        toolbar_specs = {
            "project": ("Projet", "Ouvrir les commandes du projet."),
            "topology": ("Topologie", "Ouvrir les outils d'édition de la topologie."),
            "discovery": ("Découverte", "Ouvrir les outils de découverte et de surveillance."),
            "export": ("Exporter", "Ouvrir les formats d'export disponibles."),
            "preferences": ("Préférences", "Ouvrir les réglages, la langue et les données locales."),
        }
        self.toolbar.setWindowTitle(tr("Outils"))
        for name, (label, tooltip) in toolbar_specs.items():
            self.toolbar_buttons[name].setText(tr(label))
            self.toolbar_buttons[name].setToolTip(tr(tooltip))
        self.language_menu.setTitle(tr("Langue"))
        self.language_actions[current_language()].setChecked(True)

        self.show_network.setText(tr("Équipements réseau"))
        self.show_terminals.setText(tr("Terminaux"))
        self.show_unknown.setText(tr("Non classés"))
        self.search.setPlaceholderText(tr("Rechercher par MAC, OUI, IP ou nom..."))
        self.search.setAccessibleName(tr("Rechercher par MAC, OUI, IP ou nom..."))
        self.node_list.setAccessibleName(tr("Équipements"))
        if hasattr(self, "sidebar_title"):
            self.sidebar_title.setText(tr("Topologie"))
            self.equipment_section_label.setText(tr("Équipements"))
            self.link_section_label.setText(tr("Liaisons"))
            self.layers_button.setText(tr("Calques"))
            self.layers_button.setAccessibleName(tr("Calques"))
            self.accent_action.setText(tr("Choisir la couleur VLAN…"))
            for action, label in self.layer_actions.values():
                action.setText(tr(label))
            for caption, label in self.speed_captions:
                caption.setText(tr(label))
            self.vlan_label.setText("VLAN")
        self.scene.refresh()
        self.refresh_lists()

    def change_language(self, language: str) -> None:
        if language == current_language():
            return
        set_language(language)
        self.retranslate_ui()
        message = "Interface passée en français." if language == "fr" else "Interface switched to English."
        self.set_status(tr(message))

    def build_toolbar_menu_button(self, label: str, actions: list[QAction], tooltip: str) -> QToolButton:
        button = QToolButton(self)
        button.setText(label)
        button.setToolTip(tooltip)
        button.setPopupMode(QToolButton.InstantPopup)
        menu = QMenu(self)
        menu.addActions(actions)
        button.setMenu(menu)
        return button

    def _build_sidebar(self) -> None:
        sidebar = QWidget()
        sidebar.setMaximumWidth(330)
        layout = QVBoxLayout(sidebar)
        self.sidebar_title = QLabel()
        self.sidebar_title.setStyleSheet("font-size: 18pt; font-weight: 700;")
        layout.addWidget(self.sidebar_title)
        self.search.returnPressed.connect(self.run_search)
        layout.addWidget(self.search)
        self.equipment_section_label = QLabel()
        layout.addWidget(self.equipment_section_label)
        self.show_network.setChecked(True)
        self.show_terminals.setChecked(False)
        self.show_unknown.setChecked(False)
        self.show_network.toggled.connect(self.apply_filters)
        self.show_terminals.toggled.connect(self.apply_filters)
        self.show_unknown.toggled.connect(self.apply_filters)
        layout.addWidget(self.show_network)
        layout.addWidget(self.show_terminals)
        layout.addWidget(self.show_unknown)
        self.vlan_label = QLabel("VLAN")
        self.vlan_filter = QComboBox()
        self.vlan_label.setBuddy(self.vlan_filter)
        self.vlan_filter.setAccessibleName("VLAN")
        layout.addWidget(self.vlan_label)
        layout.addWidget(self.vlan_filter)
        self.vlan_filter.currentIndexChanged.connect(self.change_vlan)
        layout.addWidget(self.node_list, 1)
        self.node_list.itemSelectionChanged.connect(self.sync_selection_from_list)
        self.scene.selectionChanged.connect(self.sync_selection_from_scene)
        self.node_list.itemActivated.connect(self.open_list_node)
        self.node_list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.node_list.customContextMenuRequested.connect(self.node_list_menu)
        self.link_section_label = QLabel()
        layout.addWidget(self.link_section_label)
        layout.addWidget(self.link_list, 1)
        self.link_list.itemActivated.connect(self.show_link_vlans)
        self.legend_section_label = QLabel()
        layout.addWidget(self.legend_section_label)
        self.speed_legends = []
        self.speed_captions = []
        for _key, label, color in SPEED_STYLES:
            legend = QWidget()
            row = QHBoxLayout(legend)
            row.setContentsMargins(0, 0, 0, 0)
            swatch = QFrame()
            swatch.setFixedSize(20, 3)
            swatch.setStyleSheet(f"background-color: {color};")
            row.addWidget(swatch)
            caption = QLabel(tr(label))
            self.speed_captions.append((caption, label))
            row.addWidget(caption, 1)
            layout.addWidget(legend)
            self.speed_legends.append(legend)

        wrapper = QWidget()
        wrapper_layout = QHBoxLayout(wrapper)
        wrapper_layout.setContentsMargins(0, 0, 0, 0)
        wrapper_layout.addWidget(sidebar)
        wrapper_layout.addWidget(self.view, 1)
        self.setCentralWidget(wrapper)

    def new_project(self) -> None:
        self.project_path = None
        self.snmp_settings = self.default_snmp_settings()
        self.monitor_timer.setInterval(int(self.snmp_settings["monitor_interval"]) * 1000)
        self.topology = Topology()
        self.store_topology_settings()
        self.scene.set_topology(self.topology)
        self.refresh_lists()
        self.set_status(tr("Nouvelle topologie"))

    def open_project(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, tr("Ouvrir un projet"), "", "NetTopo JSON (*.json)")
        if not path:
            return
        try:
            topology = load_project(path)
        except (OSError, ValueError) as error:
            QMessageBox.critical(self, tr("Ouverture impossible"), str(error))
            return
        self.project_path = Path(path)
        self.topology = topology
        self.scene.layers = replace(self.scene.layers, vlan="")
        reconcile_discovery_nodes(self.topology)
        self.load_topology_settings()
        self.last_snmp_config = self.config_from_topology()
        self.scene.set_topology(self.topology)
        self.refresh_lists()
        self.set_status(tr("Projet ouvert : {name}", name=self.project_path.name))
        report = getattr(self.topology, "_credential_load_report", CredentialLoadReport())
        if report.unavailable_fields:
            QMessageBox.warning(
                self,
                tr("Identifiants SNMP indisponibles"),
                tr(
                    "{count} identifiant(s) SNMP ne peuvent pas être déchiffrés avec ce compte Windows. "
                    "Saisissez-les à nouveau avant la prochaine découverte ou surveillance.",
                    count=report.unavailable_fields,
                ),
            )
        elif report.legacy_plaintext_fields:
            QMessageBox.information(
                self,
                tr("Protection des identifiants SNMP"),
                tr(
                    "Ce projet contient {count} identifiant(s) SNMP hérité(s) en clair. "
                    "Enregistrez le projet pour les protéger automatiquement.",
                    count=report.legacy_plaintext_fields,
                ),
            )

    def save_project(self) -> None:
        if self.project_path is None:
            self.save_project_as()
            return
        self.store_topology_settings()
        if not self._write_project(self.project_path):
            return
        self.set_status(tr("Projet enregistré : {name}", name=self.project_path.name))

    def save_project_as(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, tr("Enregistrer le projet sous"), "", "NetTopo JSON (*.json)")
        if not path:
            return
        project_path = Path(path)
        if project_path.suffix.lower() != ".json":
            project_path = project_path.with_suffix(".json")
        self.store_topology_settings()
        if not self._write_project(project_path):
            return
        self.project_path = project_path
        self.set_status(tr("Projet enregistré : {name}", name=self.project_path.name))

    def _write_project(self, path: Path) -> bool:
        try:
            save_project(path, self.topology)
        except (CredentialProtectionError, OSError, ValueError) as error:
            QMessageBox.critical(self, tr("Enregistrement impossible"), str(error))
            return False
        return True

    def export_unencrypted_project(self) -> None:
        answer = QMessageBox.warning(
            self,
            tr("Export JSON non chiffré"),
            tr(
                "Ce fichier contiendra les communautés et mots de passe SNMP en clair. "
                "Ne le publiez pas et transmettez-le uniquement par un canal sécurisé.\n\n"
                "Le destinataire devra l'ouvrir puis l'enregistrer avec NetTopo pour le rechiffrer."
            ),
            QMessageBox.Yes | QMessageBox.Cancel,
            QMessageBox.Cancel,
        )
        if answer != QMessageBox.Yes:
            return
        suggested = "NetTopo-non-chiffre.json"
        if self.project_path is not None:
            suggested = str(
                self.project_path.with_name(f"{self.project_path.stem}-non-chiffre.json")
            )
        path, _ = QFileDialog.getSaveFileName(
            self,
            tr("Exporter un projet non chiffré"),
            suggested,
            "NetTopo JSON (*.json)",
        )
        if not path:
            return
        target = Path(path)
        if target.suffix.lower() != ".json":
            target = target.with_suffix(".json")
        self.store_topology_settings()
        try:
            save_project_unencrypted(target, self.topology)
        except (OSError, ValueError) as error:
            QMessageBox.critical(self, tr("Export impossible"), str(error))
            return
        self.set_status(tr("Projet non chiffré exporté : {name}", name=target.name))

    def place_new_node(self, node, occupied):
        center = self.view.mapToScene(self.view.viewport().rect().center())
        bounds = NodeItem(node).boundingRect().adjusted(-16, -16, 16, 16)
        # Try the viewport centre first, then successive rings around it.
        radius = 0
        while True:
            offsets = [(0, 0)] if not radius else (
                [(x, y) for x in range(-radius, radius+1) for y in (-radius, radius)]
                + [(x, y) for y in range(1-radius, radius) for x in (-radius, radius)]
            )
            for dx, dy in sorted(offsets, key=lambda p: (p[0]*bounds.width())**2 + (p[1]*bounds.height())**2):
                x, y = center.x()+dx*bounds.width(), center.y()+dy*bounds.height()
                rect = bounds.translated(x, y)
                if not any(rect.intersects(other) for other in occupied):
                    node.x, node.y = x, y
                    occupied.append(rect)
                    return
            radius += 1

    def add_node(self, node: Node | None = None) -> None:
        dialog = NodeDialog(node, self)
        if dialog.exec():
            item = dialog.get_node()
            if item not in self.topology.nodes:
                self.place_new_node(item, [n.sceneBoundingRect() for n in self.scene.node_items.values()])
                self.topology.nodes.append(item)
            self.scene.refresh()
            self.refresh_lists()
            self.set_status(tr("Équipement modifié : {name}" if node else "Équipement ajouté : {name}", name=item.name))

    def edit_selected_node(self) -> None:
        selected = self.view.selected_node_ids()
        if len(selected) > 1:
            self.edit_group_type(selected)
            return
        node = self.current_node()
        if not node:
            return
        self.edit_node(node)

    def delete_selected_node(self) -> None:
        node = self.current_node()
        if not node:
            return
        self.delete_node(node)

    def edit_node(self, node: Node) -> None:
        self.add_node(node)

    def edit_group_type(self, node_ids: set[str]) -> bool:
        nodes = [node for node in self.topology.nodes if node.id in node_ids]
        if len(nodes) < 2:
            return False
        labels = {role_label(role): role for role in ROLE_LABELS}
        title = tr("Modifier le type de {count} équipements...", count=len(nodes))
        choices = list(labels)
        roles = {n.role for n in nodes}
        if len(roles) == 1 and role_label(nodes[0].role) in labels:
            index = choices.index(role_label(nodes[0].role))
        else:
            choices.insert(0, tr("Conserver les rôles actuels"))
            index = 0
        label, ok = QInputDialog.getItem(self, title, tr("Rôle"), choices, index, False)
        if not ok or label not in labels:
            return False
        role = labels[label]
        for node in nodes:
            node.role = role
            node.metadata.update(device_class=class_for_role(role), classification_manual=True)
        self.scene.refresh()
        self.refresh_lists()
        self.set_status(tr("{count} équipements reclassés : {role}", count=len(nodes), role=label))
        return True

    def delete_node(self, node: Node) -> None:
        count = sum(node.id in (link.source, link.target) for link in self.topology.links)
        if QMessageBox.question(self, tr("Supprimer l'équipement"),
                                tr("Supprimer « {name} » de la topologie ? Liaisons supprimées : {count}.",
                                   name=node.name, count=count),
                                QMessageBox.Yes | QMessageBox.Cancel, QMessageBox.Cancel) != QMessageBox.Yes:
            return
        self.topology.remove_node(node.id)
        self.scene.refresh()
        self.refresh_lists()
        self.set_status(tr("Équipement supprimé : {name}", name=node.name))

    def add_link(self, link: Link | None = None) -> None:
        if len(self.topology.nodes) < 2:
            QMessageBox.information(
                self,
                tr("Liaison"),
                tr("Il faut au moins deux équipements pour créer une liaison."),
            )
            return
        dialog = LinkDialog(self.topology, link, self)
        if dialog.exec():
            item = dialog.get_link()
            if item not in self.topology.links:
                self.topology.links.append(item)
            self.scene.refresh()
            self.refresh_lists()
            self.set_status(tr("Liaison mise à jour"))

    def edit_selected_link(self) -> None:
        link = self.current_link()
        if link:
            self.add_link(link)

    def delete_selected_link(self) -> None:
        link = self.current_link()
        if not link:
            return
        self.topology.links = [item for item in self.topology.links if item.id != link.id]
        self.scene.refresh()
        self.refresh_lists()
        self.set_status(tr("Liaison supprimée"))

    def run_discovery(self) -> None:
        dialog = DiscoveryDialog(self, self.snmp_settings)
        if not dialog.exec():
            return
        config_values = dialog.get_config()
        config_values["max_concurrency"] = int(self.snmp_settings.get("max_concurrency", 16))
        config = SnmpConfig(**config_values)
        self.update_settings_from_config(config)
        self.last_snmp_config = config
        self.start_discovery(config, do_layout=not bool(self.topology.nodes))

    def refresh_snmp(self) -> None:
        configs = self.discovery_configs_from_topology()
        if not configs:
            self.run_discovery()
            return
        self.start_discovery(configs, do_layout=False)

    def refresh_node_snmp(self, node: Node) -> None:
        if not node.ip:
            QMessageBox.information(
                self,
                tr("Actualisation SNMP impossible"),
                tr("Ce switch ne possède pas d'adresse IP."),
            )
            return
        profile = node.metadata.get("snmp_profile")
        if not isinstance(profile, dict) or not profile:
            self.edit_node_snmp_profile(node)
            return
        config = self.snmp_config_from_profile(profile, [node.ip])
        self.start_discovery(config, do_layout=False)

    def edit_node_snmp_profile(self, node: Node) -> None:
        if not node.ip:
            QMessageBox.information(
                self,
                tr("Connexion SNMP"),
                tr("Ajoutez d'abord une adresse IP à ce switch."),
            )
            return
        settings = dict(self.snmp_settings)
        profile = node.metadata.get("snmp_profile")
        if isinstance(profile, dict):
            settings.update(profile)
        dialog = DiscoveryDialog(self, settings)
        dialog.setWindowTitle(tr("Connexion SNMP - {name}", name=node.name))
        dialog.targets.setPlainText(node.ip)
        dialog.targets.setReadOnly(True)
        if not dialog.exec():
            return
        values = dialog.get_config()
        values["max_concurrency"] = int(self.snmp_settings.get("max_concurrency", 16))
        config = SnmpConfig(**values)
        node.metadata["snmp_profile"] = config.profile()
        self.set_status(tr("Connexion SNMP mise à jour : {name}", name=node.name))
        self.start_discovery(config, do_layout=False)

    def start_discovery(self, config: SnmpConfig | list[SnmpConfig], do_layout: bool) -> None:
        if self.discovery_thread and self.discovery_thread.isRunning():
            self.set_status(tr("Une découverte SNMP est déjà en cours..."))
            return
        self.discovery_do_layout = do_layout
        configs = config if isinstance(config, list) else [config]
        target_count = sum(len(item.targets) for item in configs)
        profile_count = len(configs)
        profile_text = tr(" / {count} profil(s)", count=profile_count) if profile_count > 1 else ""
        self.set_status(
            tr(
                "Découverte SNMP sur {count} cible(s){profiles}...",
                count=target_count,
                profiles=profile_text,
            )
        )
        self.progress.setRange(0, max(1, target_count))
        self.progress.setValue(0)
        self.progress.setFormat(f"0 / {target_count}")
        self.progress.setVisible(True)
        self.discovery_thread = QThread(self)
        self.discovery_worker = DiscoveryWorker(config)
        self.discovery_worker.moveToThread(self.discovery_thread)
        self.discovery_thread.started.connect(self.discovery_worker.run)
        self.discovery_worker.progress.connect(self.discovery_progress)
        self.discovery_worker.finished.connect(self.discovery_finished)
        self.discovery_worker.finished.connect(self.discovery_thread.quit)
        self.discovery_worker.finished.connect(self.discovery_worker.deleteLater)
        self.discovery_thread.finished.connect(self.discovery_thread.deleteLater)
        self.discovery_thread.finished.connect(lambda: setattr(self, "discovery_thread", None))
        self.discovery_thread.start()

    def discovery_progress(self, completed: int, total: int, target: str) -> None:
        self.progress.setRange(0, max(1, total))
        self.progress.setValue(completed)
        self.progress.setFormat(f"{completed} / {total}")
        self.set_status(tr("SNMP : {completed}/{total} - {target}", completed=completed, total=total, target=target))

    def discovery_finished(self, nodes: list[Node], errors: list[str]) -> None:
        self.progress.setVisible(False)
        self.progress.resetFormat()
        try:
            self.perform_discovery_results(nodes, errors, self.discovery_do_layout)
        except Exception as exception:
            log_path = log_exception("SNMP discovery result integration", exception)
            self.scene.refresh()
            self.refresh_lists()
            self.set_status(tr("Erreur pendant l'intégration des résultats SNMP"))
            QMessageBox.critical(
                self,
                tr("Erreur de découverte SNMP"),
                tr(
                    "Les données reçues n'ont pas toutes pu être intégrées.\n\n"
                    "{error}\n\nJournal : {path}",
                    error=exception,
                    path=log_path,
                ),
            )

    def perform_discovery_results(self, nodes: list[Node], errors: list[str], do_layout: bool) -> None:
        added = 0
        updated = 0
        refreshed_ids: set[str] = set()
        merged_duplicates = reconcile_discovery_nodes(self.topology)
        occupied = [n.sceneBoundingRect() for n in self.scene.node_items.values()]
        existing_by_ip = {node.ip: node for node in self.topology.nodes if node.ip}
        existing_by_mac = {
            node_mac_address(node).upper(): node
            for node in self.topology.nodes
            if node_mac_address(node)
        }
        existing_by_name = {
            _alias(node.name): node
            for node in self.topology.nodes
            if _alias(node.name) and str(node.metadata.get("source", "")) == "snmp-unresolved-neighbor"
        }
        for node in nodes:
            discovered_mac = node_mac_address(node).upper()
            collection_complete = bool(node.metadata.get("snmp_collection_complete", True))
            existing = (
                existing_by_ip.get(node.ip)
                or existing_by_mac.get(discovered_mac, None)
                or existing_by_name.get(_alias(node.name))
            )
            if existing:
                if not usable_mac_snapshot(node) and existing.metadata.get("mac_table"):
                    # Preserve the last inventory for display, never as fresh evidence.
                    node.metadata.update(mac_table_complete=False,
                                         mac_table=existing.metadata["mac_table"],
                                         mac_table_count=len(existing.metadata["mac_table"]))
                discovered_profile = node.metadata.get("snmp_profile")
                existing.name = node.name or existing.name
                existing.model = node.model or existing.model
                existing.location = node.location or existing.location
                existing.ip = node.ip or existing.ip
                if existing.metadata.get("classification_manual"):
                    existing.metadata.update({k: v for k, v in node.metadata.items()
                                              if k not in {"device_class", "classification_manual"}})
                else:
                    existing.role = node.role or existing.role
                    existing.metadata.update(node.metadata)
                if isinstance(discovered_profile, dict) and discovered_profile:
                    replace_node_snmp_profile(existing, node)
                existing.metadata.pop("source", None)
                if collection_complete:
                    refreshed_ids.add(existing.id)
                updated += 1
                continue
            if not do_layout:
                self.place_new_node(node, occupied)
            self.topology.nodes.append(node)
            if collection_complete:
                refreshed_ids.add(node.id)
            added += 1
        normalize_topology_snmp_text(self.topology)
        lldp_neighbor_count = sum(
            int(node.metadata.get("lldp_neighbor_count", 0))
            for node in nodes
        )
        cdp_neighbor_count = sum(
            int(node.metadata.get("cdp_neighbor_count", 0))
            for node in nodes
        )
        neighbor_count = lldp_neighbor_count + cdp_neighbor_count
        lldp_unavailable_count = sum(
            1 for node in nodes
            if node.metadata.get("lldp_mib_status") == "unavailable"
        )
        node_count_before_links = len(self.topology.nodes)
        changed_links, moved_ids = self.detect_changed_auto_links(refreshed_ids)
        self.topology.links = [link for link in self.topology.links if link.id not in moved_ids]
        removed_conflicting_links = prune_stale_discovery_links(
            self.topology,
            validated_node_ids=refreshed_ids,
        )
        removed_conflicting_links += prune_conflicting_discovery_links(self.topology)
        lldp_links = build_lldp_links(
            self.topology,
            source_node_ids=refreshed_ids,
        )
        self.topology.links.extend(lldp_links)
        merged_duplicates += reconcile_discovery_nodes(self.topology)
        removed_conflicting_links += prune_conflicting_discovery_links(self.topology)
        removed_mac_links = prune_mac_table_links(
            self.topology,
            validate_current_table=True,
            validated_node_ids=refreshed_ids,
        )
        cleaned_links = removed_mac_links + removed_conflicting_links + len(moved_ids)
        network_mac_links = build_mac_network_links(
            self.topology,
            source_node_ids=refreshed_ids,
        )
        self.topology.links.extend(network_mac_links)
        mac_links = build_mac_endpoint_nodes(self.topology)
        added_links = lldp_links + network_mac_links + mac_links
        added_link_reports = self.describe_added_links(added_links) if not do_layout else []
        unresolved_added = max(0, len(self.topology.nodes) - node_count_before_links)
        self.topology.links.extend(mac_links)
        # A reverse LLDP observation or a stronger source may have confirmed the link.
        missing_ids = {link.id for link in self.topology.links if link.metadata.get("snmp_missing")}
        changed_links = [row for row in changed_links
                         if "missing_id" not in row or row["missing_id"] in missing_ids]
        if do_layout:
            auto_layout(self.topology)
        self.scene.refresh()
        self.refresh_lists()
        if do_layout:
            self.fit_topology()
        message = tr(
            "{added} équipement(s) ajouté(s), {updated} actualisé(s), {neighbors} voisin(s) "
            "LLDP/CDP lu(s), {links} liaison(s) créée(s).",
            added=added,
            updated=updated,
            neighbors=neighbor_count,
            links=len(added_links),
        )
        if lldp_unavailable_count:
            message += tr(
                " {count} switch(s) sans LLDP-MIB accessible ; repli sur les tables MAC.",
                count=lldp_unavailable_count,
            )
        if unresolved_added:
            message += tr(" {count} voisin(s) non résolu(s) ajouté(s).", count=unresolved_added)
        uncertain_mac = sum(n.metadata.get("mac_table_complete") is False for n in nodes)
        if uncertain_mac:
            message += tr(" {count} table(s) MAC non vérifiable(s) ; aucune absence déduite.", count=uncertain_mac)
        if cleaned_links:
            message += tr(" {count} liaison(s) automatique(s) nettoyée(s).", count=cleaned_links)
        if merged_duplicates:
            message += tr(" {count} doublon(s) fusionné(s).", count=merged_duplicates)
        if changed_links:
            message += tr(" {count} liaison(s) à vérifier.", count=len(changed_links))
        if added_link_reports:
            message += tr(" {count} ajout(s) détecté(s).", count=len(added_link_reports))
        if errors:
            message += tr(" {count} erreur(s).", count=len(errors))
            QMessageBox.information(self, tr("Découverte terminée"), message + "\n\n" + "\n".join(errors[:12]))
        self.set_status(message)
        if changed_links or added_link_reports:
            self.show_change_report(changed_links, added_link_reports)
        elif not errors and neighbor_count == 0 and nodes:
            if lldp_unavailable_count:
                detail = tr(
                    "LLDP-MIB est indisponible, inaccessible ou désactivée sur {count} switch(s). "
                    "Les liaisons fiables ont été déduites via BRIDGE-MIB/Q-BRIDGE-MIB lorsque possible.",
                    count=lldp_unavailable_count,
                )
            else:
                detail = tr(
                    "Aucun voisin LLDP/CDP n'a été remonté par SNMP. Vérifiez que LLDP ou CDP "
                    "est actif sur les switchs et visible dans la vue SNMP utilisée."
                )
            QMessageBox.information(
                self,
                tr("Découverte terminée"),
                message + "\n\n" + detail,
            )

    def show_change_report(self, changed_links: list[dict[str, str]], added_links: list[dict[str, str]]) -> None:
        rows = added_links + changed_links
        dialog = ChangeReportDialog(tr("Rapport d'actualisation SNMP"), rows, self)
        dialog.absences_ignored.connect(self.ignore_absences)
        dialog.exec()

    def ignore_absences(self, link_ids: set[str]) -> None:
        count = 0
        for link in self.topology.links:
            if link.id in link_ids and link.metadata.get("snmp_missing"):
                link.metadata["snmp_missing_ignored"] = True
                count += 1
        self.set_status(tr("{count} absence(s) ignorée(s) jusqu'au retour des équipements", count=count))

    def describe_added_links(self, links: list[Link]) -> list[dict[str, str]]:
        reports: list[dict[str, str]] = []
        for link in links:
            source = self.topology.node_by_id(link.source)
            target = self.topology.node_by_id(link.target)
            if not source or not target:
                continue
            reports.append(
                self.change_report_row(
                    "AJOUT",
                    source,
                    target,
                    link,
                    tr("Nouvelle liaison détectée lors de l'actualisation SNMP"),
                )
            )
        return reports

    def detect_changed_auto_links(self, refreshed_node_ids: set[str]) -> tuple[list[dict[str, str]], set[str]]:
        changed: list[dict[str, str]] = []
        moved_ids: set[str] = set()
        for link in self.topology.links:
            if link.source not in refreshed_node_ids:
                continue
            source = self.topology.node_by_id(link.source)
            target = self.topology.node_by_id(link.target)
            if not source or not target:
                continue
            if link.protocol in {"lldp", "cdp"}:
                if ((link.protocol == "lldp" and source.metadata.get("lldp_mib_status") == "unavailable")
                        or not isinstance(source.metadata.get(f"{link.protocol}_neighbors"), list)):
                    continue
                reason = self.lldp_link_change_reason(source, target, link)
            elif link.protocol == "mac-table":
                if not usable_mac_snapshot(source):
                    continue
                reason = self.mac_link_change_reason(source, target, link)
                if reason and reason[0] == "ABSENT":
                    misses = min(2, link.metadata.get("mac_missing_scans", 0) + 1)
                    link.metadata["mac_missing_scans"] = misses
                    if misses < 2:
                        continue
            else:
                continue
            if reason:
                event_type, message, new_port = reason
                if event_type == "DEPLACEMENT":
                    clear_missing_link(link)
                    moved_ids.add(link.id)
                else:
                    link.metadata["snmp_missing"] = True
                if link.metadata.get("snmp_missing_ignored"):
                    continue
                changed.append(
                    self.change_report_row(
                        event_type,
                        source,
                        target,
                        link,
                        message,
                        old_port=link.source_port if event_type == "DEPLACEMENT" else "",
                        new_port=new_port if event_type == "DEPLACEMENT" else "",
                    )
                )
            else:
                clear_missing_link(link)
        return changed, moved_ids

    def lldp_link_change_reason(self, source: Node, target: Node, link: Link) -> tuple[str, str, str] | None:
        neighbors = []
        for key in ("lldp_neighbors", "cdp_neighbors"):
            value = source.metadata.get(key, [])
            if isinstance(value, list):
                neighbors.extend(item for item in value if isinstance(item, dict))
        same_port = [
            item for item in neighbors
            if _port_key(str(item.get("local_port", ""))) == _port_key(link.source_port)
        ]
        target_aliases = self.node_aliases_for_match(target)
        matching_elsewhere = [
            item for item in neighbors
            if any(
                _match_alias(value, target_aliases)
                for value in {
                    str(item.get("remote_port", "")),
                    str(item.get("remote_name", "")),
                    str(item.get("remote_ip", "")),
                    str(item.get("remote_chassis_id", "")),
                }
            )
        ]
        if not same_port:
            if matching_elsewhere:
                ports = ", ".join(str(item.get("local_port", "?")) for item in matching_elsewhere)
                return ("DEPLACEMENT", tr("Voisin retrouvé sur un autre port"), ports)
            return ("ABSENT", tr("Le port local n'apparaît plus dans LLDP/CDP"), "")
        for item in same_port:
            remote_values = {
                str(item.get("remote_port", "")),
                str(item.get("remote_name", "")),
                str(item.get("remote_ip", "")),
                str(item.get("remote_chassis_id", "")),
            }
            if any(_match_alias(value, target_aliases) for value in remote_values):
                speed = str(item.get("speed", ""))
                if speed:
                    link.speed = speed
                return None
        if matching_elsewhere:
            ports = ", ".join(str(item.get("local_port", "?")) for item in matching_elsewhere)
            return ("DEPLACEMENT", tr("Voisin retrouvé sur un autre port"), ports)
        visible = ", ".join(
            str(item.get("remote_name") or item.get("remote_chassis_id") or item.get("remote_port") or "?")
            for item in same_port
        )
        return ("CHANGEMENT", tr("Voisin différent sur ce port : {value}", value=visible), "")

    def mac_link_change_reason(self, source: Node, target: Node, link: Link) -> tuple[str, str, str] | None:
        if not usable_mac_snapshot(source):
            return None
        target_mac = link_observed_mac(link, target)
        if not target_mac:
            return None
        mac_table = source.metadata.get("mac_table", [])
        rows = [
            row for row in mac_table
            if isinstance(row, dict) and normalize_mac(str(row.get("mac", ""))).upper() == target_mac.upper()
        ]
        if not rows:
            return ("ABSENT", tr("MAC {mac} absente de la table MAC", mac=target_mac), "")
        same_port = [
            row for row in rows
            if _port_key(str(row.get("port", ""))) == _port_key(link.source_port)
        ]
        if same_port:
            speed = str(same_port[0].get("speed", ""))
            if speed:
                link.speed = speed
            if not target.ip and same_port[0].get("ip"):
                target.ip = str(same_port[0].get("ip", ""))
            return None
        if any(str(row.get("port", "")) in {"", "0"} for row in rows):
            return None
        ports = ", ".join(sorted({str(row["port"]) for row in rows}))
        return ("DEPLACEMENT", tr("MAC {mac} vue sur un autre port", mac=target_mac), ports)

    def change_report_row(
        self,
        event_type: str,
        source: Node,
        target: Node,
        link: Link,
        reason: str,
        old_port: str = "",
        new_port: str = "",
    ) -> dict[str, str]:
        source_info = self.node_report_parts(source)
        target_info = self.node_report_parts(target)
        return {
            **({"missing_id": link.id} if link.metadata.get("snmp_missing") else {}),
            "type": tr({"DEPLACEMENT": "DÉPLACEMENT"}.get(event_type, event_type)),
            "source_name": source_info["name"],
            "source_ip": source_info["ip"],
            "source_mac": source_info["mac"],
            "source_oui": source_info["oui"],
            "source_port": link.source_port or "",
            "old_port": old_port or "",
            "new_port": new_port or "",
            "target_name": target_info["name"],
            "target_ip": target_info["ip"],
            "target_mac": target_info["mac"],
            "target_oui": target_info["oui"],
            "target_port": link.target_port or "",
            "protocol": link.protocol or "",
            "speed": link.speed or "",
            "reason": reason,
        }

    def node_aliases_for_match(self, node: Node) -> set[str]:
        values = {
            node.name,
            node.ip,
            node_mac_address(node),
            str(node.metadata.get("mac_address", "")),
            normalize_mac(str(node.metadata.get("remote_port", ""))),
            str(node.metadata.get("lldp_placeholder_key", "")),
        }
        values.update(node_ip_addresses(node))
        return {_alias(value) for value in values if _alias(value)}

    def node_report(self, node: Node) -> str:
        info = self.node_report_parts(node)
        return (
            f"nom={info['name'] or '?'}; "
            f"ip={info['ip'] or '?'}; "
            f"mac={info['mac'] or '?'}; "
            f"oui={info['oui'] or '?'}"
        )

    def node_report_parts(self, node: Node) -> dict[str, str]:
        mac = node_mac_address(node)
        oui = str(node.metadata.get("oui_vendor", ""))
        if (not oui or oui == "OUI inconnu") and mac:
            oui = vendor_for_mac(mac)
        if oui == "OUI inconnu":
            oui = ""
        return {
            "name": node.name or "",
            "ip": node_ip_text(node),
            "mac": mac or "",
            "oui": oui or "",
        }

    def cleanup_mac_links(self) -> None:
        removed = prune_mac_table_links(self.topology, validate_current_table=True)
        self.scene.refresh()
        self.refresh_lists()
        self.set_status(tr("{count} liaison(s) MAC nettoyée(s)", count=removed))

    def scan_arp_ips(self) -> None:
        if self.arp_thread and self.arp_thread.isRunning():
            self.set_status(tr("Une recherche IP est déjà en cours..."))
            return
        defaults = "\n".join(infer_default_networks(self.topology))
        networks_raw, ok = QInputDialog.getMultiLineText(
            self,
            tr("Association des adresses IP"),
            tr("Réseaux locaux à analyser si les caches ne suffisent pas (un par ligne, vide = caches uniquement) :"),
            defaults,
        )
        if not ok:
            return
        networks = [line.strip() for line in networks_raw.replace(",", "\n").splitlines() if line.strip()]
        target_macs = topology_macs_requiring_ip(self.topology)
        timeout_ms = int(float(self.snmp_settings.get("timeout", 1.5)) * 1000)
        max_workers = int(self.snmp_settings.get("max_concurrency", 16))
        self.set_status(tr("Préparation de la recherche IP..."))
        self.progress.setRange(0, 0)
        self.progress.setVisible(True)
        self.arp_thread = QThread(self)
        self.arp_worker = ArpScanWorker(
            networks,
            timeout_ms=timeout_ms,
            max_workers=max_workers,
            target_macs=target_macs,
        )
        self.arp_worker.moveToThread(self.arp_thread)
        self.arp_thread.started.connect(self.arp_worker.run)
        self.arp_worker.progress.connect(self.arp_scan_progress)
        self.arp_worker.finished.connect(self.arp_scan_finished)
        self.arp_worker.finished.connect(self.arp_thread.quit)
        self.arp_worker.finished.connect(self.arp_worker.deleteLater)
        self.arp_thread.finished.connect(self.arp_thread.deleteLater)
        self.arp_thread.finished.connect(lambda: setattr(self, "arp_thread", None))
        self.arp_thread.start()

    def arp_scan_progress(self, phase: str, completed: int, total: int) -> None:
        if phase == "active_scan" and total > 0:
            self.progress.setRange(0, total)
            self.progress.setValue(completed)
            self.set_status(
                tr(
                    "Scan du réseau local : {completed}/{total}",
                    completed=completed,
                    total=total,
                )
            )
            return
        self.progress.setRange(0, 0)
        labels = {
            "arp_cache": "Lecture de la table ARP Windows...",
            "scanner_cache": "Lecture du cache Advanced IP Scanner...",
            "finalizing": "Préparation des associations IP...",
        }
        self.set_status(tr(labels.get(phase, "Recherche IP en cours...")))

    def arp_scan_finished(
        self,
        arp_table: IpAddressTable,
        hostnames: dict[str, str],
        errors: list[str],
        stats: IpMacDiscoveryStats | None,
    ) -> None:
        self.progress.setVisible(False)
        apply_result = apply_ip_mac_changes(
            self.topology,
            arp_table,
            hostnames,
        )
        ip_updates = apply_result.ip_updates
        name_updates = apply_result.name_updates
        self.scene.refresh_nodes(apply_result.changed_node_ids)
        self.refresh_list_entries(apply_result.changed_node_ids)
        if stats is None:
            message = tr("Association IP interrompue.")
        else:
            message = tr(
                "Association IP terminée : ARP {arp}, cache Advanced IP Scanner {scanner}, IP appliquées {ips}, noms appliqués {names}.",
                arp=stats.local_arp_entries,
                scanner=stats.advanced_scanner_entries,
                ips=ip_updates,
                names=name_updates,
            )
            if stats.active_targets:
                message += tr(" Scan actif : {count} adresses testées.", count=stats.active_targets)
            elif stats.unresolved_target_macs:
                message += tr(
                    " MAC encore sans IP : {count}. Aucun paquet actif n'a été envoyé.",
                    count=stats.unresolved_target_macs,
                )
            else:
                message += tr(" Les caches ont suffi : aucun paquet actif envoyé.")
        if errors:
            message += tr(" {count} avertissement(s).", count=len(errors))
            QMessageBox.information(
                self,
                tr("Association des adresses IP"),
                message + "\n\n" + "\n".join(errors[:12]),
            )
        self.set_status(message)

    def toggle_monitoring(self) -> None:
        if self.monitor_timer.isActive():
            self.monitor_timer.stop()
            for link in self.topology.links:
                link.metadata.pop("traffic", None)
                link.metadata.pop("offline", None)
                link.metadata.pop("monitor_state", None)
            self.scene.refresh_links()
            self.refresh_lists()
            self.actions["monitor"].setChecked(False)
            self.retranslate_ui()
            self.set_status(tr("Surveillance arrêtée"))
            return
        configs = self.discovery_configs_from_topology()
        if not configs:
            QMessageBox.information(
                self,
                tr("Démarrer la surveillance"),
                tr("Aucun switch avec une IP n'est disponible. Ajoutez une IP ou lancez une découverte SNMP."),
            )
            self.actions["monitor"].setChecked(False)
            return
        self.monitor_samples.clear()
        self.poll_monitoring()
        self.monitor_timer.start()
        self.actions["monitor"].setChecked(True)
        self.retranslate_ui()
        self.set_status(
            tr(
                "Surveillance active - actualisation toutes les {seconds} s",
                seconds=self.snmp_settings["monitor_interval"],
            )
        )

    def poll_monitoring(self) -> None:
        configs = self.discovery_configs_from_topology()
        if not configs:
            return
        if self.monitor_thread and self.monitor_thread.isRunning():
            return
        self.monitor_thread = QThread(self)
        self.monitor_worker = MonitoringWorker(configs, self.topology, self.monitor_samples)
        self.monitor_worker.moveToThread(self.monitor_thread)
        self.monitor_thread.started.connect(self.monitor_worker.run)
        self.monitor_worker.finished.connect(self.monitoring_finished)
        self.monitor_worker.finished.connect(self.monitor_thread.quit)
        self.monitor_worker.finished.connect(self.monitor_worker.deleteLater)
        self.monitor_thread.finished.connect(self.monitor_thread.deleteLater)
        self.monitor_thread.finished.connect(lambda: setattr(self, "monitor_thread", None))
        self.monitor_thread.start()

    def monitoring_finished(self, rates: dict[str, str], samples: dict[str, CounterSample], errors: list[str]) -> None:
        offline_ids = set()
        unknown_ids = set()
        if isinstance(samples, dict) and "samples" in samples:
            offline_ids = set(samples.get("offline", set()))
            unknown_ids = set(samples.get("unknown", set()))
            self.monitor_samples = samples.get("samples", {})
        else:
            self.monitor_samples = samples
        active_ids = set(self.monitor_samples)
        for link in self.topology.links:
            if link.id in rates:
                link.metadata["traffic"] = rates[link.id]
                link.metadata["offline"] = False
                link.metadata["monitor_state"] = "up"
            elif link.id in offline_ids:
                link.metadata.pop("traffic", None)
                link.metadata["offline"] = True
                link.metadata["monitor_state"] = "down"
            elif link.id in active_ids:
                link.metadata.pop("traffic", None)
                link.metadata["offline"] = False
                link.metadata["monitor_state"] = "up"
            elif link.id in unknown_ids:
                link.metadata.pop("traffic", None)
                link.metadata.pop("offline", None)
                link.metadata["monitor_state"] = "unknown"
            else:
                link.metadata.pop("traffic", None)
                link.metadata.pop("offline", None)
                link.metadata.pop("monitor_state", None)
        self.scene.refresh_links()
        self.refresh_lists()
        if errors:
            self.set_status(
                tr(
                    "Surveillance : {errors} erreur(s), {links} liaison(s) actualisée(s)",
                    errors=len(errors),
                    links=len(rates),
                )
            )

    def optimize_layout(self) -> None:
        self.optimize_visible_layout()
        self.scene.refresh()
        self.refresh_lists()
        self.fit_topology()
        self.set_status(tr("Vue réorganisée"))

    def optimize_visible_layout(self) -> None:
        visible_ids = {
            node.id for node in self.topology.nodes
            if self.node_matches_filters(node)
        }
        sub_topology = Topology(
            name=self.topology.name,
            nodes=[node for node in self.topology.nodes if node.id in visible_ids],
            links=[
                link for link in self.topology.links
                if link.source in visible_ids and link.target in visible_ids
                and (not self.scene.layers.vlan or
                     (link.id in self.scene.link_items and self.scene.layers.vlan in self.scene.link_items[link.id].vids))
            ],
        )
        auto_layout(sub_topology)

    def export_png(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, tr("Exporter en PNG..."), "", "PNG (*.png)")
        if not path:
            return
        export_scene_png(self.scene, Path(path).with_suffix(".png"))
        self.set_status(tr("Export PNG terminé"))

    def export_svg(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, tr("Exporter en SVG..."), "", "SVG (*.svg)")
        if not path:
            return
        export_scene_svg(self.scene, Path(path).with_suffix(".svg"))
        self.set_status(tr("Export SVG terminé"))

    def export_xlsx(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, tr("Exporter vers Excel..."), "", "Excel (*.xlsx)")
        if not path:
            return
        export_topology_xlsx(self.topology, Path(path).with_suffix(".xlsx"))
        self.set_status(tr("Export Excel terminé"))

    def show_link_vlans(self, row):
        item = self.scene.link_items.get(row.data(Qt.UserRole))
        if item:
            QMessageBox.information(self, "VLAN", item.toolTip())

    def choose_vlan_color(self):
        color = QColorDialog.getColor(QColor(self.scene.layers.accent), self, tr("Choisir la couleur VLAN…"))
        if color.isValid():
            self.layer_actions["vlan"][0].setChecked(True)
            self.update_layers(accent=color.name(), mode="vlan")

    def update_layers(self, **changes):
        layers = replace(self.scene.layers, **changes)
        self.scene.set_layers(layers)
        for label in self.speed_legends:
            label.setVisible(layers.mode == "speed")
        self.legend_section_label.setText(tr({"speed": "Légende des vitesses",
            "vlan": "Couleur VLAN · gris : autre ou inconnu", "neutral": "Couleur : neutre"}[layers.mode]))
        for id_, item in self.scene.node_items.items():
            in_scope = not layers.vlan or layers.vlan in self.node_vids.get(id_, ())
            item.setOpacity(1 if in_scope else 0.3)
            item.setFlag(NodeItem.ItemIsSelectable, in_scope)
        for item in self.scene.link_items.values():
            item.setOpacity(1 if not layers.vlan or layers.vlan in item.vids or item.link.metadata.get("offline") else 0.3)

    def change_vlan(self):
        self.scene.layers = replace(self.scene.layers, vlan=self.vlan_filter.currentData() or "")
        self.refresh_lists()

    def refresh_vlan_choices(self):
        old = self.scene.layers.vlan
        catalog = {}
        self.node_vids = {}
        by_id = {n.id: n for n in self.topology.nodes}
        for n in self.topology.nodes:
            inventory = n.metadata.get("vlan_catalog", {})
            self.node_vids[n.id] = set(inventory)
            for vid, name in inventory.items():
                catalog[vid] = name or catalog.get(vid, "")
        for link in self.topology.links:
            for a, b, port in ((link.source, link.target, link.source_port),
                               (link.target, link.source, link.target_port)):
                sw, terminal = by_id.get(a), by_id.get(b)
                if sw and terminal and node_device_class(terminal) == "terminal":
                    self.node_vids[b].update(self.scene.observations.get(a, {}).get(
                        (node_mac_address(terminal).upper(), port_key(port)), ()))
        self.vlan_filter.blockSignals(True)
        self.vlan_filter.clear()
        self.vlan_filter.addItem(tr("Tous les VLAN"), "")
        for vid in sorted((v for v in catalog if str(v).isdigit()), key=int):
            self.vlan_filter.addItem(f"{vid} · {catalog[vid]}" if catalog[vid] else str(vid), vid)
        self.vlan_filter.setCurrentIndex(max(0, self.vlan_filter.findData(old)))
        self.vlan_filter.blockSignals(False)
        self.scene.layers = replace(self.scene.layers, vlan=self.vlan_filter.currentData() or "")

    def refresh_lists(self) -> None:
        self.refresh_vlan_choices()
        self.update_layers()
        nodes_by_id = {node.id: node for node in self.topology.nodes}
        with QSignalBlocker(self.node_list):
            self._node_rows.clear()
            self.node_list.clear()
            for node in self.topology.nodes:
                if not self.node_matches_filters(node):
                    continue
                ip_text = node_ip_text(node)
                self.node_list.addItem(f"{node.name} - {ip_text}" if ip_text else node.name)
                row = self.node_list.item(self.node_list.count() - 1)
                row.setData(Qt.UserRole, node.id)
                self._node_rows[node.id] = row
        self.sync_selection_from_scene()

        self.link_list.clear()
        for link in self.topology.links:
            source = nodes_by_id.get(link.source)
            target = nodes_by_id.get(link.target)
            if not source or not target:
                continue
            if not self.node_matches_filters(source) or not self.node_matches_filters(target):
                continue
            if self.scene.layers.vlan:
                item = self.scene.link_items.get(link.id)
                if not item or self.scene.layers.vlan not in item.vids:
                    continue
            speed = f" [{link.speed}]" if link.speed else ""
            label = f"{source.name}:{link.source_port or '?'} -> {target.name}:{link.target_port or '?'}{speed}"
            self.link_list.addItem(label)
            self.link_list.item(self.link_list.count() - 1).setData(Qt.UserRole, link.id)

    def refresh_list_entries(self, node_ids: set[str] | frozenset[str]) -> None:
        if not node_ids:
            return
        nodes_by_id = {node.id: node for node in self.topology.nodes}
        for index in range(self.node_list.count()):
            item = self.node_list.item(index)
            node_id = str(item.data(Qt.UserRole) or "")
            if node_id not in node_ids:
                continue
            node = nodes_by_id.get(node_id)
            if node:
                ip_text = node_ip_text(node)
                item.setText(f"{node.name} - {ip_text}" if ip_text else node.name)

        links_by_id = {link.id: link for link in self.topology.links}
        for index in range(self.link_list.count()):
            item = self.link_list.item(index)
            link = links_by_id.get(str(item.data(Qt.UserRole) or ""))
            if not link or (link.source not in node_ids and link.target not in node_ids):
                continue
            source = nodes_by_id.get(link.source)
            target = nodes_by_id.get(link.target)
            if not source or not target:
                continue
            speed = f" [{link.speed}]" if link.speed else ""
            item.setText(
                f"{source.name}:{link.source_port or '?'} -> "
                f"{target.name}:{link.target_port or '?'}{speed}"
            )

    def fit_topology(self) -> None:
        if self.scene.layers.vlan:
            rect = QRectF()
            for item in self.scene.node_items.values():
                if self.node_matches_filters(item.node):
                    rect = rect.united(item.sceneBoundingRect())
        else:
            rect = self.scene.visible_items_bounding_rect()
        if rect.isEmpty():
            return
        self.view.fit_topology(rect)

    def apply_filters(self) -> None:
        self.scene.set_filters(
            self.show_network.isChecked(),
            self.show_terminals.isChecked(),
            self.show_unknown.isChecked(),
        )
        self.refresh_lists()

    def node_matches_filters(self, node: Node) -> bool:
        if self.scene.layers.vlan and self.scene.layers.vlan not in self.node_vids.get(node.id, ()):
            return False
        node_type = node_device_class(node)
        return (
            (node_type == "network" and self.show_network.isChecked())
            or (node_type == "terminal" and self.show_terminals.isChecked())
            or (node_type == "unknown" and self.show_unknown.isChecked())
        )

    def show_node_details(self, node: Node) -> None:
        if node_device_class(node) == "network":
            self.show_terminal_canvas(node)
            return
        NodeDetailsDialog(node, self).exec()

    def show_terminal_canvas(self, node: Node) -> None:
        if node_device_class(node) != "network":
            NodeDetailsDialog(node, self).exec()
            return
        TerminalCanvasDialog(self.topology, node, self, edit_group=self.edit_group_type).exec()

    def show_raw_node_details(self, node: Node) -> None:
        NodeDetailsDialog(node, self).exec()

    def run_search(self) -> None:
        query = self.search.text().strip().lower()
        if not query:
            return
        for node in self.topology.nodes:
            if node_device_class(node) == "network" and self.node_matches_query(node, query):
                self.show_network.setChecked(True)
                self.scene.blink_node(node.id)
                item = self.scene.node_items.get(node.id)
                if item:
                    self.view.centerOn(item)
                self.set_status(tr("Trouvé : {name}", name=node.name))
                return
        for terminal in self.topology.nodes:
            if node_device_class(terminal) != "terminal" or not self.node_matches_query(terminal, query):
                continue
            switch = self.find_parent_switch(terminal)
            if switch:
                dialog = TerminalCanvasDialog(self.topology, switch, self, initial_query=query,
                                              blink_node_id=terminal.id, edit_group=self.edit_group_type)
                dialog.exec()
                self.set_status(tr("Terminal trouvé sur {name}", name=switch.name))
                return
        self.set_status(tr("Aucun résultat"))

    def node_matches_query(self, node: Node, query: str) -> bool:
        mac = node_mac_address(node)
        vendor = str(node.metadata.get("oui_vendor", ""))
        haystack = " ".join([node.name, node_ip_text(node), node.model, mac, vendor]).lower()
        return query in haystack

    def find_parent_switch(self, terminal: Node) -> Node | None:
        for link in self.topology.links:
            if link.source == terminal.id:
                other = self.topology.node_by_id(link.target)
            elif link.target == terminal.id:
                other = self.topology.node_by_id(link.source)
            else:
                continue
            if other and node_device_class(other) == "network":
                return other
        return None

    def classify_unknown_nodes(self) -> None:
        dialog = UnknownClassificationDialog(self.topology, self)
        dialog.exec()
        self.scene.refresh()
        self.refresh_lists()

    def open_settings(self) -> None:
        dialog = SettingsDialog(self.snmp_settings, self)
        if not dialog.exec():
            return
        self.snmp_settings.update(dialog.get_settings())
        self.store_topology_settings()
        self.monitor_timer.setInterval(int(self.snmp_settings["monitor_interval"]) * 1000)
        if self.last_snmp_config is not None:
            self.apply_settings_to_config(self.last_snmp_config)
        self.set_status(tr("Réglages mis à jour"))

    def update_oui_database(self) -> None:
        if self.oui_thread and self.oui_thread.isRunning():
            self.set_status(tr("Une mise à jour OUI est déjà en cours..."))
            return
        self.set_status(tr("Mise à jour de la base OUI IEEE..."))
        self.progress.setRange(0, 0)
        self.progress.setVisible(True)
        self.oui_thread = QThread(self)
        self.oui_worker = OuiUpdateWorker()
        self.oui_worker.moveToThread(self.oui_thread)
        self.oui_thread.started.connect(self.oui_worker.run)
        self.oui_worker.finished.connect(self.oui_update_finished)
        self.oui_worker.finished.connect(self.oui_thread.quit)
        self.oui_worker.finished.connect(self.oui_worker.deleteLater)
        self.oui_thread.finished.connect(self.oui_thread.deleteLater)
        self.oui_thread.finished.connect(lambda: setattr(self, "oui_thread", None))
        self.oui_thread.start()

    def oui_update_finished(self, count: int, path: str, error: str) -> None:
        self.progress.setVisible(False)
        if error:
            QMessageBox.warning(
                self,
                tr("Mise à jour OUI"),
                tr("Impossible de mettre à jour la base OUI.\n\n{error}", error=error),
            )
            self.set_status(tr("Erreur de mise à jour OUI"))
            return
        self.refresh_node_oui_vendors()
        self.scene.refresh()
        self.refresh_lists()
        self.set_status(tr("Base OUI mise à jour : {count} entrée(s)", count=count))
        QMessageBox.information(
            self,
            tr("Mise à jour OUI"),
            tr("Base OUI locale mise à jour avec {count} entrée(s).\n\n{path}", count=count, path=path),
        )

    def refresh_node_oui_vendors(self) -> None:
        for node in self.topology.nodes:
            mac = node_mac_address(node)
            if not mac:
                continue
            vendor = vendor_for_mac(mac)
            if vendor == "OUI inconnu":
                node.metadata.pop("oui_vendor", None)
            else:
                node.metadata["oui_vendor"] = vendor

    def config_from_topology(self) -> SnmpConfig:
        targets: list[str] = []
        seen: set[str] = set()
        for node in self.topology.nodes:
            if node_device_class(node) != "network" or not node.ip:
                continue
            if node.ip in seen:
                continue
            seen.add(node.ip)
            targets.append(node.ip)
        config = SnmpConfig(targets=targets)
        self.apply_settings_to_config(config)
        return config

    def discovery_configs_from_topology(self) -> list[SnmpConfig]:
        groups: dict[tuple[tuple[str, str], ...], dict[str, object]] = {}
        targets_by_key: dict[tuple[tuple[str, str], ...], list[str]] = {}
        seen_targets: set[str] = set()
        network_nodes = [
            node for node in self.topology.nodes
            if node_device_class(node) == "network" and node.ip
        ]
        has_saved_profiles = any(
            isinstance(node.metadata.get("snmp_profile"), dict)
            and bool(node.metadata.get("snmp_profile"))
            for node in network_nodes
        )
        for node in network_nodes:
            if node.ip in seen_targets:
                continue
            profile = node.metadata.get("snmp_profile", {})
            if not isinstance(profile, dict):
                profile = {}
            if has_saved_profiles and not profile:
                continue
            seen_targets.add(node.ip)
            merged = self.default_snmp_settings()
            merged.update({
                "version": self.snmp_settings.get("version", merged["version"]),
                "community": self.snmp_settings.get("community", merged["community"]),
                "username": self.snmp_settings.get("username", merged["username"]),
                "auth_key": self.snmp_settings.get("auth_key", merged["auth_key"]),
                "privacy_key": self.snmp_settings.get("privacy_key", merged["privacy_key"]),
                "auth_protocol": self.snmp_settings.get("auth_protocol", merged["auth_protocol"]),
                "privacy_protocol": self.snmp_settings.get("privacy_protocol", merged["privacy_protocol"]),
                "timeout": self.snmp_settings.get("timeout", merged["timeout"]),
                "target_timeout": self.snmp_settings.get("target_timeout", merged["target_timeout"]),
                "max_concurrency": self.snmp_settings.get("max_concurrency", merged["max_concurrency"]),
            })
            merged.update({key: value for key, value in profile.items() if key in merged})
            key = tuple(sorted((str(item_key), str(item_value)) for item_key, item_value in merged.items()))
            groups[key] = merged
            targets_by_key.setdefault(key, []).append(node.ip)
        configs: list[SnmpConfig] = []
        for key, targets in targets_by_key.items():
            profile = groups[key]
            configs.append(self.snmp_config_from_profile(profile, targets))
        return configs

    def snmp_config_from_profile(self, profile: dict[str, object], targets: list[str]) -> SnmpConfig:
        return SnmpConfig(
            targets=targets,
            version=str(profile.get("version", "v2c")),
            community=str(profile.get("community", "public")),
            username=str(profile.get("username", "")),
            auth_key=str(profile.get("auth_key", "")),
            privacy_key=str(profile.get("privacy_key", "")),
            auth_protocol=str(profile.get("auth_protocol", "SHA")),
            privacy_protocol=str(profile.get("privacy_protocol", "AES128")),
            timeout=float(profile.get("timeout", 1.5)),
            target_timeout=float(profile.get("target_timeout", 900.0)),
            max_concurrency=int(profile.get("max_concurrency", 16)),
        )

    def default_snmp_settings(self) -> dict[str, object]:
        return {
            "version": "v2c",
            "community": "public",
            "username": "",
            "auth_key": "",
            "privacy_key": "",
            "auth_protocol": "SHA",
            "privacy_protocol": "AES128",
            "timeout": 1.5,
            "target_timeout": 900.0,
            "max_concurrency": 16,
            "monitor_interval": 5,
        }

    def load_topology_settings(self) -> None:
        settings = self.default_snmp_settings()
        stored = self.topology.metadata.get("snmp_settings", {})
        if isinstance(stored, dict):
            settings.update(stored)
        self.snmp_settings = settings
        self.monitor_timer.setInterval(int(self.snmp_settings["monitor_interval"]) * 1000)

    def store_topology_settings(self) -> None:
        self.topology.metadata["snmp_settings"] = dict(self.snmp_settings)

    def apply_settings_to_config(self, config: SnmpConfig) -> None:
        config.version = str(self.snmp_settings.get("version", config.version))
        config.community = str(self.snmp_settings.get("community", config.community))
        config.username = str(self.snmp_settings.get("username", config.username))
        config.auth_key = str(self.snmp_settings.get("auth_key", config.auth_key))
        config.privacy_key = str(self.snmp_settings.get("privacy_key", config.privacy_key))
        config.auth_protocol = str(self.snmp_settings.get("auth_protocol", config.auth_protocol))
        config.privacy_protocol = str(self.snmp_settings.get("privacy_protocol", config.privacy_protocol))
        config.timeout = float(self.snmp_settings.get("timeout", config.timeout))
        config.target_timeout = float(self.snmp_settings.get("target_timeout", config.target_timeout))
        config.max_concurrency = int(self.snmp_settings.get("max_concurrency", config.max_concurrency))

    def update_settings_from_config(self, config: SnmpConfig) -> None:
        self.snmp_settings.update({
            "version": config.version,
            "community": config.community,
            "username": config.username,
            "auth_key": config.auth_key,
            "privacy_key": config.privacy_key,
            "auth_protocol": config.auth_protocol,
            "privacy_protocol": config.privacy_protocol,
            "timeout": config.timeout,
            "target_timeout": config.target_timeout,
            "max_concurrency": config.max_concurrency,
        })
        self.store_topology_settings()

    def focus_search(self) -> None:
        self.search.setFocus()
        self.search.selectAll()

    def sync_selection_from_scene(self) -> None:
        selected = self.view.selected_node_ids()
        listed = {row.data(Qt.UserRole) for row in self.node_list.selectedItems()}
        with QSignalBlocker(self.node_list):
            for node_id in selected ^ listed:
                row = self._node_rows.get(node_id)
                if row is not None:
                    row.setSelected(node_id in selected)
        count = len(selected)
        action = self.actions["edit_selection"]
        action.setEnabled(bool(count))
        action.setText(tr("Modifier le type de {count} équipements...", count=count) if count > 1
                       else tr("Modifier l'équipement..." if count else "Modifier la sélection..."))
        self.equipment_section_label.setText(tr("Équipements") if not count else
                                             tr("Équipements · sélection : {count}", count=count))

    def sync_selection_from_list(self) -> None:
        selected = {row.data(Qt.UserRole) for row in self.node_list.selectedItems()}
        with QSignalBlocker(self.scene):
            for node_id in selected ^ self.view.selected_node_ids():
                item = self.scene.node_items.get(node_id)
                if item:
                    item.setSelected(node_id in selected)
        self.sync_selection_from_scene()
        if len(selected) == 1:
            item = self.scene.node_items.get(next(iter(selected)))
            if item:
                self.view.ensureVisible(item)

    def open_list_node(self, row) -> None:
        node = self.topology.node_by_id(row.data(Qt.UserRole))
        if node:
            self.show_node_details(node)

    def node_list_menu(self, pos) -> None:
        row = self.node_list.itemAt(pos)
        if row is None:
            return
        if not row.isSelected():
            self.node_list.clearSelection()
            self.node_list.setCurrentItem(row)
            row.setSelected(True)
        menu = QMenu(self.node_list)
        menu.addAction(self.actions["edit_selection"])
        menu.exec(self.node_list.viewport().mapToGlobal(pos))

    def current_node(self) -> Node | None:
        selected = self.view.selected_node_ids()
        return self.topology.node_by_id(next(iter(selected))) if len(selected) == 1 else None

    def current_link(self) -> Link | None:
        selected = self.link_list.currentItem()
        if not selected:
            return None
        link_id = selected.data(Qt.UserRole)
        return next((link for link in self.topology.links if link.id == link_id), None)

    def set_status(self, text: str) -> None:
        self.status.setText(text)

    def shutdown_workers(self) -> None:
        if self._shutdown_started:
            return
        self._shutdown_started = True
        self.monitor_timer.stop()

        workers = [
            getattr(self, name, None)
            for name in ("discovery_worker", "monitor_worker", "arp_worker", "oui_worker")
        ]
        for worker in workers:
            cancel = getattr(worker, "cancel", None)
            if callable(cancel):
                cancel()

        threads = [
            thread
            for thread in (
                self.discovery_thread,
                self.monitor_thread,
                self.arp_thread,
                self.oui_thread,
            )
            if thread is not None and thread.isRunning()
        ]
        for thread in threads:
            thread.requestInterruption()
            thread.quit()

        deadline = monotonic() + 4.0
        for thread in threads:
            remaining_ms = max(0, int((deadline - monotonic()) * 1000))
            if remaining_ms:
                thread.wait(remaining_ms)
        for thread in threads:
            if thread.isRunning():
                thread.terminate()
                thread.wait(1000)

    def closeEvent(self, event) -> None:
        self.shutdown_workers()
        super().closeEvent(event)


def _port_key(value: str) -> str:
    return port_key(value)


def _alias(value: str) -> str:
    normalized_mac = normalize_mac(value)
    if normalized_mac and len(normalized_mac) == 17:
        return normalized_mac.upper()
    return value.strip().split(".")[0].lower()


def _match_alias(value: str, aliases: set[str]) -> bool:
    alias = _alias(value)
    return bool(alias and alias in aliases)

from __future__ import annotations

from pathlib import Path
from time import monotonic

from PySide6.QtCore import QSize, QThread, QTimer, Qt
from PySide6.QtGui import QAction, QIcon
from PySide6.QtWidgets import (
    QCheckBox,
    QFileDialog,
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

from lantopo.arp_discovery import apply_arp_to_topology, infer_default_networks
from lantopo.assets import ensure_asset_dirs
from lantopo.branding import APP_NAME, app_logo_path
from lantopo.credentials import CredentialLoadReport, CredentialProtectionError
from lantopo.exporters import export_scene_png, export_scene_svg, export_topology_xlsx
from lantopo.layout import auto_layout
from lantopo.link_style import SPEED_STYLES
from lantopo.monitoring import CounterSample
from lantopo.models import Link, Node, Topology
from lantopo.oui import normalize_mac, vendor_for_mac
from lantopo.ports import port_key
from lantopo.project_io import load_project, save_project
from lantopo.snmp_discovery import (
    SnmpConfig,
    build_lldp_links,
    build_mac_endpoint_nodes,
    normalize_topology_snmp_text,
    prune_conflicting_discovery_links,
    prune_mac_table_links,
    reconcile_discovery_nodes,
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
        self.view.on_node_edit = self.edit_node
        self.view.on_node_delete = self.delete_node

        self.node_list = QListWidget()
        self.link_list = QListWidget()
        self.search = QLineEdit()
        self.show_network = QCheckBox("Equipements reseau")
        self.show_terminals = QCheckBox("Terminaux")
        self.show_unknown = QCheckBox("Non classes")
        self.status = QLabel("Pret")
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
        self.statusBar().addWidget(self.status, 1)
        self.statusBar().addPermanentWidget(self.progress)
        self.apply_filters()
        self.refresh_lists()

    def _build_actions(self) -> None:
        toolbar = QToolBar("Outils")
        toolbar.setMovable(False)
        toolbar.setIconSize(QSize(22, 22))
        self.addToolBar(toolbar)

        new_action = QAction("Nouveau", self)
        open_action = QAction("Ouvrir", self)
        save_action = QAction("Sauver", self)
        save_as_action = QAction("Sauver sous", self)
        add_node_action = QAction("Ajouter switch", self)
        add_link_action = QAction("Ajouter lien", self)
        discovery_action = QAction("Decouverte SNMP", self)
        refresh_action = QAction("Refresh SNMP", self)
        monitoring_action = QAction("Monitoring", self)
        optimize_action = QAction("Optimiser layout", self)
        cleanup_action = QAction("Nettoyer liens MAC", self)
        arp_scan_action = QAction("Scan ARP IP", self)
        classify_unknown_action = QAction("Classer non classes", self)
        settings_action = QAction("Parametres", self)
        update_oui_action = QAction("Maj OUI IEEE", self)
        export_png_action = QAction("Export PNG", self)
        export_svg_action = QAction("Export SVG", self)
        export_xlsx_action = QAction("Export Excel", self)

        new_action.triggered.connect(self.new_project)
        open_action.triggered.connect(self.open_project)
        save_action.triggered.connect(self.save_project)
        save_as_action.triggered.connect(self.save_project_as)
        add_node_action.triggered.connect(self.add_node)
        add_link_action.triggered.connect(self.add_link)
        discovery_action.triggered.connect(self.run_discovery)
        refresh_action.triggered.connect(self.refresh_snmp)
        monitoring_action.triggered.connect(self.toggle_monitoring)
        optimize_action.triggered.connect(self.optimize_layout)
        cleanup_action.triggered.connect(self.cleanup_mac_links)
        arp_scan_action.triggered.connect(self.scan_arp_ips)
        classify_unknown_action.triggered.connect(self.classify_unknown_nodes)
        settings_action.triggered.connect(self.open_settings)
        update_oui_action.triggered.connect(self.update_oui_database)
        export_png_action.triggered.connect(self.export_png)
        export_svg_action.triggered.connect(self.export_svg)
        export_xlsx_action.triggered.connect(self.export_xlsx)

        title = QLabel(APP_NAME)
        title.setObjectName("appTitle")
        logo_path = app_logo_path()
        if logo_path.exists():
            logo = QLabel()
            logo.setPixmap(QIcon(str(logo_path)).pixmap(28, 28))
            toolbar.addWidget(logo)
        toolbar.addWidget(title)
        toolbar.addSeparator()

        toolbar.addWidget(self.build_toolbar_menu_button(
            "Fichier",
            [new_action, open_action, save_action, save_as_action],
            "Ouvrir les actions de fichier.",
        ))
        toolbar.addWidget(self.build_toolbar_menu_button(
            "Topologie",
            [
                add_node_action,
                add_link_action,
                discovery_action,
                refresh_action,
                monitoring_action,
                optimize_action,
                cleanup_action,
                arp_scan_action,
                classify_unknown_action,
            ],
            "Ouvrir les actions de topologie et de decouverte.",
        ))
        toolbar.addWidget(self.build_toolbar_menu_button(
            "Export",
            [export_png_action, export_svg_action, export_xlsx_action],
            "Ouvrir les exports disponibles.",
        ))
        toolbar.addWidget(self.build_toolbar_menu_button(
            "Parametres",
            [settings_action, update_oui_action],
            "Ouvrir les reglages et mises a jour.",
        ))

        file_menu = self.menuBar().addMenu("Fichier")
        file_menu.addActions([new_action, open_action, save_action, save_as_action])
        export_menu = self.menuBar().addMenu("Export")
        export_menu.addActions([export_png_action, export_svg_action, export_xlsx_action])
        topology_menu = self.menuBar().addMenu("Topologie")
        topology_menu.addActions([
            add_node_action,
            add_link_action,
            discovery_action,
            refresh_action,
            monitoring_action,
            optimize_action,
            cleanup_action,
            arp_scan_action,
            classify_unknown_action,
        ])
        settings_menu = self.menuBar().addMenu("Parametres")
        settings_menu.addAction(settings_action)
        settings_menu.addAction(update_oui_action)
        self.menuBar().setVisible(False)
        descriptions = {
            new_action: "Créer une nouvelle topologie vide.",
            open_action: "Ouvrir un fichier de topologie JSON.",
            save_action: "Sauvegarder le projet courant.",
            add_node_action: "Ajouter un équipement manuellement.",
            add_link_action: "Ajouter une liaison manuellement.",
            discovery_action: "Scanner les équipements via SNMP.",
            refresh_action: "Mettre à jour les infos SNMP sans replacer la carte.",
            monitoring_action: "Activer ou arrêter le monitoring des liens.",
            optimize_action: "Réorganiser uniquement les nœuds visibles.",
            cleanup_action: "Supprimer les faux liens déduits de tables MAC uplink.",
            arp_scan_action: "Scanner le réseau en ARP pour associer des IP aux MAC des terminaux.",
            classify_unknown_action: "Attribuer une catégorie aux nœuds non classés.",
            settings_action: "Modifier les timeouts, threads et paramètres SNMP par défaut.",
            update_oui_action: "Telecharger la liste officielle IEEE et mettre a jour la base OUI locale.",
            export_png_action: "Exporter la topologie en image PNG.",
            export_svg_action: "Exporter la topologie en SVG.",
            export_xlsx_action: "Exporter les donnees SNMP et terminaux dans un fichier Excel.",
        }
        for action, description in descriptions.items():
            action.setToolTip(description)
            action.setStatusTip(description)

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
        title = QLabel("Topologie")
        title.setStyleSheet("font-size: 18pt; font-weight: 700;")
        layout.addWidget(title)
        self.search.setPlaceholderText("Rechercher MAC, OUI, IP, nom...")
        self.search.returnPressed.connect(self.run_search)
        layout.addWidget(self.search)
        layout.addWidget(QLabel("Equipements"))
        self.show_network.setChecked(True)
        self.show_terminals.setChecked(False)
        self.show_unknown.setChecked(False)
        self.show_network.toggled.connect(self.apply_filters)
        self.show_terminals.toggled.connect(self.apply_filters)
        self.show_unknown.toggled.connect(self.apply_filters)
        layout.addWidget(self.show_network)
        layout.addWidget(self.show_terminals)
        layout.addWidget(self.show_unknown)
        layout.addWidget(self.node_list, 1)
        layout.addWidget(QLabel("Liens"))
        layout.addWidget(self.link_list, 1)
        layout.addWidget(QLabel("Legende vitesses"))
        for _key, label, color in SPEED_STYLES:
            legend = QLabel(f"<span style='color:{color}; font-size:18px;'>━━</span> {label}")
            legend.setTextFormat(Qt.RichText)
            layout.addWidget(legend)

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
        self.set_status("Nouvelle topologie")

    def open_project(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Ouvrir", "", "NetTopo JSON (*.json)")
        if not path:
            return
        try:
            topology = load_project(path)
        except (OSError, ValueError) as error:
            QMessageBox.critical(self, "Ouverture impossible", str(error))
            return
        self.project_path = Path(path)
        self.topology = topology
        reconcile_discovery_nodes(self.topology)
        self.load_topology_settings()
        self.last_snmp_config = self.config_from_topology()
        self.scene.set_topology(self.topology)
        self.refresh_lists()
        self.set_status(f"Projet ouvert: {self.project_path.name}")
        report = getattr(self.topology, "_credential_load_report", CredentialLoadReport())
        if report.unavailable_fields:
            QMessageBox.warning(
                self,
                "Identifiants SNMP indisponibles",
                f"{report.unavailable_fields} identifiant(s) SNMP ne peuvent pas etre "
                "dechiffres avec ce compte Windows. Renseignez-les a nouveau avant le "
                "prochain scan ou monitoring.",
            )
        elif report.legacy_plaintext_fields:
            QMessageBox.information(
                self,
                "Protection des identifiants SNMP",
                f"Ce projet contient {report.legacy_plaintext_fields} identifiant(s) SNMP "
                "herite(s) en clair. Enregistrez le projet pour les proteger automatiquement.",
            )

    def save_project(self) -> None:
        if self.project_path is None:
            self.save_project_as()
            return
        self.store_topology_settings()
        if not self._write_project(self.project_path):
            return
        self.set_status(f"Projet sauve: {self.project_path.name}")

    def save_project_as(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Sauver sous", "", "NetTopo JSON (*.json)")
        if not path:
            return
        project_path = Path(path)
        if project_path.suffix.lower() != ".json":
            project_path = project_path.with_suffix(".json")
        self.store_topology_settings()
        if not self._write_project(project_path):
            return
        self.project_path = project_path
        self.set_status(f"Projet sauve: {self.project_path.name}")

    def _write_project(self, path: Path) -> bool:
        try:
            save_project(path, self.topology)
        except (CredentialProtectionError, OSError, ValueError) as error:
            QMessageBox.critical(self, "Enregistrement impossible", str(error))
            return False
        return True

    def add_node(self, node: Node | None = None) -> None:
        dialog = NodeDialog(node, self)
        if dialog.exec():
            item = dialog.get_node()
            if item not in self.topology.nodes:
                selected_pos = self.view.mapToScene(self.view.viewport().rect().center())
                item.x = selected_pos.x()
                item.y = selected_pos.y()
                self.topology.nodes.append(item)
            self.scene.refresh()
            self.refresh_lists()
            self.set_status(f"Switch ajoute: {item.name}")

    def edit_selected_node(self) -> None:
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

    def delete_node(self, node: Node) -> None:
        self.topology.remove_node(node.id)
        self.scene.refresh()
        self.refresh_lists()
        self.set_status(f"Switch supprime: {node.name}")

    def add_link(self, link: Link | None = None) -> None:
        if len(self.topology.nodes) < 2:
            QMessageBox.information(self, "Lien", "Il faut au moins deux equipements.")
            return
        dialog = LinkDialog(self.topology, link, self)
        if dialog.exec():
            item = dialog.get_link()
            if item not in self.topology.links:
                self.topology.links.append(item)
            self.scene.refresh()
            self.refresh_lists()
            self.set_status("Lien mis a jour")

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
        self.set_status("Lien supprime")

    def run_discovery(self) -> None:
        dialog = DiscoveryDialog(self, self.snmp_settings)
        if not dialog.exec():
            return
        config_values = dialog.get_config()
        config_values["max_concurrency"] = int(self.snmp_settings.get("max_concurrency", 16))
        config = SnmpConfig(**config_values)
        self.update_settings_from_config(config)
        self.last_snmp_config = config
        self.start_discovery(config, do_layout=True)

    def refresh_snmp(self) -> None:
        configs = self.discovery_configs_from_topology()
        if not configs:
            self.run_discovery()
            return
        self.start_discovery(configs, do_layout=False)

    def start_discovery(self, config: SnmpConfig | list[SnmpConfig], do_layout: bool) -> None:
        if self.discovery_thread and self.discovery_thread.isRunning():
            self.set_status("Decouverte deja en cours...")
            return
        self.discovery_do_layout = do_layout
        configs = config if isinstance(config, list) else [config]
        target_count = sum(len(item.targets) for item in configs)
        profile_count = len(configs)
        profile_text = f" / {profile_count} profil(s)" if profile_count > 1 else ""
        self.set_status(f"Decouverte en cours sur {target_count} cible(s){profile_text}...")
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
        self.set_status(f"Refresh SNMP: {completed}/{total} - {target}")

    def discovery_finished(self, nodes: list[Node], errors: list[str]) -> None:
        self.progress.setVisible(False)
        self.progress.resetFormat()
        self.perform_discovery_results(nodes, errors, self.discovery_do_layout)

    def perform_discovery_results(self, nodes: list[Node], errors: list[str], do_layout: bool) -> None:
        added = 0
        updated = 0
        refreshed_ids: set[str] = set()
        merged_duplicates = reconcile_discovery_nodes(self.topology)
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
        for index, node in enumerate(nodes):
            discovered_mac = node_mac_address(node).upper()
            existing = (
                existing_by_ip.get(node.ip)
                or existing_by_mac.get(discovered_mac, None)
                or existing_by_name.get(_alias(node.name))
            )
            if existing:
                existing.name = node.name or existing.name
                existing.model = node.model or existing.model
                existing.location = node.location or existing.location
                existing.role = node.role or existing.role
                existing.ip = node.ip or existing.ip
                existing.metadata.update(node.metadata)
                existing.metadata.pop("source", None)
                refreshed_ids.add(existing.id)
                updated += 1
                continue
            node.x = 160 + (index % 5) * 210
            node.y = 160 + (index // 5) * 170
            self.topology.nodes.append(node)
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
        node_count_before_links = len(self.topology.nodes)
        changed_links = self.detect_changed_auto_links(refreshed_ids) if not do_layout else []
        removed_stale_links = self.prune_stale_auto_links(refreshed_ids) if not do_layout else 0
        removed_conflicting_links = prune_conflicting_discovery_links(self.topology)
        lldp_links = build_lldp_links(self.topology)
        self.topology.links.extend(lldp_links)
        merged_duplicates += reconcile_discovery_nodes(self.topology)
        removed_conflicting_links += prune_conflicting_discovery_links(self.topology)
        removed_mac_links = prune_mac_table_links(self.topology)
        cleaned_links = removed_mac_links + removed_conflicting_links + removed_stale_links
        mac_links = build_mac_endpoint_nodes(self.topology)
        added_link_reports = self.describe_added_links(lldp_links + mac_links) if not do_layout else []
        unresolved_added = max(0, len(self.topology.nodes) - node_count_before_links)
        self.topology.links.extend(mac_links)
        if do_layout:
            auto_layout(self.topology)
        self.scene.refresh()
        self.refresh_lists()
        if do_layout:
            self.fit_topology()
        message = (
            f"{added} equipement(s) ajoute(s), {updated} mis a jour, "
            f"{neighbor_count} voisin(s) LLDP/CDP lu(s), "
            f"{len(lldp_links) + len(mac_links)} lien(s) cree(s)."
        )
        if unresolved_added:
            message += f" {unresolved_added} voisin(s) non resolu(s) ajoute(s)."
        if cleaned_links:
            message += f" {cleaned_links} lien(s) auto nettoye(s)."
        if merged_duplicates:
            message += f" {merged_duplicates} doublon(s) fusionne(s)."
        if changed_links:
            message += f" {len(changed_links)} lien(s) a verifier."
        if added_link_reports:
            message += f" {len(added_link_reports)} ajout(s) detecte(s)."
        if errors:
            message += f" {len(errors)} erreur(s)."
            QMessageBox.information(self, "Decouverte terminee", message + "\n\n" + "\n".join(errors[:12]))
        if changed_links or added_link_reports:
            self.show_change_report(changed_links, added_link_reports)
        elif not errors and neighbor_count == 0 and nodes:
            QMessageBox.information(
                self,
                "Decouverte terminee",
                message
                + "\n\nAucun voisin LLDP/CDP n'a ete remonte par SNMP. "
                + "Verifie que LLDP ou CDP est active sur les switchs et visible dans la vue SNMP utilisee.",
            )
        self.set_status(message)

    def show_change_report(self, changed_links: list[dict[str, str]], added_links: list[dict[str, str]]) -> None:
        rows = added_links + changed_links
        ChangeReportDialog("Rapport Refresh SNMP", rows, self).exec()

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
                    "Nouveau lien detecte au refresh SNMP",
                )
            )
        return reports

    def detect_changed_auto_links(self, refreshed_node_ids: set[str]) -> list[dict[str, str]]:
        changed: list[dict[str, str]] = []
        for link in self.topology.links:
            if link.source not in refreshed_node_ids:
                continue
            source = self.topology.node_by_id(link.source)
            target = self.topology.node_by_id(link.target)
            if not source or not target:
                continue
            if link.protocol in {"lldp", "cdp"}:
                reason = self.lldp_link_change_reason(source, target, link)
            elif link.protocol == "mac-table":
                reason = self.mac_link_change_reason(source, target, link)
            else:
                continue
            if reason:
                event_type, message, new_port = reason
                link.metadata["snmp_stale_reason"] = message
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
                link.metadata.pop("snmp_stale_reason", None)
        return changed

    def prune_stale_auto_links(self, refreshed_node_ids: set[str]) -> int:
        before = len(self.topology.links)
        self.topology.links = [
            link for link in self.topology.links
            if link.protocol not in {"lldp", "cdp", "mac-table"}
            or link.source not in refreshed_node_ids
            or not link.metadata.get("snmp_stale_reason")
        ]
        return before - len(self.topology.links)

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
                return ("DEPLACEMENT", "Voisin retrouve sur un autre port", ports)
            return ("ABSENT", "Le port local n'apparait plus dans LLDP/CDP", "")
        for item in same_port:
            remote_values = {
                str(item.get("remote_port", "")),
                str(item.get("remote_name", "")),
                str(item.get("remote_ip", "")),
                str(item.get("remote_chassis_id", "")),
            }
            if link.target_port:
                remote_values.add(link.target_port)
            if any(_match_alias(value, target_aliases) for value in remote_values):
                speed = str(item.get("speed", ""))
                if speed:
                    link.speed = speed
                return None
        if matching_elsewhere:
            ports = ", ".join(str(item.get("local_port", "?")) for item in matching_elsewhere)
            return ("DEPLACEMENT", "Voisin retrouve sur un autre port", ports)
        visible = ", ".join(
            str(item.get("remote_name") or item.get("remote_chassis_id") or item.get("remote_port") or "?")
            for item in same_port
        )
        return ("CHANGEMENT", f"Voisin different sur ce port: {visible}", "")

    def mac_link_change_reason(self, source: Node, target: Node, link: Link) -> tuple[str, str, str] | None:
        target_mac = node_mac_address(target) or normalize_mac(link.target_port)
        if not target_mac:
            return None
        mac_table = source.metadata.get("mac_table", [])
        if not isinstance(mac_table, list):
            return ("ABSENT", "Table MAC absente au refresh", "")
        rows = [
            row for row in mac_table
            if isinstance(row, dict) and normalize_mac(str(row.get("mac", ""))).upper() == target_mac.upper()
        ]
        if not rows:
            return ("ABSENT", f"MAC {target_mac} absente de la table MAC", "")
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
        ports = ", ".join(str(row.get("port", "?")) for row in rows)
        return ("DEPLACEMENT", f"MAC {target_mac} vue sur un autre port", ports)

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
            "type": event_type,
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
            str(node.metadata.get("remote_port", "")),
            str(node.metadata.get("lldp_placeholder_key", "")),
        }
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
            "ip": node.ip or "",
            "mac": mac or "",
            "oui": oui or "",
        }

    def cleanup_mac_links(self) -> None:
        removed = prune_mac_table_links(self.topology)
        self.scene.refresh()
        self.refresh_lists()
        self.set_status(f"{removed} lien(s) MAC nettoye(s)")

    def scan_arp_ips(self) -> None:
        if self.arp_thread and self.arp_thread.isRunning():
            self.set_status("Scan ARP deja en cours...")
            return
        defaults = "\n".join(infer_default_networks(self.topology))
        networks_raw, ok = QInputDialog.getMultiLineText(
            self,
            "Scan ARP IP",
            "Reseaux ou IP a scanner, un par ligne:",
            defaults,
        )
        if not ok:
            return
        networks = [line.strip() for line in networks_raw.replace(",", "\n").splitlines() if line.strip()]
        if not networks:
            QMessageBox.information(self, "Scan ARP IP", "Aucun reseau a scanner.")
            return
        timeout_ms = int(float(self.snmp_settings.get("timeout", 1.5)) * 1000)
        max_workers = int(self.snmp_settings.get("max_concurrency", 16))
        self.set_status(f"Scan ARP en cours sur {len(networks)} cible(s)...")
        self.progress.setRange(0, 0)
        self.progress.setVisible(True)
        self.arp_thread = QThread(self)
        self.arp_worker = ArpScanWorker(networks, timeout_ms=timeout_ms, max_workers=max_workers)
        self.arp_worker.moveToThread(self.arp_thread)
        self.arp_thread.started.connect(self.arp_worker.run)
        self.arp_worker.finished.connect(self.arp_scan_finished)
        self.arp_worker.finished.connect(self.arp_thread.quit)
        self.arp_worker.finished.connect(self.arp_worker.deleteLater)
        self.arp_thread.finished.connect(self.arp_thread.deleteLater)
        self.arp_thread.finished.connect(lambda: setattr(self, "arp_thread", None))
        self.arp_thread.start()

    def arp_scan_finished(self, arp_table: dict[str, str], errors: list[str]) -> None:
        self.progress.setVisible(False)
        updated = apply_arp_to_topology(self.topology, arp_table)
        self.scene.refresh()
        self.refresh_lists()
        message = f"Scan ARP termine: {len(arp_table)} entree(s), {updated} IP ajoutee(s)."
        if errors:
            message += f" {len(errors)} avertissement(s)."
            QMessageBox.information(self, "Scan ARP IP", message + "\n\n" + "\n".join(errors[:12]))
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
            self.set_status("Monitoring arrete")
            return
        configs = self.discovery_configs_from_topology()
        if not configs:
            QMessageBox.information(
                self,
                "Monitoring",
                "Aucun switch avec IP dans la topologie. Ajoute une IP ou lance une decouverte SNMP.",
            )
            return
        self.monitor_samples.clear()
        self.poll_monitoring()
        self.monitor_timer.start()
        self.set_status(f"Monitoring actif - refresh {self.snmp_settings['monitor_interval']}s")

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
            self.set_status(f"Monitoring: {len(errors)} erreur(s), {len(rates)} lien(s) mis a jour")

    def optimize_layout(self) -> None:
        self.optimize_visible_layout()
        self.scene.refresh()
        self.refresh_lists()
        self.fit_topology()
        self.set_status("Layout optimise")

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
            ],
        )
        auto_layout(sub_topology)

    def export_png(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Exporter PNG", "", "PNG (*.png)")
        if not path:
            return
        export_scene_png(self.scene, Path(path).with_suffix(".png"))
        self.set_status("Export PNG termine")

    def export_svg(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Exporter SVG", "", "SVG (*.svg)")
        if not path:
            return
        export_scene_svg(self.scene, Path(path).with_suffix(".svg"))
        self.set_status("Export SVG termine")

    def export_xlsx(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Exporter Excel", "", "Excel (*.xlsx)")
        if not path:
            return
        export_topology_xlsx(self.topology, Path(path).with_suffix(".xlsx"))
        self.set_status("Export Excel termine")

    def refresh_lists(self) -> None:
        nodes_by_id = {node.id: node for node in self.topology.nodes}
        self.node_list.clear()
        for node in self.topology.nodes:
            if not self.node_matches_filters(node):
                continue
            label = f"{node.name} - {node.ip}" if node.ip else node.name
            self.node_list.addItem(label)
            self.node_list.item(self.node_list.count() - 1).setData(Qt.UserRole, node.id)

        self.link_list.clear()
        for link in self.topology.links:
            source = nodes_by_id.get(link.source)
            target = nodes_by_id.get(link.target)
            if not source or not target:
                continue
            if not self.node_matches_filters(source) or not self.node_matches_filters(target):
                continue
            speed = f" [{link.speed}]" if link.speed else ""
            label = f"{source.name}:{link.source_port or '?'} -> {target.name}:{link.target_port or '?'}{speed}"
            self.link_list.addItem(label)
            self.link_list.item(self.link_list.count() - 1).setData(Qt.UserRole, link.id)

    def fit_topology(self) -> None:
        rect = self.scene.visible_items_bounding_rect()
        if rect.isEmpty():
            return
        self.view.fitInView(rect.adjusted(-160, -160, 160, 160), Qt.KeepAspectRatio)

    def apply_filters(self) -> None:
        self.scene.set_filters(
            self.show_network.isChecked(),
            self.show_terminals.isChecked(),
            self.show_unknown.isChecked(),
        )
        self.refresh_lists()

    def node_matches_filters(self, node: Node) -> bool:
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
        TerminalCanvasDialog(self.topology, node, self).exec()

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
                self.set_status(f"Trouve: {node.name}")
                return
        for terminal in self.topology.nodes:
            if node_device_class(terminal) != "terminal" or not self.node_matches_query(terminal, query):
                continue
            switch = self.find_parent_switch(terminal)
            if switch:
                dialog = TerminalCanvasDialog(self.topology, switch, self, initial_query=query, blink_node_id=terminal.id)
                dialog.exec()
                self.set_status(f"Terminal trouve sur {switch.name}")
                return
        self.set_status("Aucun resultat")

    def node_matches_query(self, node: Node, query: str) -> bool:
        mac = node_mac_address(node)
        vendor = str(node.metadata.get("oui_vendor", ""))
        haystack = " ".join([node.name, node.ip, node.model, mac, vendor]).lower()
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
        self.set_status("Parametres mis a jour")

    def update_oui_database(self) -> None:
        if self.oui_thread and self.oui_thread.isRunning():
            self.set_status("Mise a jour OUI deja en cours...")
            return
        self.set_status("Mise a jour de la base OUI IEEE...")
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
            QMessageBox.warning(self, "Mise a jour OUI", f"Impossible de mettre a jour la base OUI.\n\n{error}")
            self.set_status("Erreur mise a jour OUI")
            return
        self.refresh_node_oui_vendors()
        self.scene.refresh()
        self.refresh_lists()
        self.set_status(f"Base OUI mise a jour: {count} entree(s)")
        QMessageBox.information(
            self,
            "Mise a jour OUI",
            f"Base OUI locale mise a jour avec {count} entree(s).\n\n{path}",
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
        for node in self.topology.nodes:
            if node_device_class(node) != "network" or not node.ip or node.ip in seen_targets:
                continue
            seen_targets.add(node.ip)
            profile = node.metadata.get("snmp_profile", {})
            if not isinstance(profile, dict):
                profile = {}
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
            "max_concurrency": config.max_concurrency,
        })
        self.store_topology_settings()

    def current_node(self) -> Node | None:
        selected = self.node_list.currentItem()
        if selected:
            return self.topology.node_by_id(selected.data(Qt.UserRole))
        for item in self.scene.selectedItems():
            if isinstance(item, NodeItem):
                return item.node
        return None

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

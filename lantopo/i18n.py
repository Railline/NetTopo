from __future__ import annotations

from PySide6.QtCore import QLocale, QSettings

from lantopo.branding import USER_DATA_DIR


SUPPORTED_LANGUAGES = ("fr", "en")
_SETTINGS_PATH = USER_DATA_DIR / "settings.ini"


_ENGLISH = {
    "Prêt": "Ready",
    "Outils": "Tools",
    "Projet": "Project",
    "Topologie": "Topology",
    "Découverte": "Discovery",
    "Exporter": "Export",
    "Préférences": "Preferences",
    "Langue": "Language",
    "Équipements": "Devices",
    "Équipements réseau": "Network devices",
    "Terminaux": "Endpoints",
    "Non classés": "Unclassified",
    "Liaisons": "Links",
    "Légende des vitesses": "Speed legend",
    "Rechercher par MAC, OUI, IP ou nom...": "Search by MAC, OUI, IP, or name...",
    "Nouveau projet": "New project",
    "Ouvrir un projet...": "Open project...",
    "Enregistrer": "Save",
    "Enregistrer sous...": "Save as...",
    "Ajouter un équipement...": "Add device...",
    "Ajouter une liaison...": "Add link...",
    "Découvrir via SNMP...": "Discover with SNMP...",
    "Actualiser les données SNMP": "Refresh SNMP data",
    "Démarrer la surveillance": "Start monitoring",
    "Arrêter la surveillance": "Stop monitoring",
    "Réorganiser la vue": "Reorganize view",
    "Nettoyer les liaisons MAC": "Clean up MAC links",
    "Rechercher les IP par ARP...": "Find IP addresses with ARP...",
    "Classer les équipements...": "Classify devices...",
    "Réglages SNMP...": "SNMP settings...",
    "Mettre à jour la base OUI": "Update OUI database",
    "Exporter en PNG...": "Export as PNG...",
    "Exporter en SVG...": "Export as SVG...",
    "Exporter vers Excel...": "Export to Excel...",
    "Créer une nouvelle topologie vide.": "Create a new empty topology.",
    "Ouvrir un projet de topologie JSON.": "Open a JSON topology project.",
    "Enregistrer le projet courant.": "Save the current project.",
    "Enregistrer une copie du projet courant.": "Save a copy of the current project.",
    "Ajouter manuellement un équipement réseau ou terminal.": "Manually add a network device or endpoint.",
    "Ajouter manuellement une liaison entre deux équipements.": "Manually add a link between two devices.",
    "Découvrir des équipements et leurs voisins par SNMP.": "Discover devices and their neighbors through SNMP.",
    "Actualiser les informations SNMP sans déplacer les nœuds.": "Refresh SNMP information without moving nodes.",
    "Démarrer ou arrêter la surveillance des liaisons.": "Start or stop link monitoring.",
    "Réorganiser uniquement les nœuds actuellement visibles.": "Reorganize only the currently visible nodes.",
    "Supprimer les liaisons erronées déduites des tables MAC.": "Remove incorrect links inferred from MAC tables.",
    "Associer des adresses IP aux MAC des terminaux par ARP.": "Match endpoint MAC addresses with IP addresses through ARP.",
    "Attribuer une catégorie aux équipements non classés.": "Assign a category to unclassified devices.",
    "Modifier les délais, la concurrence et les réglages SNMP par défaut.": "Change timeouts, concurrency, and default SNMP settings.",
    "Télécharger la liste IEEE et actualiser la base OUI locale.": "Download the IEEE list and refresh the local OUI database.",
    "Exporter la topologie dans une image PNG.": "Export the topology to a PNG image.",
    "Exporter la topologie dans un fichier SVG.": "Export the topology to an SVG file.",
    "Exporter les équipements et terminaux dans un classeur Excel.": "Export devices and endpoints to an Excel workbook.",
    "Ouvrir les commandes du projet.": "Open project commands.",
    "Ouvrir les outils d'édition de la topologie.": "Open topology editing tools.",
    "Ouvrir les outils de découverte et de surveillance.": "Open discovery and monitoring tools.",
    "Ouvrir les formats d'export disponibles.": "Open available export formats.",
    "Ouvrir les réglages, la langue et les données locales.": "Open settings, language, and local data tools.",
    "Interface passée en français.": "Interface switched to French.",
    "Interface switched to English.": "Interface switched to English.",
    "Équipement": "Device",
    "Aucune": "None",
    "Parcourir...": "Browse...",
    "Nom": "Name",
    "Modèle": "Model",
    "Numéro de série": "Serial number",
    "Emplacement": "Location",
    "Rôle": "Role",
    "Catégorie": "Category",
    "Icône": "Icon",
    "Notes": "Notes",
    "Choisir une icône": "Choose an icon",
    "Images": "Images",
    "Switch": "Switch",
    "Accès": "Access",
    "Distribution": "Distribution",
    "Cœur de réseau": "Core",
    "Routeur": "Router",
    "Pare-feu": "Firewall",
    "Serveur": "Server",
    "Terminal": "Endpoint",
    "Autre": "Other",
    "Équipement réseau": "Network device",
    "Non classé": "Unclassified",
    "Liaison": "Link",
    "Source": "Source",
    "Port source": "Source port",
    "Destination": "Destination",
    "Port de destination": "Destination port",
    "Vitesse": "Speed",
    "Origine": "Origin",
    "Liaison invalide": "Invalid link",
    "La source et la destination doivent être différentes.": "Source and destination must be different.",
    "Découverte SNMP": "SNMP discovery",
    "Cibles": "Targets",
    "Communauté v2c": "v2c community",
    "Utilisateur v3": "v3 username",
    "Protocole d'authentification v3": "v3 authentication protocol",
    "Mot de passe d'authentification v3": "v3 authentication password",
    "Protocole de confidentialité v3": "v3 privacy protocol",
    "Mot de passe de confidentialité v3": "v3 privacy password",
    "Délai d'attente (s)": "Timeout (s)",
    "Valider": "OK",
    "Annuler": "Cancel",
    "Fermer": "Close",
    "Détails - {name}": "Details - {name}",
    "Informations": "Information",
    "Voisins": "Neighbors",
    "Table MAC": "MAC table",
    "Classe": "Class",
    "MAC du châssis": "Chassis MAC",
    "Port local": "Local port",
    "Port distant": "Remote port",
    "Protocole": "Protocol",
    "Statut": "Status",
    "Classer les équipements non classés": "Classify unclassified devices",
    "Sélectionnez un ou plusieurs équipements, puis attribuez une catégorie.": "Select one or more devices, then assign a category.",
    "Appliquer": "Apply",
    "Réglages SNMP": "SNMP settings",
    "Nombre maximal de tâches simultanées": "Maximum concurrent tasks",
    "Intervalle de surveillance (s)": "Monitoring interval (s)",
    "Rapport d'actualisation SNMP": "SNMP refresh report",
    "{count} changement(s) détecté(s)": "{count} change(s) detected",
    "Enregistrer en TXT...": "Save as TXT...",
    "Enregistrer le rapport": "Save report",
    "Texte": "Text",
    "Type": "Type",
    "IP source": "Source IP",
    "MAC source": "Source MAC",
    "OUI source": "Source OUI",
    "Ancien port": "Previous port",
    "Nouveau port": "New port",
    "Cible": "Target",
    "IP cible": "Target IP",
    "MAC cible": "Target MAC",
    "OUI cible": "Target OUI",
    "Capacité": "Capacity",
    "Raison": "Reason",
    "Voir les données SNMP": "View SNMP data",
    "Voir les terminaux connectés": "View connected endpoints",
    "Modifier l'équipement...": "Edit device...",
    "Supprimer l'équipement": "Delete device",
    "Copier l'adresse IP": "Copy IP address",
    "Copier l'adresse MAC": "Copy MAC address",
    "Copier le modèle": "Copy model",
    "Copier toutes les informations": "Copy all information",
    "Terminaux connectés à {name}": "Endpoints connected to {name}",
    "Port du switch": "Switch port",
    "Topologie": "Topology",
    "Équipements terminaux": "Endpoint devices",
    "Nom du switch": "Switch name",
    "IP du switch": "Switch IP",
    "Port de raccordement": "Connection port",
    "Capacité de la liaison": "Link capacity",
    "Feuille": "Sheet",
    "Nouvelle topologie": "New topology",
    "Ouvrir un projet": "Open project",
    "Enregistrer le projet sous": "Save project as",
    "Ouverture impossible": "Unable to open project",
    "Enregistrement impossible": "Unable to save project",
    "Projet ouvert : {name}": "Project opened: {name}",
    "Projet enregistré : {name}": "Project saved: {name}",
    "Identifiants SNMP indisponibles": "SNMP credentials unavailable",
    "{count} identifiant(s) SNMP ne peuvent pas être déchiffrés avec ce compte Windows. Saisissez-les à nouveau avant la prochaine découverte ou surveillance.": "{count} SNMP credential(s) cannot be decrypted with this Windows account. Enter them again before the next discovery or monitoring operation.",
    "Protection des identifiants SNMP": "SNMP credential protection",
    "Ce projet contient {count} identifiant(s) SNMP hérité(s) en clair. Enregistrez le projet pour les protéger automatiquement.": "This project contains {count} legacy SNMP credential(s) in plain text. Save the project to protect them automatically.",
    "Équipement ajouté : {name}": "Device added: {name}",
    "Équipement supprimé : {name}": "Device deleted: {name}",
    "Il faut au moins deux équipements pour créer une liaison.": "At least two devices are required to create a link.",
    "Liaison mise à jour": "Link updated",
    "Liaison supprimée": "Link deleted",
    "Une découverte SNMP est déjà en cours...": "SNMP discovery is already running...",
    " / {count} profil(s)": " / {count} profile(s)",
    "Découverte SNMP sur {count} cible(s){profiles}...": "SNMP discovery on {count} target(s){profiles}...",
    "SNMP : {completed}/{total} - {target}": "SNMP: {completed}/{total} - {target}",
    "{added} équipement(s) ajouté(s), {updated} actualisé(s), {neighbors} voisin(s) LLDP/CDP lu(s), {links} liaison(s) créée(s).": "{added} device(s) added, {updated} refreshed, {neighbors} LLDP/CDP neighbor(s) read, {links} link(s) created.",
    " {count} voisin(s) non résolu(s) ajouté(s).": " {count} unresolved neighbor(s) added.",
    " {count} liaison(s) automatique(s) nettoyée(s).": " {count} automatic link(s) cleaned up.",
    " {count} doublon(s) fusionné(s).": " {count} duplicate(s) merged.",
    " {count} liaison(s) à vérifier.": " {count} link(s) to review.",
    " {count} ajout(s) détecté(s).": " {count} addition(s) detected.",
    " {count} erreur(s).": " {count} error(s).",
    "Découverte terminée": "Discovery complete",
    "Aucun voisin LLDP/CDP n'a été remonté par SNMP. Vérifiez que LLDP ou CDP est actif sur les switchs et visible dans la vue SNMP utilisée.": "No LLDP/CDP neighbor was returned through SNMP. Check that LLDP or CDP is enabled on the switches and visible in the selected SNMP view.",
    "AJOUT": "ADDED",
    "ABSENT": "MISSING",
    "DÉPLACEMENT": "MOVED",
    "CHANGEMENT": "CHANGED",
    "Nouvelle liaison détectée lors de l'actualisation SNMP": "New link detected during SNMP refresh",
    "Voisin retrouvé sur un autre port": "Neighbor found on another port",
    "Le port local n'apparaît plus dans LLDP/CDP": "The local port no longer appears in LLDP/CDP",
    "Voisin différent sur ce port : {value}": "Different neighbor on this port: {value}",
    "Table MAC absente lors de l'actualisation": "MAC table missing during refresh",
    "MAC {mac} absente de la table MAC": "MAC {mac} is missing from the MAC table",
    "MAC {mac} vue sur un autre port": "MAC {mac} seen on another port",
    "{count} liaison(s) MAC nettoyée(s)": "{count} MAC link(s) cleaned up",
    "Une recherche ARP est déjà en cours...": "An ARP lookup is already running...",
    "Recherche d'adresses IP par ARP": "Find IP addresses with ARP",
    "Réseaux ou IP à analyser, un par ligne :": "Networks or IP addresses to scan, one per line:",
    "Aucun réseau à analyser.": "No network to scan.",
    "Recherche ARP sur {count} cible(s)...": "ARP lookup on {count} target(s)...",
    "Recherche ARP terminée : {entries} entrée(s), {updated} IP ajoutée(s).": "ARP lookup complete: {entries} entry/entries, {updated} IP address(es) added.",
    " {count} avertissement(s).": " {count} warning(s).",
    "Surveillance arrêtée": "Monitoring stopped",
    "Aucun switch avec une IP n'est disponible. Ajoutez une IP ou lancez une découverte SNMP.": "No switch with an IP address is available. Add an IP address or run SNMP discovery.",
    "Surveillance active - actualisation toutes les {seconds} s": "Monitoring active - refresh every {seconds} s",
    "Surveillance : {errors} erreur(s), {links} liaison(s) actualisée(s)": "Monitoring: {errors} error(s), {links} link(s) refreshed",
    "Vue réorganisée": "View reorganized",
    "Export PNG terminé": "PNG export complete",
    "Export SVG terminé": "SVG export complete",
    "Export Excel terminé": "Excel export complete",
    "Trouvé : {name}": "Found: {name}",
    "Terminal trouvé sur {name}": "Endpoint found on {name}",
    "Aucun résultat": "No result",
    "Réglages mis à jour": "Settings updated",
    "Une mise à jour OUI est déjà en cours...": "An OUI update is already running...",
    "Mise à jour de la base OUI IEEE...": "Updating the IEEE OUI database...",
    "Mise à jour OUI": "OUI update",
    "Impossible de mettre à jour la base OUI.\n\n{error}": "Unable to update the OUI database.\n\n{error}",
    "Erreur de mise à jour OUI": "OUI update error",
    "Base OUI mise à jour : {count} entrée(s)": "OUI database updated: {count} entries",
    "Base OUI locale mise à jour avec {count} entrée(s).\n\n{path}": "Local OUI database updated with {count} entries.\n\n{path}",
    "Lecture de la table ARP impossible : {error}": "Unable to read the ARP table: {error}",
    "Cible ARP ignorée '{target}' : {error}": "Ignored ARP target '{target}': {error}",
    "Analyse ARP limitée à {count} adresses. Découpez les grands réseaux en sous-réseaux plus petits.": "ARP scan limited to {count} addresses. Split large networks into smaller subnets.",
    "La dépendance pysnmp n'est pas installée.": "The pysnmp dependency is not installed.",
    "{target} : délai global de découverte dépassé ({seconds:.0f} s)": "{target}: global discovery timeout exceeded ({seconds:.0f}s)",
    "Mise à jour OUI annulée": "OUI update cancelled",
    "La réponse IEEE ne contient aucune entrée OUI exploitable.": "The IEEE response does not contain any usable OUI entry.",
    "Aucun emplacement local accessible pour écrire la base OUI.": "No writable local location is available for the OUI database.",
    "Monitoring interrompu : {error}": "Monitoring interrupted: {error}",
    "Recherche ARP interrompue : {error}": "ARP lookup interrupted: {error}",
    "Découverte interrompue ({targets}) : {error}": "Discovery interrupted ({targets}): {error}",
    "profil sans cible": "profile without a target",
    "La protection DPAPI des identifiants SNMP est disponible uniquement sous Windows.": "DPAPI protection for SNMP credentials is available only on Windows.",
    "Windows n'a pas pu protéger les identifiants SNMP (erreur {error}).": "Windows could not protect the SNMP credentials (error {error}).",
    "Format d'identifiant protégé inconnu.": "Unknown protected credential format.",
    "Identifiant protégé incomplet.": "Incomplete protected credential.",
    "Identifiant protégé invalide.": "Invalid protected credential.",
    "Windows n'a pas pu déchiffrer un identifiant SNMP (erreur {error}).": "Windows could not decrypt an SNMP credential (error {error}).",
}


ROLE_LABELS = {
    "access": "Accès",
    "distribution": "Distribution",
    "core": "Cœur de réseau",
    "router": "Routeur",
    "firewall": "Pare-feu",
    "server": "Serveur",
    "endpoint": "Terminal",
    "other": "Autre",
}

DEVICE_CLASS_LABELS = {
    "network": "Équipement réseau",
    "terminal": "Terminal",
    "unknown": "Non classé",
}


def _settings() -> QSettings:
    return QSettings(str(_SETTINGS_PATH), QSettings.IniFormat)


def _default_language() -> str:
    return "fr" if QLocale.system().name().lower().startswith("fr") else "en"


def load_language() -> str:
    global _current_language
    value = str(_settings().value("ui/language", _default_language())).lower()
    _current_language = value if value in SUPPORTED_LANGUAGES else _default_language()
    return _current_language


def current_language() -> str:
    return _current_language


def set_language(language: str, persist: bool = True) -> None:
    global _current_language
    if language not in SUPPORTED_LANGUAGES:
        raise ValueError(f"Unsupported language: {language}")
    _current_language = language
    if persist:
        settings = _settings()
        settings.setValue("ui/language", language)
        settings.sync()


def tr(text: str, **values: object) -> str:
    translated = _ENGLISH.get(text, text) if _current_language == "en" else text
    return translated.format(**values) if values else translated


def role_label(value: str) -> str:
    return tr(ROLE_LABELS.get(value, value or "Autre"))


def device_class_label(value: str) -> str:
    return tr(DEVICE_CLASS_LABELS.get(value, value or "Non classé"))


_current_language = "fr"
load_language()

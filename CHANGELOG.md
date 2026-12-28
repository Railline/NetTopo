# Changelog

Les changements notables de NetTopo sont documentés dans ce fichier.
Notable changes to NetTopo are documented in this file.

## [0.3.1] - 2026-12-28

### Français

- **Dépannage SNMP :** quand un équipement disparaît du relevé, NetTopo conserve sa fiche et son dernier raccordement connu, même après réouverture du projet. Les pointillés orange indiquent où le chercher.
- **Alertes d’absence :** sélectionnez une ou plusieurs lignes du rapport et cliquez sur **Ignorer la sélection**. L’alerte reste silencieuse jusqu’au retour de l’équipement, puis se déclenche de nouveau en cas de nouvelle absence. Fermer le rapport sans cliquer laisse les alertes actives.
- **Grandes topologies :** la molette fonctionne après la réorganisation, même si la vue d’ensemble descend sous 8 % de zoom.
- **Export SVG :** les nouveaux exports reprennent le fond sombre de la carte. Le texte blanc reste lisible et le cadrage respecte les nœuds éloignés de l’origine. Réexportez les cartes existantes pour en bénéficier.

### English

- **SNMP troubleshooting:** when a device disappears from a scan, NetTopo keeps its details and last known connection, even after you reopen the project. A dashed orange line shows where to look.
- **Missing device alerts:** select one or more report rows and click **Ignore selected**. The alert stays muted until the device returns. If it disappears again, NetTopo alerts you again. Closing the report without clicking keeps alerts active.
- **Large topologies:** the mouse wheel works after automatic layout even when fitting the whole map requires a zoom level below 8%.
- **SVG export:** new exports use the map’s dark background so white text stays readable. Nodes far from the origin now appear in the correct position. Export existing maps again to apply the fix.

## [0.3.0] - 2026-12-08

### Français

- **Lire la carte :** filtrez par VLAN, affichez les trunks et choisissez les couleurs des liaisons par vitesse ou par VLAN lorsque le switch fournit ces données.
- **Organiser et modifier :** la réorganisation adapte la disposition aux branches du réseau. La sélection est partagée entre la liste et la carte ; changez le type de plusieurs équipements en une fois. La suppression indique combien de liaisons seront retirées.
- **Découvrir et actualiser :** modifiez la connexion SNMP d’un switch depuis son menu contextuel. NetTopo retente la synchronisation SNMPv3 après une erreur de fenêtre temporelle, sans désactiver la protection anti-rejeu.
- **Éviter les fausses absences :** si LLDP est inaccessible, NetTopo peut s’appuyer sur les tables MAC BRIDGE/Q-BRIDGE pour les liaisons non ambiguës. Une table vide ou incomplète ne confirme pas une absence ; une MAC doit manquer lors de deux lectures exploitables.
- **Inventorier et partager :** les caches peuvent fournir plusieurs IP pour une même MAC. Un export JSON portable non chiffré est disponible pour transférer un projet. **Cet export contient les identifiants en clair : utilisez un canal privé, jamais une issue GitHub.**
- Des guides de contribution et des formulaires de bug et d’amélioration sont disponibles en français et en anglais.

### English

- **Read the map:** filter by VLAN, highlight trunks and color links by speed or VLAN when the switch exposes the relevant data.
- **Organize and edit:** layout adapts to network branches. The list and canvas share a selection; change the type of several devices at once. Deletion shows how many links will be removed.
- **Discover and refresh:** edit an individual switch’s SNMP connection from its context menu. NetTopo retries SNMPv3 synchronization after a time-window error without disabling replay protection.
- **Avoid false absences:** when LLDP is unavailable, NetTopo can use BRIDGE/Q-BRIDGE forwarding tables to infer unambiguous links. An empty or incomplete table cannot confirm absence; a MAC must be missing from two usable reads.
- **Inventory and handoff:** cached records can supply multiple IPs for one MAC. An optional portable, unencrypted JSON export is available for project handoff. **This export contains plaintext credentials: use a private channel, never a GitHub issue.**
- Contribution guides and bug and feature request forms are available in both English and French.

## [0.2.6] - 2026-08-25

### Français

- conversion des identifiants de port LLDP/CDP binaires en adresses MAC lisibles ;
- nettoyage automatique des anciens libellés binaires lors de l'ouverture d'une
  topologie existante ;
- utilisation de ces MAC pour enrichir et rapprocher les voisins avec la table
  d'adresses du switch.

### English

- converts binary LLDP/CDP port identifiers into readable MAC addresses;
- automatically cleans legacy binary labels when an existing topology is opened;
- uses these MAC addresses to enrich and match neighbors against the switch MAC
  address table.

## [0.2.5] - 2026-08-25

### Français

- validation des champs de sécurité SNMPv3 avant de démarrer une découverte ;
- ajout d'une option temporaire d'affichage des mots de passe dans les fenêtres
  de découverte et de réglages afin de repérer les caractères parasites ;
- remplacement des erreurs SNMP vides ou techniques par des diagnostics lisibles
  pour l'authentification, le chiffrement et les délais d'attente ;
- validation de la découverte v3 simultanée de plusieurs switchs dans le worker
  utilisé par l'interface.

### English

- validates SNMPv3 security fields before starting discovery;
- adds a temporary password visibility option to the discovery and settings
  dialogs to help identify unintended characters;
- replaces empty or technical SNMP errors with readable authentication,
  encryption, and timeout diagnostics;
- validates concurrent v3 discovery of multiple switches through the same worker
  used by the interface.

## [0.2.4] - 2026-08-25

### Français

- correction de l'intégration SNMP qui pouvait interrompre l'affichage complet de
  la topologie lorsqu'un switch renvoyait une entrée voisine LLDP/CDP vide ;
- conservation et affichage des données déjà intégrées si une autre réponse SNMP
  atypique provoque une erreur ;
- ajout d'un journal de diagnostic dans `%APPDATA%\NetTopo\nettopo.log` pour
  identifier précisément les erreurs non prévues.

### English

- fixed SNMP result integration that could stop the complete topology from being
  displayed when a switch returned an empty LLDP/CDP neighbor record;
- retains and displays data already integrated if another unusual SNMP response
  triggers an error;
- added a diagnostic log at `%APPDATA%\NetTopo\nettopo.log` to identify unexpected
  errors precisely.

## [0.2.3] - 2026-08-25

### Français

- fiabilisation de la découverte SNMPv3 `authPriv` SHA/AES-128 sur les switchs
  dont les tables LLDP, MAC ou ARP demandent une collecte longue ;
- conservation du nom, du modèle, de la MAC et des données déjà reçues lorsqu'une
  cible dépasse le délai global ;
- collecte prioritaire de l'identité, des interfaces et des voisins avant la table
  MAC, avec une relance SNMP en cas de perte ponctuelle ;
- durée maximale par switch réglable de 1 à 120 minutes dans la fenêtre de
  découverte, avec 15 minutes par défaut ;
- protection des liaisons existantes contre les faux déplacements ou suppressions
  lorsqu'un refresh SNMP n'est que partiel ;
- décodage immédiat des valeurs système SNMP fournies sous forme hexadécimale.

### English

- improved SHA/AES-128 SNMPv3 `authPriv` discovery on switches whose LLDP, MAC,
  or ARP tables take longer to collect;
- retains the name, model, MAC address, and previously received data when a target
  exceeds the overall timeout;
- prioritizes identity, interface, and neighbor collection before the MAC table,
  with one SNMP retry for transient packet loss;
- per-switch maximum duration configurable from 1 to 120 minutes in the discovery
  dialog, with a 15-minute default;
- protects existing links from false moves or removals after a partial SNMP refresh;
- immediately decodes system values returned as hexadecimal SNMP text.

## [0.2.2] - 2026-08-06

### Français

- correction du gel de l'interface à la fin de l'association IP ;
- mise à jour ciblée des nœuds et des listes sans reconstruire tout le canvas ;
- progression distincte pour la table ARP, le cache Advanced IP Scanner et le
  scan réseau actif.

### English

- fixed the UI freeze at the end of IP address matching;
- updates only changed nodes and list entries without rebuilding the canvas;
- separate progress phases for the ARP table, Advanced IP Scanner cache, and
  active network scan.

## [0.2.1] - 2026-08-06

### Français

- lecture de la table ARP locale avant tout envoi de paquets ;
- import automatique des associations IP/MAC et des noms disponibles dans le
  cache d'Advanced IP Scanner ;
- scan actif ignoré lorsque les caches suffisent ;
- exclusion des VLAN et sous-réseaux non directement connectés, car ARP ne
  traverse pas les routeurs ;
- conservation des noms SNMP et des noms saisis manuellement.

### English

- reads the local ARP table before sending any packets;
- automatically imports IP/MAC mappings and available names from the Advanced
  IP Scanner cache;
- skips active scanning when passive caches are sufficient;
- excludes VLANs and subnets that are not directly connected because ARP does
  not cross routers;
- preserves SNMP names and manually entered names.

## [0.2.0] - 2026-08-06

### Français

- ajout du choix de langue Français / English mémorisé dans les données locales ;
- traduction immédiate de la barre supérieure, des dialogues, menus contextuels,
  messages d'état, rapports et exports Excel ;
- réorganisation des commandes en Projet, Topologie, Découverte, Exporter et
  Préférences ;
- libellés simplifiés et harmonisés pour améliorer la lisibilité des actions.

### English

- added a persistent French / English language selector;
- immediate translation of the top bar, dialogs, context menus, status messages,
  reports, and Excel exports;
- reorganized commands into Project, Topology, Discovery, Export, and Preferences;
- simplified and standardized action labels for improved usability.

## [0.1.0] - 2026-08-06

Première version publique. / First public release.

### Fonctionnalités

- découverte SNMP v2c/v3 avec plusieurs profils et exécution concurrente ;
- construction de topologies LLDP/CDP et enrichissement par tables MAC/ARP ;
- édition graphique, recherche, classification et vues dédiées aux terminaux ;
- monitoring non bloquant des états et débits d'interface ;
- rapports de changements et exports PNG, SVG et Excel ;
- stockage des secrets SNMP protégé par Windows DPAPI ;
- exécutable Windows autonome construit avec PyInstaller.

### Features

- concurrent SNMP v2c/v3 discovery with multiple profiles;
- LLDP/CDP topology building with MAC table and ARP enrichment;
- graphical editing, search, classification, and dedicated endpoint views;
- non-blocking interface status and traffic monitoring;
- change reports and PNG, SVG, and Excel exports;
- SNMP credential storage protected by Windows DPAPI;
- standalone Windows executable built with PyInstaller.

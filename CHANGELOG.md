# Changelog

Les changements notables de NetTopo sont documentés dans ce fichier.
Notable changes to NetTopo are documented in this file.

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

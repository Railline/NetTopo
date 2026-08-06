# Changelog

Les changements notables de NetTopo sont documentés dans ce fichier.
Notable changes to NetTopo are documented in this file.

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

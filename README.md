<p align="center">
  <img src="assets/nettopo_logo.png" alt="NetTopo logo" width="128">
</p>

<h1 align="center">NetTopo</h1>

<p align="center">
  Cartographie réseau semi-automatique pour Windows.<br>
  Semi-automatic network topology mapping for Windows.
</p>

<p align="center">
  <a href="#français">Français</a> · <a href="#english">English</a>
</p>

<p align="center">
  <img alt="Python 3.12+" src="https://img.shields.io/badge/Python-3.12%2B-3776AB?logo=python&logoColor=white">
  <img alt="Windows" src="https://img.shields.io/badge/Windows-10%20%7C%2011-0078D4?logo=windows11&logoColor=white">
  <img alt="MIT License" src="https://img.shields.io/badge/License-MIT-22c55e">
</p>

## Français

NetTopo aide à découvrir, organiser et superviser visuellement les équipements
d'un réseau local. L'application combine une découverte SNMP configurable avec
les informations LLDP/CDP, les tables MAC et l'ARP, tout en laissant la main à
l'utilisateur pour corriger et organiser la topologie.

### Fonctionnalités

- découverte SNMP v2c et v3 sur une adresse, une plage ou une liste d'adresses ;
- prise en charge de plusieurs profils SNMP dans une même topologie ;
- actualisation ciblée et modification du profil SNMP depuis le menu contextuel d'un switch ;
- durée maximale de collecte configurable par switch pour les équipements lents ;
- détection des liaisons réseau par LLDP/CDP et des terminaux par table MAC ;
- enrichissement IP par ARP et identification hors ligne des constructeurs OUI ;
- canvas interactif avec déplacement, redimensionnement et alignement des nœuds ;
- vues dédiées aux terminaux raccordés à chaque switch ;
- recherche par nom, IP, MAC ou constructeur OUI ;
- monitoring asynchrone des états et débits des interfaces ;
- rapport structuré des ajouts, suppressions et déplacements de raccordement ;
- import et sauvegarde des projets au format JSON ;
- export volontaire d'une copie JSON non chiffrée pour transfert sécurisé vers un collègue ;
- export de la topologie en PNG/SVG et des inventaires en Excel ;
- icônes personnalisables depuis le dossier `assets/icons`.
- interface disponible en français et en anglais, modifiable sans redémarrage.
- enrichissement IP passif depuis la table ARP Windows et le cache d'Advanced
  IP Scanner avant tout scan actif.

### Sécurité des identifiants SNMP

Les communautés SNMP ainsi que les mots de passe d'authentification et de
confidentialité SNMPv3 ne sont pas enregistrés en clair. NetTopo les protège avec
Windows DPAPI pour le compte Windows courant.

Un projet transféré vers un autre compte ou un autre poste conserve sa topologie,
mais les identifiants SNMP doivent être saisis à nouveau. Les fichiers de topologie
réels sont volontairement exclus du dépôt par `.gitignore`.

L'export JSON non chiffré est une commande distincte accompagnée d'un avertissement.
Il contient les identifiants en clair et doit uniquement être transmis par un canal
sécurisé. Dès que le destinataire l'ouvre puis l'enregistre dans NetTopo, les
identifiants sont rechiffrés avec son propre compte Windows.

### Installation depuis les sources

Prérequis : Windows 10/11 et Python 3.12 ou plus récent.

```powershell
git clone https://github.com/Railline/NetTopo.git
cd NetTopo
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m lantopo
```

### Compilation Windows

Le script installe les dépendances déclarées, génère les variantes du logo et
construit un exécutable autonome avec PyInstaller :

```powershell
.\build_nettopo.ps1
```

Le résultat est créé dans `dist\NetTopo.exe`. Les ressources modifiables, le cache
d'icônes et la base OUI locale sont ensuite stockés dans :

```text
%APPDATA%\NetTopo
```

### Tests

```powershell
python -m unittest discover -s tests -v
```

Les tests utilisent des données synthétiques et des plages IP réservées à la
documentation. Ils ne lancent pas de découverte sur un réseau réel.

### Confidentialité et contribution

Avant de publier un rapport de bug, vérifiez les captures, exports et projets JSON :
ils peuvent contenir des noms d'hôtes, adresses IP/MAC, constructeurs et informations
de raccordement. Ne joignez jamais de topologie de production non anonymisée.

Les rapports de bug et propositions d'amélioration sont les bienvenus dans les
issues GitHub. Pour une vulnérabilité, suivez la procédure de [`SECURITY.md`](SECURITY.md).
Consultez le [guide de contribution](CONTRIBUTING.md#français) et le [code de conduite](CODE_OF_CONDUCT.fr.md).
NetTopo est distribué sous licence [MIT](LICENSE).

---

## English

NetTopo helps discover, organize, and visually monitor devices on a local network.
It combines configurable SNMP discovery with LLDP/CDP data, MAC address tables,
and ARP enrichment while keeping the topology fully editable by the user.

### Features

- SNMP v2c and v3 discovery for a single address, range, or address list;
- multiple SNMP profiles within the same topology;
- per-switch SNMP refresh and profile editing from the context menu;
- configurable per-switch collection duration for slow devices;
- network link discovery through LLDP/CDP and endpoint discovery through MAC tables;
- ARP-based IP enrichment and offline OUI vendor identification;
- interactive canvas with movable, resizable, and alignable nodes;
- dedicated views for endpoints connected to each switch;
- search by name, IP address, MAC address, or OUI vendor;
- asynchronous interface status and traffic monitoring;
- structured reports for added, removed, and moved connections;
- JSON project import and save;
- explicit unencrypted JSON copy export for secure transfer to a colleague;
- PNG/SVG topology exports and Excel inventory exports;
- customizable icons from the `assets/icons` directory.
- French and English interface switching without restarting the application.
- passive IP enrichment from the Windows ARP table and Advanced IP Scanner
  cache before any active scan.

### SNMP credential security

SNMP communities and SNMPv3 authentication/privacy passwords are never stored in
plain text. NetTopo protects them with Windows DPAPI for the current Windows account.

A project moved to another account or computer keeps its topology, but its SNMP
credentials must be entered again. Real topology files are intentionally excluded
from the repository through `.gitignore`.

The unencrypted JSON export is a separate command with an explicit warning. It
contains plaintext credentials and must only be transferred through a secure
channel. Once the recipient opens and saves it in NetTopo, the credentials are
encrypted again for their Windows account.

### Install from source

Requirements: Windows 10/11 and Python 3.12 or newer.

```powershell
git clone https://github.com/Railline/NetTopo.git
cd NetTopo
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m lantopo
```

### Build the Windows executable

The build script installs the declared dependencies, generates the logo variants,
and creates a standalone executable with PyInstaller:

```powershell
.\build_nettopo.ps1
```

The executable is generated at `dist\NetTopo.exe`. Editable assets, the icon cache,
and the local OUI database are stored at runtime in:

```text
%APPDATA%\NetTopo
```

### Tests

```powershell
python -m unittest discover -s tests -v
```

Tests use synthetic data and documentation-only IP ranges. They do not run discovery
against a real network.

### Privacy and contributing

Before opening an issue, review screenshots, exports, and JSON projects carefully:
they may expose hostnames, IP/MAC addresses, vendors, and physical connection data.
Never attach a non-anonymized production topology.

Bug reports and feature proposals are welcome through GitHub issues. For security
vulnerabilities, follow [`SECURITY.md`](SECURITY.md). NetTopo is released under the
[MIT License](LICENSE).

See the [contributing guide](CONTRIBUTING.md#english) and the [code of conduct](CODE_OF_CONDUCT.md).

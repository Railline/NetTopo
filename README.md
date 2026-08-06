<p align="center">
  <img src="assets/nettopo_logo.png" alt="Logo NetTopo" width="128">
</p>

<h1 align="center">NetTopo</h1>

<p align="center">
  Cartographie réseau semi-automatique pour Windows, construite avec Python,
  PySide6, SNMP, LLDP et CDP.
</p>

<p align="center">
  <img alt="Python 3.12+" src="https://img.shields.io/badge/Python-3.12%2B-3776AB?logo=python&logoColor=white">
  <img alt="Windows" src="https://img.shields.io/badge/Windows-10%20%7C%2011-0078D4?logo=windows11&logoColor=white">
  <img alt="Licence MIT" src="https://img.shields.io/badge/Licence-MIT-22c55e">
</p>

NetTopo aide à découvrir, organiser et superviser visuellement les équipements
d'un réseau local. L'application combine une découverte SNMP configurable avec
les informations LLDP/CDP, les tables MAC et l'ARP, tout en laissant la main à
l'utilisateur pour corriger et organiser la topologie.

## Fonctionnalités

- découverte SNMP v2c et v3 sur une adresse, une plage ou une liste d'adresses ;
- prise en charge de plusieurs profils SNMP dans une même topologie ;
- détection des liaisons réseau par LLDP/CDP et des terminaux par table MAC ;
- enrichissement IP par ARP et identification hors ligne des constructeurs OUI ;
- canvas interactif avec déplacement, redimensionnement et alignement des nœuds ;
- vues dédiées aux terminaux raccordés à chaque switch ;
- recherche par nom, IP, MAC ou constructeur OUI ;
- monitoring asynchrone des états et débits des interfaces ;
- rapport structuré des ajouts, suppressions et déplacements de raccordement ;
- import et sauvegarde des projets au format JSON ;
- export de la topologie en PNG/SVG et des inventaires en Excel ;
- icônes personnalisables depuis le dossier `assets/icons`.

## Sécurité des identifiants SNMP

Les communautés SNMP ainsi que les mots de passe d'authentification et de
confidentialité SNMPv3 ne sont pas enregistrés en clair. NetTopo les protège avec
Windows DPAPI pour le compte Windows courant.

Un projet transféré vers un autre compte ou un autre poste conserve sa topologie,
mais les identifiants SNMP doivent être saisis à nouveau. Les fichiers de topologie
réels sont volontairement exclus du dépôt par `.gitignore`.

## Installation depuis les sources

Prérequis : Windows 10/11 et Python 3.12 ou plus récent.

```powershell
git clone https://github.com/Railline/NetTopo.git
cd NetTopo
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m lantopo
```

## Compilation Windows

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

## Tests

```powershell
python -m unittest discover -s tests -v
```

Les tests utilisent des données synthétiques et des plages IP réservées à la
documentation. Ils ne lancent pas de découverte sur un réseau réel.

## Confidentialité

Avant de publier un rapport de bug, vérifiez les captures, exports et projets JSON :
ils peuvent contenir des noms d'hôtes, adresses IP/MAC, constructeurs et informations
de raccordement. Ne joignez jamais de topologie de production non anonymisée.

## Contribution

Les rapports de bug et propositions d'amélioration sont les bienvenus dans les
issues GitHub. Pour une vulnérabilité, suivez plutôt la procédure décrite dans
[`SECURITY.md`](SECURITY.md).

## Licence

NetTopo est distribué sous licence [MIT](LICENSE).

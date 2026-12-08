# Contribuer à NetTopo / Contributing to NetTopo

[Français](#français) · [English](#english)

## Français

Vous pouvez contribuer en français ou en anglais. Consultez les [issues existantes](https://github.com/Railline/NetTopo/issues) avant d’ouvrir un [rapport de bug ou une proposition](https://github.com/Railline/NetTopo/issues/new/choose).

**Les issues, commentaires et pull requests sont publics.** N’y publiez jamais de données privées : communautés SNMP, identifiants, mots de passe, clés, noms de clients ou de sites, adresses IP/MAC réelles ou noms d’hôtes internes. Ne joignez pas de projet de production, même chiffré : la topologie reste lisible. Évitez les exports Excel/JSON, captures réseau brutes et journaux réels. Recréez plutôt le problème avec des données fictives, par exemple `switch-a`, `192.0.2.10` et `02:00:00:00:00:01`. Vérifiez aussi l’arrière-plan des captures d’écran.

Pour une vulnérabilité ou une fuite, suivez [SECURITY.md](SECURITY.md), pas le formulaire de bug public. Si un secret a déjà été exposé, révoquez-le ou remplacez-le sans attendre : supprimer le message ne le rend pas à nouveau secret.

**Proposer un changement :**

1. Suivez l’[installation depuis les sources](README.md#installation-depuis-les-sources), puis créez une branche dédiée dans votre fork.
2. Limitez la modification à un problème. Pour un correctif, ajoutez si possible un test de régression avec des données synthétiques ; pour du texte d’interface, vérifiez le français et l’anglais.
3. Dans l’environnement virtuel actif, lancez `python -m unittest discover -s tests -v`. Aucun accès à un réseau client n’est nécessaire.
4. Relisez le diff et les fichiers ajoutés. Ouvrez une pull request vers `main` en indiquant le comportement avant/après et les vérifications effectuées. N’ajoutez pas de binaire de compilation.

Les échanges suivent le [code de conduite](CODE_OF_CONDUCT.fr.md).

## English

Contributions are welcome in English or French. Check [existing issues](https://github.com/Railline/NetTopo/issues) before opening a [bug report or feature request](https://github.com/Railline/NetTopo/issues/new/choose).

**Issues, comments and pull requests are public.** Never post private data: SNMP communities, credentials, passwords, keys, customer or site names, real IP/MAC addresses, or internal hostnames. Do not attach a production project, even an encrypted one: the topology is still readable. Avoid production Excel/JSON exports, raw packet captures and real logs. Recreate the problem using fictional data such as `switch-a`, `192.0.2.10` and `02:00:00:00:00:01`. Check screenshot backgrounds as well.

For a vulnerability or exposure, follow [SECURITY.md](SECURITY.md), not the public bug form. If a secret has already been exposed, revoke or rotate it promptly: deleting the message does not make it secret again.

**Proposing a change:**

1. Follow the [source installation guide](README.md#install-from-source), then create a focused branch in your fork.
2. Keep the change to one problem. For fixes, add a regression test with synthetic data where possible; for UI text, check both English and French.
3. With the virtual environment active, run `python -m unittest discover -s tests -v`. No access to a customer network is needed.
4. Review the diff and the files being added. Open a pull request against `main` describing the before/after behavior and what you tested. Leave build binaries out of the PR.

Please follow our [code of conduct](CODE_OF_CONDUCT.md).

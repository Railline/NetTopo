# Sécurité

## Signaler une vulnérabilité

Merci de ne pas publier de vulnérabilité ou d'identifiants SNMP dans une issue
publique. Utilisez la fonction **Security > Report a vulnerability** du dépôt
GitHub afin de transmettre les détails de manière privée.

Le rapport devrait contenir la version concernée, les étapes de reproduction et
l'impact observé, sans données issues d'un réseau de production.

## Données sensibles

Les projets NetTopo peuvent contenir un inventaire réseau détaillé. Les secrets
SNMP sont protégés par Windows DPAPI, mais les noms, IP, MAC et raccordements restent
lisibles dans le JSON. Anonymisez toujours un projet avant de le partager.

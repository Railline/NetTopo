# Sécurité / Security

## Français

### Signaler une vulnérabilité

Merci de ne pas publier de vulnérabilité ou d'identifiants SNMP dans une issue
publique. Utilisez **Security > Report a vulnerability** sur GitHub afin de
transmettre les détails de manière privée.

Le rapport devrait contenir la version concernée, les étapes de reproduction et
l'impact observé, sans données issues d'un réseau de production.

### Données sensibles

Les projets NetTopo peuvent contenir un inventaire réseau détaillé. Les secrets
SNMP sont protégés par Windows DPAPI, mais les noms, IP, MAC et raccordements restent
lisibles dans le JSON. Anonymisez toujours un projet avant de le partager.

## English

### Reporting a vulnerability

Do not disclose vulnerabilities or SNMP credentials in a public issue. Use
**Security > Report a vulnerability** on GitHub to submit the details privately.

Include the affected version, reproduction steps, and observed impact without
attaching data from a production network.

### Sensitive data

NetTopo projects may contain a detailed network inventory. SNMP secrets are protected
with Windows DPAPI, but hostnames, IP addresses, MAC addresses, and connection data
remain readable in JSON. Always anonymize a project before sharing it.

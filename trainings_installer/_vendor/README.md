# Mitgelieferte Fremdbibliotheken

Unverändert aus dem PyPI-Wheel übernommen – nicht von Hand ändern, nur komplett ersetzen.

| Paket | Version | Lizenz | Quelle | SHA256 des Wheels |
|---|---|---|---|---|
| truststore | 0.10.5 | MIT (`truststore/LICENSE`) | https://pypi.org/project/truststore/0.10.5/ | `9aaaedaefaf06d8b206278cf8b5012bc897f485a874503501e12d776df78951c` |

**Warum mitgeliefert:** Python prüft HTTPS-Zertifikate sonst mit OpenSSL und kennt nicht alle
Zertifikate, denen Windows vertraut (Schul-/Firmen-Firewalls mit HTTPS-Prüfung, per
Gruppenrichtlinie verteilte Stammzertifikate, nachzuladende Zwischenzertifikate). truststore
lässt Windows selbst prüfen – wie Browser, PowerShell und pip. Es muss schon vor dem ersten
Download da sein, deshalb nicht als Paket aus dem Netz.

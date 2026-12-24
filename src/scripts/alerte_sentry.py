"""Alertes Sentry du conteneur de sauvegarde, sans dépendance.

Deux signaux complémentaires :
- un événement, quand une étape échoue ;
- un pointage (« cron monitoring »), qui permet à Sentry d'alerter aussi quand
  rien ne se passe : un conteneur arrêté ne peut pas annoncer son propre arrêt.

Une panne de Sentry ne doit jamais faire échouer une sauvegarde : ces fonctions
n'élèvent aucune exception.
"""

from __future__ import annotations

import http.client
import json
import os
import sys
import uuid
from datetime import UTC, datetime
from urllib.parse import urlparse

MONITEUR = "iteag-sauvegardes"


def signaler(message: str, *, niveau: str = "error") -> bool:
    identifiant = uuid.uuid4().hex
    evenement = {
        "event_id": identifiant,
        "timestamp": datetime.now(UTC).isoformat(),
        "platform": "python",
        "level": niveau,
        "logger": "iteag.sauvegarde",
        "environment": "production",
        "tags": {"service": "backup"},
        "message": {"formatted": message[:1000]},
        # Une panne qui dure est une seule alerte, pas une par tentative.
        "fingerprint": ["iteag-sauvegarde", message.split(" — ")[0]],
    }
    return _envoyer("event", evenement, {"event_id": identifiant})


def pointer(statut: str, identifiant: str | None = None) -> str:
    """Déclare le passage `in_progress`, `ok` ou `error`. Retourne son identifiant."""
    identifiant = identifiant or uuid.uuid4().hex
    minute = int(os.environ.get("BACKUP_MINUTE_LOCAL", "0"))
    heure = int(os.environ.get("BACKUP_HOUR_LOCAL", "3"))
    _envoyer(
        "check_in",
        {
            "check_in_id": identifiant,
            "monitor_slug": MONITEUR,
            "status": statut,
            "environment": "production",
            # Le moniteur se crée et se met à jour depuis cette description.
            "monitor_config": {
                "schedule": {"type": "crontab", "value": f"{minute} {heure} * * *"},
                "timezone": os.environ.get("BACKUP_TIMEZONE", "America/Cayenne"),
                "checkin_margin": 60,
                "max_runtime": 180,
            },
        },
        {},
    )
    return identifiant


def _envoyer(genre: str, contenu: dict, entete: dict) -> bool:
    dsn = urlparse(os.environ.get("SENTRY_DSN", "").strip())
    if dsn.scheme != "https" or not dsn.hostname or not dsn.username:
        print("AVERTISSEMENT : SENTRY_DSN absent, aucune alerte envoyée.", file=sys.stderr, flush=True)
        return False
    chemin, _, projet = dsn.path.rpartition("/")
    corps = "\n".join(
        json.dumps(partie)
        for partie in ({**entete, "sent_at": datetime.now(UTC).isoformat()}, {"type": genre}, contenu)
    )
    connexion = http.client.HTTPSConnection(dsn.hostname, dsn.port or 443, timeout=15)
    try:
        connexion.request(
            "POST",
            f"{chemin}/api/{projet}/envelope/",
            body=corps.encode(),
            headers={
                "Content-Type": "application/x-sentry-envelope",
                "X-Sentry-Auth": f"Sentry sentry_version=7, sentry_client=iteag-backup/1.0, sentry_key={dsn.username}",
            },
        )
        code = connexion.getresponse().status
    except (OSError, http.client.HTTPException) as erreur:
        print(f"AVERTISSEMENT : Sentry injoignable ({type(erreur).__name__}).", file=sys.stderr, flush=True)
        return False
    finally:
        connexion.close()
    if code != 200:
        print(f"AVERTISSEMENT : Sentry a répondu HTTP {code}.", file=sys.stderr, flush=True)
    return code == 200

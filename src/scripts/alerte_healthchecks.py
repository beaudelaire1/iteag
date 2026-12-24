"""Pointages Healthchecks.io du conteneur de sauvegarde, sans dépendance.

Chaque étape a son contrôle, créé tout seul au premier pointage. Healthchecks.io
écrit à l'exploitant quand une étape échoue, et aussi quand elle ne donne plus
de nouvelles. Ce signal ne dépend ni de Sentry ni de ce serveur.

Seuls le nom de l'étape et son résultat partent. Une panne de Healthchecks.io ne
doit jamais faire échouer une sauvegarde : aucune exception n'est élevée.
"""

from __future__ import annotations

import http.client
import os
import re
import sys

HOTE = "hc-ping.com"


def pointer_etape(controle: str, *, reussie: bool) -> bool:
    cle = os.environ.get("HEALTHCHECKS_PING_KEY", "").strip()
    if not cle:
        return False
    if not re.fullmatch(r"[A-Za-z0-9_-]+", cle):
        print(
            "AVERTISSEMENT : HEALTHCHECKS_PING_KEY invalide (la clé seule, sans adresse).", file=sys.stderr, flush=True
        )
        return False
    chemin = f"/{cle}/{controle}{'' if reussie else '/fail'}?create=1"
    connexion = http.client.HTTPSConnection(HOTE, timeout=15)
    try:
        connexion.request("POST", chemin)
        code = connexion.getresponse().status
    except (OSError, http.client.HTTPException) as erreur:
        print(f"AVERTISSEMENT : Healthchecks.io injoignable ({type(erreur).__name__}).", file=sys.stderr, flush=True)
        return False
    finally:
        connexion.close()
    if code not in {200, 201}:
        print(f"AVERTISSEMENT : Healthchecks.io a répondu HTTP {code} pour {controle}.", file=sys.stderr, flush=True)
        return False
    return True

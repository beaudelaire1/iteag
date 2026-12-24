#!/usr/bin/env python3
"""Planificateur minimal des sauvegardes hors serveur.

Le conteneur reste autonome : pas de cron de l'hôte, pas de socket Docker et
pas de dépendance à Celery. Chaque nuit, la base puis les fichiers, puis leur
copie chiffrée chez un second fournisseur dès que ses clés sont renseignées ; le
dimanche, une restauration réelle de la base dans une base temporaire.

Une étape en échec est retentée jusqu'à l'échéance suivante, jamais au-delà :
une panne durable des fichiers ne doit pas empêcher la sauvegarde de la base du
lendemain. Chaque échec est signalé à Sentry, qui alerte aussi quand le passage
quotidien n'a pas eu lieu (voir alerte_sentry.py). Healthchecks.io suit en plus
chaque étape séparément si sa clé est renseignée (voir alerte_healthchecks.py).
"""

from __future__ import annotations

import os
import subprocess
import time
from datetime import datetime, timedelta
from typing import NamedTuple
from zoneinfo import ZoneInfo

from alerte_healthchecks import pointer_etape
from alerte_sentry import pointer, signaler

DOSSIER = "/opt/iteag"
DIMANCHE = 6


class Etape(NamedTuple):
    nom: str
    commande: list[str]
    controle: str  # nom du contrôle Healthchecks.io


BASE = Etape("base de données", ["postgres_backup_r2.py", "backup"], "iteag-base")
FICHIERS = Etape("fichiers", ["media_backup_r2.py", "backup"], "iteag-fichiers")
BASE_EXTERNE = Etape("copie externe de la base", ["copie_externe.py", "base"], "iteag-externe-base")
FICHIERS_EXTERNES = Etape("copie externe des fichiers", ["copie_externe.py", "fichiers"], "iteag-externe-fichiers")
RESTAURATION = Etape(
    "test de restauration",
    ["postgres_backup_r2.py", "restore", "--target-db", "iteag_restore_test", "--drop-after"],
    "iteag-restauration",
)


def _booleen(nom: str, defaut: bool) -> bool:
    valeur = os.environ.get(nom)
    if valeur is None:
        return defaut
    return valeur.strip().lower() in {"1", "true", "yes", "oui", "on"}


def _entier(nom: str, defaut: int) -> int:
    return int(os.environ.get(nom, str(defaut)))


def _maintenant() -> datetime:
    return datetime.now(ZoneInfo(os.environ.get("BACKUP_TIMEZONE", "America/Cayenne")))


def _prochaine_execution() -> datetime:
    maintenant = _maintenant()
    heure = _entier("BACKUP_HOUR_LOCAL", 3)
    minute = _entier("BACKUP_MINUTE_LOCAL", 0)
    cible = maintenant.replace(hour=heure, minute=minute, second=0, microsecond=0)
    if cible <= maintenant:
        cible += timedelta(days=1)
    return cible


def _copie_externe_active() -> bool:
    """Une seule clé renseignée suffit : une saisie incomplète doit échouer, pas se taire."""
    variables = ("ENDPOINT_URL", "BUCKET", "ACCESS_KEY_ID", "SECRET_ACCESS_KEY", "CLE_PUBLIQUE")
    return any(os.environ.get(f"BACKUP_EXTERNE_{nom}", "").strip() for nom in variables)


def _etapes(jour: datetime) -> list[Etape]:
    fichiers = _booleen("BACKUP_MEDIA_ENABLED", True)
    etapes = [BASE]
    if fichiers:
        etapes.append(FICHIERS)
    if _copie_externe_active():
        etapes.append(BASE_EXTERNE)
        if fichiers:
            etapes.append(FICHIERS_EXTERNES)
    if jour.weekday() == DIMANCHE and _booleen("BACKUP_RESTORE_TEST_ENABLED", True):
        etapes.append(RESTAURATION)
    return etapes


def _lancer(etape: Etape) -> bool:
    nom, (script, *arguments), controle = etape
    print(f"[{_maintenant().isoformat()}] sauvegarde — {nom}…", flush=True)
    resultat = subprocess.run(["python3", f"{DOSSIER}/{script}", *arguments], check=False)
    pointer_etape(controle, reussie=resultat.returncode == 0)
    if resultat.returncode == 0:
        return True
    print(f"Échec — {nom} (code {resultat.returncode}).", flush=True)
    signaler(f"Sauvegarde ITEAG en échec : {nom} — code {resultat.returncode}, détail dans les journaux du conteneur")
    return False


def _passage(*, planifie: bool = True) -> None:
    """Joue les étapes du jour et reprend celles qui échouent jusqu'à l'échéance suivante."""
    retry = max(_entier("BACKUP_RETRY_SECONDS", 3600), 60)
    echeance = _prochaine_execution()
    restantes = _etapes(_maintenant())
    # Seul le passage de la nuit pointe : celui d'un déploiement tombe à
    # n'importe quelle heure et masquerait l'absence du suivant.
    pointage = pointer("in_progress") if planifie else None
    while True:
        restantes = [etape for etape in restantes if not _lancer(etape)]
        if planifie and (pointage or not restantes):
            # Une reprise réussie se déclare à son tour, et referme l'alerte.
            pointer("error" if restantes else "ok", pointage)
            pointage = None
        if not restantes:
            print("Sauvegardes terminées avec succès.", flush=True)
            return
        if _maintenant() + timedelta(seconds=retry) >= echeance:
            print("Abandon des étapes en échec : le passage suivant les reprend.", flush=True)
            return
        print(f"Nouvelle tentative dans {retry} secondes.", flush=True)
        time.sleep(retry)


def main() -> None:
    if not _booleen("BACKUP_ENABLED", False):
        print(
            "Sauvegarde R2 installée mais désactivée. Renseigner les variables BACKUP_R2_* "
            "puis définir BACKUP_ENABLED=true et redéployer.",
            flush=True,
        )
        while True:
            time.sleep(3600)

    if not _copie_externe_active():
        print("Copie externe désactivée : variables BACKUP_EXTERNE_* absentes.", flush=True)

    if _booleen("BACKUP_RUN_ON_START", True):
        _passage(planifie=False)

    while True:
        cible = _prochaine_execution()
        attente = max((cible - _maintenant()).total_seconds(), 1)
        print(f"Prochaine sauvegarde : {cible.isoformat()} ({int(attente)} s).", flush=True)
        # Une seconde de marge : réveillé trop tôt, le passage se jouerait deux fois.
        time.sleep(attente + 1)
        _passage()


if __name__ == "__main__":
    main()

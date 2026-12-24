"""Éprouve l'image de sauvegarde en CI : dump, chiffrement, déchiffrement, restauration.

Lancé dans un conteneur jetable de cette image, qui sert aussi de serveur
PostgreSQL. Il prouve ce que les tests unitaires simulent : la version d'« age »
et celle du client PostgreSQL réellement embarquées savent se relire.
"""

import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, "/opt/iteag")

import copie_externe
import postgres_backup_r2 as postgres


def _paire() -> tuple[str, str]:
    sortie = subprocess.run(["age-keygen"], capture_output=True, text=True, check=True).stdout
    return re.search(r"AGE-SECRET-KEY-\S+", sortie)[0], re.search(r"age1\S+", sortie)[0]


def main() -> None:
    (privee, publique), (autre, _) = _paire(), _paire()
    os.environ["BACKUP_EXTERNE_CLE_PUBLIQUE"] = publique
    connexion = ["psql", "--host", "127.0.0.1", "--username", "iteag", "--dbname", "iteag", "--command"]
    contenu = "CREATE TABLE django_migrations AS SELECT 'candidature-' || n AS nom FROM generate_series(1, 500) n"
    subprocess.run([*connexion, contenu], env={**os.environ, "PGPASSWORD": os.environ["POSTGRES_PASSWORD"]}, check=True)

    with tempfile.TemporaryDirectory() as nom:
        dump, chiffre, rendu = (Path(nom) / fichier for fichier in ("dump", "chiffre", "rendu"))
        postgres.dumper(dump)
        copie_externe.chiffrer(dump, chiffre)
        if b"django_migrations" in chiffre.read_bytes():
            raise SystemExit("La copie est lisible sans clé.")
        try:
            copie_externe.dechiffrer(chiffre, rendu, autre)
        except RuntimeError:
            pass
        else:
            raise SystemExit("Une autre clé privée a ouvert la copie.")
        copie_externe.dechiffrer(chiffre, rendu, privee)
        postgres.restaurer_archive(rendu, "iteag_essai", supprimer_apres=True)
    print("OK — la copie chiffrée se restaure.")


if __name__ == "__main__":
    main()

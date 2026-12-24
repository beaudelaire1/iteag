#!/usr/bin/env python3
"""Sauvegarde des fichiers (médias R2) vers le bucket de sauvegarde.

Le bucket des médias porte les pièces d'identité des candidats, les copies et
les documents officiels. Il n'a pas de versionnage : une suppression ou un
écrasement, par erreur ou par malveillance, y serait définitif.

Organisation, sous le préfixe `BACKUP_MEDIA_PREFIX` du bucket de sauvegarde :

    objets/<empreinte>/<clé d'origine>   une copie par version de fichier
    manifestes/<horodatage>.json         la liste exacte des fichiers du jour

Une version déjà copiée ne l'est plus jamais : seuls les fichiers nouveaux ou
modifiés circulent. Un fichier supprimé du site reste récupérable tant qu'un
manifeste conservé le cite, puis disparaît aussi d'ici : la sauvegarde ne doit
pas faire survivre indéfiniment ce que la politique de conservation efface.

Chaque côté a sa clé : `AWS_*` lit les médias, `BACKUP_R2_*` écrit la copie. Les
fichiers transitent donc par ce conteneur, et aucune clé n'a besoin des deux.

Sous-commandes : `backup`, `status`, `verify`, `restore`. Aucun secret n'est
affiché dans les journaux.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import shutil
import sys
import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path

from alerte_sentry import signaler

SANS_OBJET = {"404", "NoSuchKey", "NotFound"}


def _obligatoire(nom: str) -> str:
    valeur = os.environ.get(nom, "").strip()
    if not valeur:
        raise RuntimeError(f"Variable obligatoire absente : {nom}")
    return valeur


def _client(prefixe_variables: str, *, region: str):
    import boto3
    from botocore.client import Config

    return boto3.client(
        "s3",
        endpoint_url=_obligatoire("AWS_S3_ENDPOINT_URL" if prefixe_variables == "AWS_" else "BACKUP_R2_ENDPOINT_URL"),
        region_name=region,
        aws_access_key_id=_obligatoire(f"{prefixe_variables}ACCESS_KEY_ID"),
        aws_secret_access_key=_obligatoire(f"{prefixe_variables}SECRET_ACCESS_KEY"),
        config=Config(signature_version="s3v4", s3={"addressing_style": "path"}),
    )


def client_medias():
    return _client("AWS_", region=os.environ.get("AWS_S3_REGION_NAME") or "auto")


def client_sauvegarde():
    return _client("BACKUP_R2_", region=os.environ.get("BACKUP_R2_REGION") or "auto")


def bucket_medias() -> str:
    return _obligatoire("AWS_STORAGE_BUCKET_NAME")


def bucket_sauvegarde() -> str:
    bucket = _obligatoire("BACKUP_R2_BUCKET")
    if bucket == bucket_medias():
        raise RuntimeError("Le bucket de sauvegarde doit être distinct du bucket des médias.")
    return bucket


def _prefixe() -> str:
    return os.environ.get("BACKUP_MEDIA_PREFIX", "").strip("/") or "media"


def lister(client, bucket: str, prefixe: str = "") -> list[dict]:
    objets: list[dict] = []
    for page in client.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=prefixe):
        objets.extend(page.get("Contents", []))
    return objets


def _absent(erreur: Exception) -> bool:
    reponse = getattr(erreur, "response", None) or {}
    return reponse.get("Error", {}).get("Code", "") in SANS_OBJET


def _sha256(chemin: Path) -> str:
    with chemin.open("rb") as fichier:
        return hashlib.file_digest(fichier, "sha256").hexdigest()


def _cle_archive(cle: str, etag: str) -> str:
    empreinte = etag.strip('"')
    return f"{_prefixe()}/objets/{empreinte}/{cle}"


# ── Sauvegarde ──


def telecharger(medias, cle: str, destination: Path) -> dict | None:
    """Écrit la version courante d'un fichier. None s'il vient d'être supprimé.

    Contenu et empreinte viennent d'une seule et même réponse. Demandés l'un
    après l'autre, un fichier écrasé entre les deux par un autre de même taille
    serait rangé sous l'empreinte de l'ancien, sans que rien ne le signale.
    """
    try:
        tete = medias.get_object(Bucket=bucket_medias(), Key=cle)
        with tete["Body"] as corps, destination.open("wb") as sortie:
            shutil.copyfileobj(corps, sortie, 1024 * 1024)
    except Exception as erreur:
        if _absent(erreur):
            return None
        raise
    if destination.stat().st_size != int(tete["ContentLength"]):
        raise RuntimeError(f"Téléchargement incomplet : {cle}")
    return tete


def _copier(medias, depot, cle: str, dossier: Path) -> dict | None:
    """Copie la version courante d'un fichier. None s'il vient d'être supprimé."""
    temporaire = dossier / "objet"
    tete = telecharger(medias, cle, temporaire)
    if tete is None:
        return None
    taille = int(tete["ContentLength"])
    archive = _cle_archive(cle, tete["ETag"])
    depot.upload_file(
        str(temporaire),
        bucket_sauvegarde(),
        archive,
        ExtraArgs={
            "ContentType": tete.get("ContentType") or "application/octet-stream",
            "Metadata": {"sha256": _sha256(temporaire)},
        },
    )
    if int(depot.head_object(Bucket=bucket_sauvegarde(), Key=archive)["ContentLength"]) != taille:
        raise RuntimeError(f"Copie incomplète : {cle}")
    return {"cle": cle, "archive": archive, "taille": taille}


def sauvegarder(echantillon: int = 20) -> None:
    medias, depot = client_medias(), client_sauvegarde()
    objets = lister(medias, bucket_medias())
    if not objets:
        raise RuntimeError("Le bucket des médias est vide : aucun manifeste n'est écrit.")
    presentes = {objet["Key"] for objet in lister(depot, bucket_sauvegarde(), f"{_prefixe()}/objets/")}
    precedent = _dernier_manifeste(depot)

    lignes, copies = [], 0
    with tempfile.TemporaryDirectory(prefix="iteag-media-") as dossier:
        for objet in objets:
            archive = _cle_archive(objet["Key"], objet["ETag"])
            if archive in presentes:
                lignes.append({"cle": objet["Key"], "archive": archive, "taille": objet["Size"]})
                continue
            ligne = _copier(medias, depot, objet["Key"], Path(dossier))
            if ligne:
                lignes.append(ligne)
                copies += 1
                if copies % 200 == 0:
                    print(f"  {copies} fichiers copiés…", flush=True)

    maintenant = datetime.now(UTC)
    cle_manifeste = f"{_prefixe()}/manifestes/{maintenant:%Y%m%dT%H%M%SZ}.json"
    manifeste = {"cree_le": maintenant.isoformat(), "source": bucket_medias(), "objets": lignes}
    depot.put_object(
        Bucket=bucket_sauvegarde(),
        Key=cle_manifeste,
        Body=json.dumps(manifeste, ensure_ascii=False).encode(),
        ContentType="application/json",
    )
    print(f"Fichiers : {len(lignes)} au manifeste, {copies} nouvelle(s) copie(s).", flush=True)

    if precedent and len(lignes) < len(_lire_manifeste(depot, precedent)["objets"]) / 2:
        # La sauvegarde est bonne ; c'est le site qui a perdu ses fichiers.
        signaler(
            f"Plus de la moitié des fichiers du site ont disparu — point de restauration : {precedent}",
        )
    _purger(depot, manifeste, cle_manifeste)
    verifier(echantillon)


def _purger(depot, courant: dict, cle_courante: str) -> None:
    jours = int(os.environ.get("BACKUP_MEDIA_RETENTION_DAYS") or 35)
    if jours <= 0:
        return
    limite = datetime.now(UTC) - timedelta(days=jours)
    gardes, expires = [], []
    for objet in lister(depot, bucket_sauvegarde(), f"{_prefixe()}/manifestes/"):
        if objet["Key"] != cle_courante:
            (expires if objet["LastModified"] < limite else gardes).append(objet["Key"])

    citees = {ligne["archive"] for ligne in courant["objets"]}
    for cle in gardes:
        # Un manifeste illisible interrompt la purge : mieux vaut garder trop.
        citees.update(ligne["archive"] for ligne in _lire_manifeste(depot, cle)["objets"])
    orphelines = [
        objet["Key"]
        for objet in lister(depot, bucket_sauvegarde(), f"{_prefixe()}/objets/")
        if objet["Key"] not in citees and objet["LastModified"] < limite
    ]
    # Les copies d'abord : interrompue, la purge les retrouvera orphelines.
    a_supprimer = orphelines + expires
    for debut in range(0, len(a_supprimer), 1000):
        reponse = depot.delete_objects(
            Bucket=bucket_sauvegarde(),
            Delete={"Objects": [{"Key": cle} for cle in a_supprimer[debut : debut + 1000]], "Quiet": True},
        )
        if reponse.get("Errors"):
            # Attendu si une règle de verrouillage protège le bucket.
            print(f"AVERTISSEMENT : {len(reponse['Errors'])} suppression(s) refusée(s).", file=sys.stderr)
    if a_supprimer:
        print(f"Purge : {len(orphelines)} copie(s) et {len(expires)} manifeste(s) échus.", flush=True)


# ── Lecture ──


def _dernier_manifeste(depot) -> str | None:
    # Le nom porte l'heure UTC : l'ordre alphabétique est l'ordre chronologique.
    cles = [objet["Key"] for objet in lister(depot, bucket_sauvegarde(), f"{_prefixe()}/manifestes/")]
    return max(cles, default=None)


def _lire_manifeste(depot, cle: str) -> dict:
    return json.loads(depot.get_object(Bucket=bucket_sauvegarde(), Key=cle)["Body"].read())


def _manifeste_voulu(depot, cle: str | None) -> tuple[str, dict]:
    cle = cle or _dernier_manifeste(depot)
    if not cle:
        raise RuntimeError("Aucune sauvegarde des fichiers trouvée.")
    return cle, _lire_manifeste(depot, cle)


def _recuperer(depot, ligne: dict, destination: Path) -> dict:
    """Télécharge une copie et prouve son intégrité. Retourne ses métadonnées."""
    tete = depot.head_object(Bucket=bucket_sauvegarde(), Key=ligne["archive"])
    depot.download_file(bucket_sauvegarde(), ligne["archive"], str(destination))
    if _sha256(destination) != tete.get("Metadata", {}).get("sha256"):
        raise RuntimeError(f"Copie altérée : {ligne['cle']}")
    return tete


def statut(age_max: int) -> None:
    depot = client_sauvegarde()
    cle, manifeste = _manifeste_voulu(depot, None)
    age = (datetime.now(UTC) - datetime.fromisoformat(manifeste["cree_le"])).total_seconds()
    if age > age_max:
        raise RuntimeError(f"Dernière sauvegarde des fichiers trop ancienne : {int(age)} s (maximum {age_max} s).")
    print(f"OK — {len(manifeste['objets'])} fichiers sauvegardés : {cle} ({int(age)} s).")


def verifier(echantillon: int, cle: str | None = None) -> None:
    """Toutes les copies citées existent ; un échantillon est relu intégralement."""
    depot = client_sauvegarde()
    cle, manifeste = _manifeste_voulu(depot, cle)
    lignes = manifeste["objets"]
    presentes = {objet["Key"]: objet["Size"] for objet in lister(depot, bucket_sauvegarde(), f"{_prefixe()}/objets/")}
    manquantes = [ligne["cle"] for ligne in lignes if presentes.get(ligne["archive"]) != ligne["taille"]]
    if manquantes:
        raise RuntimeError(f"{len(manquantes)} copie(s) absente(s) ou tronquée(s), dont {manquantes[0]}")
    relues = lignes if echantillon <= 0 else random.sample(lignes, min(echantillon, len(lignes)))  # noqa: S311
    with tempfile.TemporaryDirectory(prefix="iteag-media-") as dossier:
        for ligne in relues:
            _recuperer(depot, ligne, Path(dossier) / "objet")
    print(f"OK — {len(lignes)} copies présentes, {len(relues)} relue(s) et intactes : {cle}", flush=True)


def refuser_bucket_en_service(cible: str, autoriser_production: bool) -> None:
    if cible == bucket_medias() and not autoriser_production:
        raise RuntimeError(
            "Refus d'écrire dans le bucket en service. Utilisez un bucket temporaire, ou --allow-production "
            "lors d'une reprise explicitement décidée."
        )


def restaurer(cle: str | None, cible: str, ecraser: bool, autoriser_production: bool) -> None:
    if cible == bucket_sauvegarde():
        raise RuntimeError("Refus de restaurer dans le bucket de sauvegarde.")
    refuser_bucket_en_service(cible, autoriser_production)
    medias, depot = client_medias(), client_sauvegarde()
    cle, manifeste = _manifeste_voulu(depot, cle)
    presents = set() if ecraser else {objet["Key"] for objet in lister(medias, cible)}
    remis = 0
    with tempfile.TemporaryDirectory(prefix="iteag-media-") as dossier:
        temporaire = Path(dossier) / "objet"
        for ligne in manifeste["objets"]:
            if ligne["cle"] in presents:
                continue
            tete = _recuperer(depot, ligne, temporaire)
            medias.upload_file(str(temporaire), cible, ligne["cle"], ExtraArgs={"ContentType": tete["ContentType"]})
            remis += 1
    print(f"OK — {remis} fichier(s) remis dans {cible} depuis {cle}, {len(manifeste['objets']) - remis} déjà là.")


def main() -> int:
    analyseur = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sous = analyseur.add_subparsers(dest="commande", required=True)
    sous.add_parser("backup", help="Copier les fichiers nouveaux ou modifiés, puis vérifier.")
    etat = sous.add_parser("status", help="Vérifier la fraîcheur de la dernière sauvegarde.")
    etat.add_argument("--max-age", type=int, default=36 * 3600, help="Âge maximal en secondes.")
    controle = sous.add_parser("verify", help="Relire des copies et contrôler leur empreinte.")
    controle.add_argument("--manifest", default=None, help="Manifeste précis ; par défaut, le dernier.")
    controle.add_argument("--sample", type=int, default=20, help="Nombre de fichiers relus ; 0 pour tous.")
    reprise = sous.add_parser("restore", help="Remettre les fichiers d'un manifeste dans un bucket.")
    reprise.add_argument("--manifest", default=None, help="Manifeste précis ; par défaut, le dernier.")
    reprise.add_argument("--target-bucket", required=True)
    reprise.add_argument("--overwrite", action="store_true", help="Remplacer aussi les fichiers déjà présents.")
    reprise.add_argument("--allow-production", action="store_true", help="Autoriser le bucket en service.")

    options = analyseur.parse_args()
    try:
        if options.commande == "backup":
            sauvegarder()
        elif options.commande == "status":
            statut(options.max_age)
        elif options.commande == "verify":
            verifier(options.sample, options.manifest)
        else:
            restaurer(options.manifest, options.target_bucket, options.overwrite, options.allow_production)
        return 0
    except Exception as erreur:
        print(f"ERREUR — {type(erreur).__name__} : {erreur}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

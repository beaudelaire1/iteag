#!/usr/bin/env python3
"""Troisième copie, chiffrée, chez un second fournisseur (Backblaze B2).

La règle 3-2-1 : trois copies, deux supports, une hors du premier fournisseur.
Celle-ci doit survivre à la perte du compte Cloudflare comme à celle du serveur.
Elle ne passe donc pas par la sauvegarde R2 : la base est lue dans PostgreSQL,
les fichiers dans le bucket du site.

Le serveur peut écrire, jamais détruire ni relire :

- sa clé d'accès n'a pas le droit d'effacer une version, et chaque objet est posé
  sous un verrou de 30 jours que personne ne peut lever, propriétaire compris ;
- il ne détient que la clé publique de chiffrement. La clé privée est gardée
  hors ligne et n'est saisie que pour une vérification ou une restauration.

N'ayant pas le droit d'effacer, il laisse l'expiration au fournisseur, par des
règles portées par préfixe (voir docs/exploitation/copie-externe.md) :

    base/quotidien/iteag-<horodatage>.dump.age       35 jours
    base/mensuel/iteag-<mois>.dump.age               400 jours
    fichiers/objets/<mois>-<clé>/<empreinte>.age     70 jours
    fichiers/manifestes/<horodatage>.json.age        70 jours

Les fichiers sont recopiés en entier chaque mois, puis seulement s'ils changent :
une règle d'expiration ne sait pas qu'un fichier ancien est encore en service.
Leurs noms, qui peuvent porter une identité, ne figurent que dans le manifeste.

La copie doit rester gratuite : un envoi qui dépasserait l'espace offert (10 Go)
est refusé avant de partir, et une alerte prévient dès 80 %. L'offre limite aussi
les lectures à 2 500 par jour : les envois en nombre se contrôlent par la liste
du bucket, non fichier par fichier.

Sous-commandes : `base`, `fichiers`, `status`, `verify`, `restore-base`,
`restore-fichiers`. Aucun secret n'est affiché dans les journaux.
"""

from __future__ import annotations

import argparse
import base64
import getpass
import hashlib
import json
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path

import media_backup_r2 as medias_r2
import postgres_backup_r2 as postgres
from alerte_sentry import signaler

VERROU_JOURS = 30
QUOTIDIEN, MENSUEL = "base/quotidien/", "base/mensuel/"
OBJETS, MANIFESTES = "fichiers/objets/", "fichiers/manifestes/"
# Une semaine de marge sur les règles d'expiration du bucket.
EXPIRATION_JOURS = {QUOTIDIEN: 35 + 7, MENSUEL: 400 + 7, OBJETS: 70 + 7, MANIFESTES: 70 + 7}
PLAFOND_GO, SEUIL_ALERTE = 10, 0.8


def client_externe():
    import boto3
    from botocore.client import Config

    adresse, region = _point_d_acces()
    return boto3.client(
        "s3",
        endpoint_url=adresse,
        region_name=region,
        aws_access_key_id=_obligatoire("BACKUP_EXTERNE_ACCESS_KEY_ID"),
        aws_secret_access_key=_obligatoire("BACKUP_EXTERNE_SECRET_ACCESS_KEY"),
        config=Config(
            signature_version="s3v4",
            s3={"addressing_style": "path"},
            # Backblaze refuse les sommes de contrôle que boto3 ajoute d'office ;
            # l'intégrité est assurée par ContentMD5, puis par « age » à la lecture.
            request_checksum_calculation="when_required",
            response_checksum_validation="when_required",
        ),
    )


def _point_d_acces() -> tuple[str, str]:
    """Adresse et région. La console affiche l'adresse sans « https:// » : les deux sont admises."""
    hote = _obligatoire("BACKUP_EXTERNE_ENDPOINT_URL").removeprefix("https://").rstrip("/")
    region = re.fullmatch(r"s3\.([a-z0-9-]+)\.[a-z0-9.-]+", hote)
    if not region:
        raise RuntimeError("BACKUP_EXTERNE_ENDPOINT_URL doit ressembler à s3.<région>.backblazeb2.com.")
    return f"https://{hote}", region.group(1)


def _obligatoire(nom: str) -> str:
    valeur = os.environ.get(nom, "").strip()
    if not valeur:
        raise RuntimeError(f"Variable obligatoire absente : {nom}")
    return valeur


def _bucket() -> str:
    return _obligatoire("BACKUP_EXTERNE_BUCKET")


# ── Chiffrement ──


def _cle_publique() -> str:
    cle = _obligatoire("BACKUP_EXTERNE_CLE_PUBLIQUE")
    if "SECRET" in cle.upper():
        raise RuntimeError(
            "BACKUP_EXTERNE_CLE_PUBLIQUE contient la clé privée. Retirez-la et créez une nouvelle paire : "
            "celle-ci a été exposée."
        )
    if not re.fullmatch(r"age1[0-9a-z]+", cle):
        raise RuntimeError("BACKUP_EXTERNE_CLE_PUBLIQUE doit commencer par « age1 ».")
    return cle


def lire_cle_privee() -> str:
    """Lue au clavier sans écho, ou sur l'entrée standard : jamais en argument ni sur disque."""
    saisie = getpass.getpass("Clé privée (AGE-SECRET-KEY-…) : ") if sys.stdin.isatty() else sys.stdin.read()
    cle = re.search(r"AGE-SECRET-KEY-\S+", saisie)
    if not cle:
        raise RuntimeError("Aucune clé privée reçue : elle commence par « AGE-SECRET-KEY- ».")
    return cle.group()


def chiffrer(source: Path, destination: Path) -> None:
    commande = ["age", "--encrypt", "--recipient", _cle_publique(), "--output", str(destination), str(source)]
    # « age » répète un avertissement à chaque fichier : il noierait une vraie erreur.
    resultat = subprocess.run(commande, check=False, capture_output=True, text=True)
    if resultat.returncode != 0:
        raise RuntimeError(f"Le chiffrement a échoué : {resultat.stderr.strip()}")


def dechiffrer(source: Path, destination: Path, cle_privee: str) -> None:
    # « age » authentifie le contenu : une copie altérée ou tronquée est refusée.
    commande = ["age", "--decrypt", "--identity", "-", "--output", str(destination), str(source)]
    if subprocess.run(commande, input=cle_privee.encode(), check=False).returncode != 0:
        raise RuntimeError("Déchiffrement refusé : clé privée différente, ou copie altérée.")


# ── Écriture ──


def _deposer(depot, clair: Path, cle: str, *, genre: str = "application/octet-stream", relire: bool = True) -> int:
    """Chiffre, envoie sous verrou, puis contrôle la copie. Retourne sa taille."""
    chiffre = clair.with_name(f"{clair.name}.age")
    chiffrer(clair, chiffre)
    with chiffre.open("rb") as fichier:
        empreinte = hashlib.file_digest(fichier, lambda: hashlib.md5(usedforsecurity=False)).digest()
        fichier.seek(0)
        depot.put_object(
            Bucket=_bucket(),
            Key=cle,
            Body=fichier,
            ContentType="application/octet-stream",
            # Le fournisseur refuse un envoi dont le contenu ne correspond pas.
            ContentMD5=base64.b64encode(empreinte).decode(),
            Metadata={"type": genre},
            ObjectLockMode="COMPLIANCE",
            ObjectLockRetainUntilDate=datetime.now(UTC) + timedelta(days=VERROU_JOURS),
        )
    taille = chiffre.stat().st_size
    if relire:
        tete = depot.head_object(Bucket=_bucket(), Key=cle)
        if int(tete["ContentLength"]) != taille:
            raise RuntimeError(f"Copie incomplète : {cle}")
        if tete.get("ObjectLockMode") != "COMPLIANCE":
            raise RuntimeError(f"Copie sans verrou : {cle}. Activer « Object lock » sur le bucket.")
    return taille


def _controler_place(depot, a_envoyer: int) -> None:
    """Refuse un envoi qui sortirait de l'offre gratuite. Les versions masquées comptent aussi."""
    plafond = float(os.environ.get("BACKUP_EXTERNE_PLAFOND_GO") or PLAFOND_GO)
    pages = depot.get_paginator("list_object_versions").paginate(Bucket=_bucket())
    occupe = sum(version["Size"] for page in pages for version in page.get("Versions", []))
    total = (occupe + a_envoyer) / 10**9
    if total > plafond:
        raise RuntimeError(f"Copie externe refusée : {total:.1f} Go dépasseraient le plafond de {plafond:g} Go.")
    print(f"Espace externe : {total:.2f} Go sur {plafond:g}.", flush=True)
    if total > plafond * SEUIL_ALERTE:
        signaler(f"Copie externe : {total:.1f} Go occupés sur {plafond:g} Go gratuits", niveau="warning")


def _controler_expiration(depot, *prefixes: str) -> None:
    """Sans règle d'expiration, des données personnelles seraient gardées sans fin."""
    maintenant = datetime.now(UTC)
    for prefixe in prefixes:
        limite = maintenant - timedelta(days=EXPIRATION_JOURS[prefixe])
        echus = [objet for objet in medias_r2.lister(depot, _bucket(), prefixe) if objet["LastModified"] < limite]
        if echus:
            message = f"Copie externe : règle d'expiration absente — {len(echus)} objet(s) échu(s) sous {prefixe}"
            print(f"AVERTISSEMENT : {message}", file=sys.stderr, flush=True)
            signaler(message, niveau="warning")


def sauvegarder_base() -> None:
    depot, maintenant = client_externe(), datetime.now(UTC)
    _cle_publique()  # avant le dump : une configuration fausse se dit tout de suite
    quotidienne = f"{QUOTIDIEN}iteag-{maintenant:%Y%m%dT%H%M%SZ}.dump.age"
    mensuelle = f"{MENSUEL}iteag-{maintenant:%Y-%m}.dump.age"
    with tempfile.TemporaryDirectory(prefix="iteag-externe-") as dossier:
        dump = Path(dossier) / "iteag.dump"
        postgres.dumper(dump)
        archiver = not medias_r2.lister(depot, _bucket(), mensuelle)
        _controler_place(depot, dump.stat().st_size * (2 if archiver else 1))
        _deposer(depot, dump, quotidienne)
        if archiver:
            _deposer(depot, dump, mensuelle)
    _controler_expiration(depot, QUOTIDIEN, MENSUEL)
    print(f"OK — copie externe de la base : {quotidienne}", flush=True)


def _serie(maintenant: datetime) -> str:
    # Une nouvelle paire de clés ouvre une nouvelle série : l'ancienne clé peut
    # être oubliée sans rendre illisible une partie des fichiers du mois.
    return f"{OBJETS}{maintenant:%Y-%m}-{hashlib.sha256(_cle_publique().encode()).hexdigest()[:8]}/"


def sauvegarder_fichiers() -> None:
    medias, depot, maintenant = medias_r2.client_medias(), client_externe(), datetime.now(UTC)
    serie = _serie(maintenant)
    objets = medias_r2.lister(medias, medias_r2.bucket_medias())
    if not objets:
        raise RuntimeError("Le bucket des médias est vide : aucun manifeste n'est écrit.")
    presentes = {objet["Key"] for objet in medias_r2.lister(depot, _bucket(), serie)}

    def archive_de(cle: str, etag: str) -> str:
        version = etag.strip('"') + "/" + cle
        return f"{serie}{hashlib.sha256(version.encode()).hexdigest()}.age"

    _controler_place(
        depot, sum(objet["Size"] for objet in objets if archive_de(objet["Key"], objet["ETag"]) not in presentes)
    )
    lignes, tailles = [], {}
    with tempfile.TemporaryDirectory(prefix="iteag-externe-") as dossier:
        clair = Path(dossier) / "objet"
        for objet in objets:
            archive = archive_de(objet["Key"], objet["ETag"])
            if archive not in presentes:
                tete = medias_r2.telecharger(medias, objet["Key"], clair)
                if tete is None:
                    continue
                archive = archive_de(objet["Key"], tete["ETag"])
                genre = tete.get("ContentType") or "application/octet-stream"
                # Le premier envoi prouve le verrou ; la liste contrôlera les autres.
                tailles[archive] = _deposer(depot, clair, archive, genre=genre, relire=not tailles)
                if len(tailles) % 200 == 0:
                    print(f"  {len(tailles)} fichiers copiés…", flush=True)
            lignes.append({"cle": objet["Key"], "archive": archive})

        if tailles:
            recues = {objet["Key"]: objet["Size"] for objet in medias_r2.lister(depot, _bucket(), serie)}
            incompletes = [archive for archive, taille in tailles.items() if recues.get(archive) != taille]
            if incompletes:
                raise RuntimeError(f"{len(incompletes)} copie(s) incomplète(s), dont {incompletes[0]}")

        manifeste = Path(dossier) / "manifeste.json"
        manifeste.write_text(
            json.dumps({"cree_le": maintenant.isoformat(), "objets": lignes}, ensure_ascii=False), encoding="utf-8"
        )
        cle_manifeste = f"{MANIFESTES}{maintenant:%Y%m%dT%H%M%SZ}.json.age"
        _deposer(depot, manifeste, cle_manifeste, genre="application/json")
    _controler_expiration(depot, OBJETS, MANIFESTES)
    print(f"OK — copie externe des fichiers : {len(lignes)} au manifeste, {len(tailles)} nouvelle(s).", flush=True)


# ── Lecture ──


def _dernier(depot, prefixe: str) -> dict:
    # Le nom porte l'heure UTC : l'ordre alphabétique est l'ordre chronologique.
    objets = medias_r2.lister(depot, _bucket(), prefixe)
    if not objets:
        raise RuntimeError(f"Aucune copie externe sous {prefixe}")
    return max(objets, key=lambda objet: objet["Key"])


def statut(age_max: int) -> None:
    depot = client_externe()
    for nom, prefixe in (("base", QUOTIDIEN), ("fichiers", MANIFESTES)):
        dernier = _dernier(depot, prefixe)
        age = int((datetime.now(UTC) - dernier["LastModified"]).total_seconds())
        if age > age_max:
            raise RuntimeError(f"Copie externe trop ancienne — {nom} : {age} s (maximum {age_max} s).")
        print(f"OK — {nom} : {dernier['Key']} ({age} s).")


def _recuperer(depot, cle: str, destination: Path, cle_privee: str) -> str:
    """Télécharge et déchiffre une copie. Retourne son type de contenu d'origine."""
    chiffre = destination.with_name(f"{destination.name}.age")
    # Une seule lecture par copie : l'offre gratuite les compte.
    reponse = depot.get_object(Bucket=_bucket(), Key=cle)
    with reponse["Body"] as corps, chiffre.open("wb") as sortie:
        shutil.copyfileobj(corps, sortie, 1024 * 1024)
    dechiffrer(chiffre, destination, cle_privee)
    return reponse.get("Metadata", {}).get("type") or "application/octet-stream"


def _manifeste(depot, cle: str | None, dossier: Path, cle_privee: str) -> tuple[str, list[dict]]:
    cle = cle or _dernier(depot, MANIFESTES)["Key"]
    destination = dossier / "manifeste.json"
    _recuperer(depot, cle, destination, cle_privee)
    return cle, json.loads(destination.read_text(encoding="utf-8"))["objets"]


def verifier(echantillon: int, cle_privee: str) -> None:
    """Prouve que la clé privée gardée hors ligne ouvre bien les copies du jour."""
    depot = client_externe()
    with tempfile.TemporaryDirectory(prefix="iteag-externe-") as nom:
        dossier = Path(nom)
        dump, cle_dump = dossier / "iteag.dump", _dernier(depot, QUOTIDIEN)["Key"]
        _recuperer(depot, cle_dump, dump, cle_privee)
        subprocess.run(["pg_restore", "--list", str(dump)], check=True, stdout=subprocess.DEVNULL)
        print(f"OK — base lisible : {cle_dump}", flush=True)

        cle, lignes = _manifeste(depot, None, dossier, cle_privee)
        presentes = {objet["Key"] for objet in medias_r2.lister(depot, _bucket(), OBJETS)}
        manquantes = sum(ligne["archive"] not in presentes for ligne in lignes)
        if manquantes:
            raise RuntimeError(f"{manquantes} copie(s) absente(s) sur {len(lignes)}.")
        relues = lignes if echantillon <= 0 else random.sample(lignes, min(echantillon, len(lignes)))  # noqa: S311
        for ligne in relues:
            _recuperer(depot, ligne["archive"], dossier / "objet", cle_privee)
    print(f"OK — {len(lignes)} fichiers présents, {len(relues)} relu(s) et intact(s) : {cle}", flush=True)


def restaurer_base(cle: str | None, cible: str, supprimer_apres: bool, autoriser: bool, cle_privee: str) -> None:
    postgres.refuser_base_en_service(cible, autoriser)
    depot = client_externe()
    cle = cle or _dernier(depot, QUOTIDIEN)["Key"]
    with tempfile.TemporaryDirectory(prefix="iteag-externe-") as dossier:
        dump = Path(dossier) / "iteag.dump"
        # Déchiffré avant de toucher à la base : une mauvaise clé ne détruit rien.
        _recuperer(depot, cle, dump, cle_privee)
        print(f"Copie déchiffrée : {cle}", flush=True)
        postgres.restaurer_archive(dump, cible, supprimer_apres)


def restaurer_fichiers(cle: str | None, cible: str, ecraser: bool, autoriser: bool, cle_privee: str) -> None:
    medias_r2.refuser_bucket_en_service(cible, autoriser)
    medias, depot = medias_r2.client_medias(), client_externe()
    remis, perdus = 0, []
    with tempfile.TemporaryDirectory(prefix="iteag-externe-") as nom:
        dossier = Path(nom)
        cle, lignes = _manifeste(depot, cle, dossier, cle_privee)
        copies = {objet["Key"] for objet in medias_r2.lister(depot, _bucket(), OBJETS)}
        presents = set() if ecraser else {objet["Key"] for objet in medias_r2.lister(medias, cible)}
        for ligne in lignes:
            if ligne["cle"] in presents:
                continue
            if ligne["archive"] not in copies:
                # Une reprise rend tout ce qui peut l'être, puis dit ce qui manque.
                perdus.append(ligne["cle"])
                continue
            genre = _recuperer(depot, ligne["archive"], dossier / "objet", cle_privee)
            medias.upload_file(str(dossier / "objet"), cible, ligne["cle"], ExtraArgs={"ContentType": genre})
            remis += 1
    deja = len(lignes) - remis - len(perdus)
    print(f"{remis} fichier(s) remis dans {cible} depuis {cle}, {deja} déjà là.", flush=True)
    if perdus:
        raise RuntimeError(f"{len(perdus)} fichier(s) sans copie, dont {perdus[0]}")


def main() -> int:
    analyseur = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sous = analyseur.add_subparsers(dest="commande", required=True)
    sous.add_parser("base", help="Copier la base, chiffrée.")
    sous.add_parser("fichiers", help="Copier les fichiers nouveaux ou modifiés, chiffrés.")
    etat = sous.add_parser("status", help="Vérifier la fraîcheur des copies.")
    etat.add_argument("--max-age", type=int, default=36 * 3600, help="Âge maximal en secondes.")
    controle = sous.add_parser("verify", help="Ouvrir les dernières copies avec la clé privée.")
    controle.add_argument("--sample", type=int, default=20, help="Nombre de fichiers relus ; 0 pour tous.")
    reprise = sous.add_parser("restore-base", help="Restaurer la base (clé privée demandée).")
    reprise.add_argument("--key", default=None, help="Copie précise ; par défaut, la dernière quotidienne.")
    reprise.add_argument("--target-db", required=True)
    reprise.add_argument("--drop-after", action="store_true", help="Supprimer la base cible après vérification.")
    reprise.add_argument("--allow-production", action="store_true", help="Autoriser la base en service.")
    remise = sous.add_parser("restore-fichiers", help="Remettre les fichiers (clé privée demandée).")
    remise.add_argument("--manifest", default=None, help="Manifeste précis ; par défaut, le dernier.")
    remise.add_argument("--target-bucket", required=True)
    remise.add_argument("--overwrite", action="store_true", help="Remplacer aussi les fichiers déjà présents.")
    remise.add_argument("--allow-production", action="store_true", help="Autoriser le bucket en service.")

    options = analyseur.parse_args()
    try:
        if options.commande == "base":
            sauvegarder_base()
        elif options.commande == "fichiers":
            sauvegarder_fichiers()
        elif options.commande == "status":
            statut(options.max_age)
        elif options.commande == "verify":
            verifier(options.sample, lire_cle_privee())
        elif options.commande == "restore-base":
            restaurer_base(
                options.key, options.target_db, options.drop_after, options.allow_production, lire_cle_privee()
            )
        else:
            restaurer_fichiers(
                options.manifest,
                options.target_bucket,
                options.overwrite,
                options.allow_production,
                lire_cle_privee(),
            )
        return 0
    except Exception as erreur:
        print(f"ERREUR — {type(erreur).__name__} : {erreur}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

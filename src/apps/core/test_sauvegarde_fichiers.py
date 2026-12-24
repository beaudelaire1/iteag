"""La sauvegarde des fichiers : ce qu'elle garde, ce qu'elle oublie, ce qu'elle refuse.

Les scripts tournent dans un conteneur sans Django. Un faux R2 en mémoire tient
ici le rôle des deux buckets, avec le comportement qui compte : lister, copier,
écraser, supprimer.
"""

import hashlib
import importlib.util
import io
import json
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
SITE, COPIE = "medias", "sauvegardes"


def _charger(nom):
    spec = importlib.util.spec_from_file_location(nom, SCRIPTS / f"{nom}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[nom] = module
    spec.loader.exec_module(module)
    return module


class Introuvable(Exception):
    response = {"Error": {"Code": "404"}}


class FauxR2:
    def __init__(self):
        self.buckets = {SITE: {}, COPIE: {}}
        self.envois = 0

    def poser(self, bucket, cle, contenu, *, jours=0, metadonnees=None, genre="application/pdf"):
        self.buckets[bucket][cle] = {
            "contenu": contenu,
            "ETag": f'"{hashlib.md5(contenu, usedforsecurity=False).hexdigest()}"',
            "LastModified": datetime.now(UTC) - timedelta(days=jours),
            "Metadata": metadonnees or {},
            "ContentType": genre,
        }

    def vieillir(self, bucket, jours):
        for objet in self.buckets[bucket].values():
            objet["LastModified"] -= timedelta(days=jours)

    def _lire(self, bucket, cle):
        try:
            return self.buckets[bucket][cle]
        except KeyError:
            raise Introuvable(cle) from None

    def get_paginator(self, _operation):
        return self

    def paginate(self, *, Bucket, Prefix=""):  # noqa: N803 — signature de boto3
        yield {
            "Contents": [
                {"Key": cle, "Size": len(o["contenu"]), "ETag": o["ETag"], "LastModified": o["LastModified"]}
                for cle, o in sorted(self.buckets[Bucket].items())
                if cle.startswith(Prefix)
            ]
        }

    def head_object(self, *, Bucket, Key):  # noqa: N803
        objet = self._lire(Bucket, Key)
        return {**objet, "ContentLength": len(objet["contenu"])}

    def get_object(self, *, Bucket, Key):  # noqa: N803
        objet = self._lire(Bucket, Key)
        return {**objet, "Body": io.BytesIO(objet["contenu"]), "ContentLength": len(objet["contenu"])}

    def put_object(self, *, Bucket, Key, Body, ContentType):  # noqa: N803
        self.poser(Bucket, Key, Body, genre=ContentType)

    def download_file(self, bucket, cle, chemin):
        Path(chemin).write_bytes(self._lire(bucket, cle)["contenu"])

    def upload_file(self, chemin, bucket, cle, ExtraArgs):  # noqa: N803
        self.envois += 1
        self.poser(
            bucket,
            cle,
            Path(chemin).read_bytes(),
            metadonnees=ExtraArgs.get("Metadata"),
            genre=ExtraArgs["ContentType"],
        )

    def delete_objects(self, *, Bucket, Delete):  # noqa: N803
        for objet in Delete["Objects"]:
            self.buckets[Bucket].pop(objet["Key"], None)
        return {}


@pytest.fixture
def alerte(monkeypatch):
    monkeypatch.delenv("SENTRY_DSN", raising=False)
    return _charger("alerte_sentry")


@pytest.fixture
def r2(monkeypatch):
    faux = FauxR2()
    faux.poser(SITE, "candidatures/identite/cni.pdf", b"identite")
    faux.poser(SITE, "documents/releve.pdf", b"releve v1")
    monkeypatch.setenv("AWS_STORAGE_BUCKET_NAME", SITE)
    monkeypatch.setenv("BACKUP_R2_BUCKET", COPIE)
    return faux


@pytest.fixture
def sauvegarde(r2, alerte, monkeypatch):
    module = _charger("media_backup_r2")
    monkeypatch.setattr(module, "client_medias", lambda: r2)
    monkeypatch.setattr(module, "client_sauvegarde", lambda: r2)
    alertes = []
    monkeypatch.setattr(module, "signaler", alertes.append)
    module.alertes = alertes

    # Deux passages dans la même seconde auraient le même manifeste.
    instants = iter(datetime.now(UTC) + timedelta(seconds=rang) for rang in range(1000))

    class Horloge(datetime):
        @classmethod
        def now(cls, tz=None):
            return next(instants)

    monkeypatch.setattr(module, "datetime", Horloge)
    return module


def _copies(r2):
    return sorted(cle.split("/", 3)[3] for cle in r2.buckets[COPIE] if cle.startswith("media/objets/"))


def _manifestes(r2):
    return sorted(cle for cle in r2.buckets[COPIE] if cle.startswith("media/manifestes/"))


class TestCeQuiEstCopie:
    def test_tout_est_copie_puis_seulement_le_nouveau(self, r2, sauvegarde):
        sauvegarde.sauvegarder()
        assert _copies(r2) == ["candidatures/identite/cni.pdf", "documents/releve.pdf"]
        assert r2.envois == 2

        r2.poser(SITE, "lms/copie.pdf", b"copie")
        sauvegarde.sauvegarder()

        assert r2.envois == 3
        assert len(_manifestes(r2)) == 2

    def test_un_fichier_ecrase_garde_ses_deux_versions(self, r2, sauvegarde):
        sauvegarde.sauvegarder()
        premier = _manifestes(r2)[0]
        r2.poser(SITE, "documents/releve.pdf", b"contenu malveillant")
        sauvegarde.sauvegarder()

        assert _copies(r2).count("documents/releve.pdf") == 2

        sauvegarde.restaurer(premier, SITE, ecraser=True, autoriser_production=True)
        assert r2.buckets[SITE]["documents/releve.pdf"]["contenu"] == b"releve v1"

    def test_un_fichier_ecrase_pendant_sa_copie_garde_la_bonne_empreinte(self, r2, sauvegarde, monkeypatch):
        """Même taille, autre contenu : seule l'empreinte distingue les versions."""

        def puis_ecraser(lecture):
            def lire(*args, **kwargs):
                reponse = lecture(*args, **kwargs)
                if {SITE, "documents/releve.pdf"} <= {*args, *kwargs.values()}:
                    r2.poser(SITE, "documents/releve.pdf", b"releve v2")
                return reponse

            return lire

        for methode in ("head_object", "get_object", "download_file"):
            monkeypatch.setattr(r2, methode, puis_ecraser(getattr(r2, methode)))

        sauvegarde.sauvegarder()

        copies = {cle: o["contenu"] for cle, o in r2.buckets[COPIE].items() if cle.startswith("media/objets/")}
        assert len(copies) == 2
        for cle, contenu in copies.items():
            assert cle.split("/")[2] == hashlib.md5(contenu, usedforsecurity=False).hexdigest()

    def test_un_bucket_vide_est_une_anomalie_pas_une_sauvegarde(self, r2, sauvegarde):
        r2.buckets[SITE].clear()
        with pytest.raises(RuntimeError, match="vide"):
            sauvegarde.sauvegarder()
        assert _manifestes(r2) == []

    def test_la_disparition_de_la_moitie_des_fichiers_alerte(self, r2, sauvegarde):
        for rang in range(4):
            r2.poser(SITE, f"lms/{rang}.pdf", b"copie")
        sauvegarde.sauvegarder()
        assert sauvegarde.alertes == []
        point = _manifestes(r2)[-1]
        for rang in range(4):
            del r2.buckets[SITE][f"lms/{rang}.pdf"]

        sauvegarde.sauvegarder()

        assert len(sauvegarde.alertes) == 1
        assert point in sauvegarde.alertes[0]


class TestLaPurge:
    def test_un_fichier_supprime_reste_recuperable_puis_expire(self, r2, sauvegarde):
        sauvegarde.sauvegarder()
        del r2.buckets[SITE]["candidatures/identite/cni.pdf"]

        r2.vieillir(COPIE, 34)
        sauvegarde.sauvegarder()
        assert "candidatures/identite/cni.pdf" in _copies(r2)

        r2.vieillir(COPIE, 2)
        sauvegarde.sauvegarder()
        assert _copies(r2) == ["documents/releve.pdf"]

    def test_un_fichier_toujours_en_service_n_expire_jamais(self, r2, sauvegarde):
        sauvegarde.sauvegarder()
        r2.vieillir(COPIE, 4000)
        sauvegarde.sauvegarder()

        assert len(_copies(r2)) == 2
        assert len(_manifestes(r2)) == 1

    def test_la_purge_ne_touche_pas_aux_sauvegardes_de_la_base(self, r2, sauvegarde):
        r2.poser(COPIE, "postgres/monthly/2026/iteag-2026-01.dump", b"dump", jours=300)
        sauvegarde.sauvegarder()
        assert "postgres/monthly/2026/iteag-2026-01.dump" in r2.buckets[COPIE]


class TestLaRestauration:
    def test_elle_remet_les_fichiers_perdus_et_laisse_les_autres(self, r2, sauvegarde):
        sauvegarde.sauvegarder()
        del r2.buckets[SITE]["candidatures/identite/cni.pdf"]
        r2.poser(SITE, "documents/releve.pdf", b"releve v2")

        sauvegarde.restaurer(None, SITE, ecraser=False, autoriser_production=True)

        assert r2.buckets[SITE]["candidatures/identite/cni.pdf"]["contenu"] == b"identite"
        assert r2.buckets[SITE]["candidatures/identite/cni.pdf"]["ContentType"] == "application/pdf"
        assert r2.buckets[SITE]["documents/releve.pdf"]["contenu"] == b"releve v2"

    def test_elle_refuse_le_bucket_en_service_sans_accord_explicite(self, sauvegarde):
        with pytest.raises(RuntimeError, match="bucket en service"):
            sauvegarde.restaurer(None, SITE, ecraser=False, autoriser_production=False)

    def test_une_copie_alteree_est_detectee(self, r2, sauvegarde):
        sauvegarde.sauvegarder()
        cle = next(cle for cle in r2.buckets[COPIE] if cle.endswith("cni.pdf"))
        r2.buckets[COPIE][cle]["contenu"] = b"IDENTITE"

        with pytest.raises(RuntimeError, match="altérée"):
            sauvegarde.verifier(0)

    def test_une_copie_absente_est_detectee(self, r2, sauvegarde):
        sauvegarde.sauvegarder()
        del r2.buckets[COPIE][next(cle for cle in r2.buckets[COPIE] if cle.endswith("cni.pdf"))]

        with pytest.raises(RuntimeError, match="absente"):
            sauvegarde.verifier(1)


def test_les_deux_buckets_doivent_etre_distincts(sauvegarde, monkeypatch):
    monkeypatch.setenv("BACKUP_R2_BUCKET", SITE)
    with pytest.raises(RuntimeError, match="distinct"):
        sauvegarde.sauvegarder()


class TestLePlanificateur:
    @pytest.fixture
    def planificateur(self, alerte, monkeypatch):
        _charger("alerte_healthchecks")
        module = _charger("postgres_backup_scheduler")
        module.journal, module.pointages = [], []
        module.maintenant = datetime(2026, 12, 23, 3, 0, 1, tzinfo=UTC)  # un mercredi
        monkeypatch.setenv("BACKUP_TIMEZONE", "UTC")
        monkeypatch.setattr(module, "_maintenant", lambda: module.maintenant)
        monkeypatch.setattr(module, "signaler", lambda message: module.journal.append("alerte"))
        monkeypatch.setattr(module, "pointer", lambda statut, _id=None: module.journal.append(statut) or "id")

        monkeypatch.setattr(
            module, "pointer_etape", lambda controle, reussie: module.pointages.append((controle, reussie))
        )

        def dormir(secondes):
            module.maintenant += timedelta(seconds=secondes)

        monkeypatch.setattr(module.time, "sleep", dormir)
        return module

    @staticmethod
    def _resultats(planificateur, monkeypatch, en_echec):
        """`en_echec(script, passage)` décide du sort de chaque lancement."""
        lances = []

        def lancer(commande, check):
            script = Path(commande[1]).name
            lances.append(script)
            code = int(en_echec(script, lances.count(script)))
            return type("Resultat", (), {"returncode": code})

        monkeypatch.setattr(planificateur.subprocess, "run", lancer)
        return lances

    def test_une_nuit_normale_sauve_la_base_puis_les_fichiers(self, planificateur, monkeypatch):
        lances = self._resultats(planificateur, monkeypatch, lambda *_: False)
        planificateur._passage()
        assert lances == ["postgres_backup_r2.py", "media_backup_r2.py"]
        assert planificateur.journal == ["in_progress", "ok"]

    def test_le_dimanche_eprouve_aussi_la_restauration(self, planificateur):
        dimanche = planificateur.maintenant + timedelta(days=4)
        nom, commande, _ = planificateur._etapes(dimanche)[-1]
        assert nom == "test de restauration"
        # Jamais la base en service, et rien ne reste derrière.
        assert commande[commande.index("--target-db") + 1] == "iteag_restore_test"
        assert "--drop-after" in commande
        assert "--allow-production" not in commande

    def test_un_echec_alerte_et_seule_l_etape_fautive_est_reprise(self, planificateur, monkeypatch):
        lances = self._resultats(
            planificateur, monkeypatch, lambda script, passage: script == "media_backup_r2.py" and passage == 1
        )
        planificateur._passage()
        assert lances == ["postgres_backup_r2.py", "media_backup_r2.py", "media_backup_r2.py"]
        assert planificateur.journal == ["in_progress", "alerte", "error", "ok"]
        assert planificateur.pointages == [("iteag-base", True), ("iteag-fichiers", False), ("iteag-fichiers", True)]

    def test_la_copie_externe_est_inactive_sans_ses_cles(self, planificateur):
        assert [etape.controle for etape in planificateur._etapes(planificateur.maintenant)] == [
            "iteag-base",
            "iteag-fichiers",
        ]

    def test_une_seule_cle_saisie_suffit_a_l_activer(self, planificateur, monkeypatch):
        """Une saisie incomplète doit échouer et alerter, pas laisser croire à une copie."""
        monkeypatch.setenv("BACKUP_EXTERNE_BUCKET", "copies")
        assert [etape.controle for etape in planificateur._etapes(planificateur.maintenant)][2:] == [
            "iteag-externe-base",
            "iteag-externe-fichiers",
        ]

    def test_une_panne_durable_ne_bloque_pas_la_nuit_suivante(self, planificateur, monkeypatch):
        self._resultats(planificateur, monkeypatch, lambda script, _: script == "media_backup_r2.py")
        debut = planificateur.maintenant

        planificateur._passage()

        assert planificateur.maintenant < debut + timedelta(days=1)


class TestLAlerte:
    def test_l_enveloppe_atteint_le_bon_projet(self, alerte, monkeypatch):
        envois = []

        class Connexion:
            def __init__(self, hote, port, timeout):
                self.hote = hote

            def request(self, methode, chemin, body, headers):
                envois.append((self.hote, methode, chemin, body.decode().splitlines(), headers))

            def getresponse(self):
                return type("Reponse", (), {"status": 200})

            def close(self):
                pass

        monkeypatch.setattr(alerte.http.client, "HTTPSConnection", Connexion)
        monkeypatch.setenv("SENTRY_DSN", "https://cle@o1.ingest.example/42")

        assert alerte.signaler("Sauvegarde en échec : fichiers — code 1") is True
        alerte.pointer("ok")

        hote, methode, chemin, (_entete, genre, contenu), entetes = envois[0]
        assert (hote, methode, chemin) == ("o1.ingest.example", "POST", "/api/42/envelope/")
        assert "sentry_key=cle" in entetes["X-Sentry-Auth"]
        assert json.loads(genre) == {"type": "event"}
        assert "fichiers" in json.loads(contenu)["message"]["formatted"]
        pointage = json.loads(envois[1][3][2])
        assert pointage["status"] == "ok"
        assert pointage["monitor_config"]["schedule"]["value"] == "0 3 * * *"

    def test_une_panne_de_sentry_ne_fait_pas_echouer_la_sauvegarde(self, alerte, monkeypatch):
        def en_panne(*_args, **_options):
            raise OSError("réseau")

        monkeypatch.setattr(alerte.http.client.HTTPSConnection, "request", en_panne)
        monkeypatch.setenv("SENTRY_DSN", "https://cle@o1.ingest.example/42")
        assert alerte.signaler("test") is False

    def test_sans_dsn_rien_n_est_envoye(self, alerte):
        assert alerte.signaler("test") is False


def test_les_cles_de_sauvegarde_n_atteignent_que_le_conteneur_de_sauvegarde():
    compose = (SCRIPTS.parent / "docker-compose.prod.yml").read_text(encoding="utf-8")
    application = compose[: compose.index("\nservices:")]
    service = compose[compose.index("\n  backup:") : compose.index("\n  redis:")]

    assert 'BACKUP_R2_ACCESS_KEY_ID: ""' in application
    assert 'BACKUP_R2_SECRET_ACCESS_KEY: ""' in application
    assert "env_file:" not in service
    for secret in ("DJANGO_SECRET_KEY", "EMAIL_HOST_PASSWORD", "BUNNY_"):
        assert secret not in service

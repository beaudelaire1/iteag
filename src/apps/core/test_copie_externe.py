"""La troisième copie : chiffrée, verrouillée, indépendante du premier fournisseur.

Le vrai chiffrement est éprouvé par la CI dans l'image de sauvegarde, seule à
contenir « age ». Ici, un chiffrement factice garde les propriétés qui comptent :
illisible sans la bonne clé, et refusé avec une autre.
"""

import base64
import hashlib
import io
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import ModuleType

import pytest

from apps.core.test_sauvegarde_fichiers import SCRIPTS, SITE, FauxR2, _charger

EXTERNE = "externe"
PUBLIQUE, PRIVEE = "age1essai", "AGE-SECRET-KEY-1ESSAI"


class FauxFournisseur(FauxR2):
    """Exige l'empreinte de l'envoi et n'offre aucune suppression."""

    verrou_actif = True
    tronquer = None

    def __init__(self):
        super().__init__()
        self.lectures = 0
        self.buckets[EXTERNE] = {}

    def put_object(self, *, Bucket, Key, Body, ContentMD5, Metadata, ObjectLockMode, **options):  # noqa: N803
        contenu = Body.read()
        assert base64.b64decode(ContentMD5) == hashlib.md5(contenu, usedforsecurity=False).digest()
        self.envois += 1
        self.poser(Bucket, Key, contenu[:-1] if self.envois == self.tronquer else contenu, metadonnees=Metadata)
        if self.verrou_actif:
            self.buckets[Bucket][Key]["ObjectLockMode"] = ObjectLockMode
        self.buckets[Bucket][Key]["fin_verrou"] = options["ObjectLockRetainUntilDate"]

    def head_object(self, *, Bucket, Key):  # noqa: N803
        self.lectures += Bucket == EXTERNE
        return super().head_object(Bucket=Bucket, Key=Key)

    def get_object(self, *, Bucket, Key):  # noqa: N803
        self.lectures += Bucket == EXTERNE
        return super().get_object(Bucket=Bucket, Key=Key)

    def paginate(self, **options):
        for page in super().paginate(**options):
            yield {**page, "Versions": page["Contents"]}

    def delete_objects(self, **_options):
        raise AssertionError("La clé du serveur n'a pas le droit d'effacer.")


@pytest.fixture
def depot(monkeypatch):
    faux = FauxFournisseur()
    faux.poser(SITE, "candidatures/identite/cni-dupont.pdf", b"identite")
    faux.poser(SITE, "documents/releve.pdf", b"releve v1", genre="application/x-releve")
    monkeypatch.setenv("AWS_STORAGE_BUCKET_NAME", SITE)
    monkeypatch.setenv("BACKUP_EXTERNE_BUCKET", EXTERNE)
    monkeypatch.setenv("BACKUP_EXTERNE_CLE_PUBLIQUE", PUBLIQUE)
    monkeypatch.setenv("POSTGRES_PASSWORD", "essai")
    monkeypatch.setenv("POSTGRES_DB", "iteag")
    return faux


@pytest.fixture
def externe(depot, monkeypatch):
    # boto3 n'est installé qu'en production ; seuls ses noms servent à l'import.
    for nom, attribut in (
        ("boto3", None),
        ("botocore", None),
        ("botocore.client", "Config"),
        ("botocore.exceptions", "ClientError"),
    ):
        module = ModuleType(nom)
        if attribut:
            setattr(module, attribut, type(attribut, (Exception,), {}))
        monkeypatch.setitem(sys.modules, nom, module)
    for nom in ("alerte_sentry", "media_backup_r2", "postgres_backup_r2"):
        _charger(nom)
    module = _charger("copie_externe")
    monkeypatch.setattr(module, "client_externe", lambda: depot)
    monkeypatch.setattr(module.medias_r2, "client_medias", lambda: depot)
    monkeypatch.setattr(module.postgres, "dumper", lambda chemin: chemin.write_bytes(b"dump de la base"))

    module.alertes = []
    monkeypatch.setattr(module, "signaler", lambda message, niveau: module.alertes.append(message))

    def chiffrer(source, destination):
        destination.write_bytes(b"chiffre:" + source.read_bytes()[::-1])

    def dechiffrer(source, destination, cle_privee):
        contenu = source.read_bytes()
        if cle_privee != PRIVEE or not contenu.startswith(b"chiffre:"):
            raise RuntimeError("Déchiffrement refusé")
        destination.write_bytes(contenu.removeprefix(b"chiffre:")[::-1])

    module.vrais = (module.chiffrer, module.dechiffrer)
    monkeypatch.setattr(module, "chiffrer", chiffrer)
    monkeypatch.setattr(module, "dechiffrer", dechiffrer)

    module.maintenant = datetime.now(UTC).replace(day=10, hour=3, minute=0, second=0, microsecond=0)

    class Horloge(datetime):
        @classmethod
        def now(cls, tz=None):
            # Deux passages dans la même seconde auraient le même manifeste.
            module.maintenant += timedelta(seconds=1)
            return module.maintenant

    monkeypatch.setattr(module, "datetime", Horloge)
    return module


def _cles(depot, prefixe=""):
    return sorted(cle for cle in depot.buckets[EXTERNE] if cle.startswith(prefixe))


class TestCeQuiPart:
    def test_ni_contenu_ni_nom_de_fichier_n_est_lisible(self, depot, externe):
        externe.sauvegarder_base()
        externe.sauvegarder_fichiers()

        assert len(_cles(depot, "fichiers/objets/")) == 2
        for cle, objet in depot.buckets[EXTERNE].items():
            assert "dupont" not in cle
            assert objet["contenu"].startswith(b"chiffre:")
            assert b"dupont" not in objet["contenu"]
            assert "dupont" not in str(objet["Metadata"])

    def test_chaque_copie_est_verrouillee(self, depot, externe):
        externe.sauvegarder_base()
        externe.sauvegarder_fichiers()
        for objet in depot.buckets[EXTERNE].values():
            assert objet["ObjectLockMode"] == "COMPLIANCE"
            assert timedelta(days=29) < objet["fin_verrou"] - externe.maintenant <= timedelta(days=30)

    def test_un_bucket_sans_verrou_est_refuse(self, depot, externe):
        depot.verrou_actif = False
        with pytest.raises(RuntimeError, match="sans verrou"):
            externe.sauvegarder_base()

    def test_la_base_part_meme_si_cloudflare_est_perdu(self, depot, externe, monkeypatch):
        def perdu():
            raise OSError("compte suspendu")

        monkeypatch.setattr(externe.medias_r2, "client_medias", perdu)
        monkeypatch.setattr(externe.medias_r2, "client_sauvegarde", perdu)
        monkeypatch.setattr(externe.postgres, "_r2", perdu)
        externe.sauvegarder_base()
        assert len(_cles(depot, "base/")) == 2

    def test_l_archive_mensuelle_n_est_posee_qu_une_fois(self, depot, externe):
        externe.sauvegarder_base()
        externe.sauvegarder_base()
        assert len(_cles(depot, "base/quotidien/")) == 2
        assert len(_cles(depot, "base/mensuel/")) == 1


class TestLesFichiers:
    def test_seul_le_nouveau_circule_dans_le_mois(self, depot, externe):
        externe.sauvegarder_fichiers()
        assert depot.envois == 3  # deux fichiers et le manifeste
        depot.poser(SITE, "lms/copie.pdf", b"copie")
        externe.sauvegarder_fichiers()
        assert depot.envois == 5

    def test_chaque_mois_recopie_tout(self, depot, externe):
        """Sans cela, la règle d'expiration effacerait des fichiers en service."""
        externe.sauvegarder_fichiers()
        externe.maintenant += timedelta(days=31)
        externe.sauvegarder_fichiers()
        assert len(_cles(depot, "fichiers/objets/")) == 4

    def test_une_nouvelle_paire_de_cles_recopie_tout(self, depot, externe, monkeypatch):
        externe.sauvegarder_fichiers()
        monkeypatch.setenv("BACKUP_EXTERNE_CLE_PUBLIQUE", "age1nouvelle")
        externe.sauvegarder_fichiers()
        assert len(_cles(depot, "fichiers/objets/")) == 4

    def test_un_bucket_vide_est_une_anomalie(self, depot, externe):
        depot.buckets[SITE].clear()
        with pytest.raises(RuntimeError, match="vide"):
            externe.sauvegarder_fichiers()
        assert _cles(depot) == []

    def test_l_absence_de_regle_d_expiration_alerte(self, depot, externe):
        externe.sauvegarder_fichiers()
        assert externe.alertes == []
        depot.vieillir(EXTERNE, 120)
        externe.sauvegarder_fichiers()
        assert any("fichiers/objets/" in alerte for alerte in externe.alertes)


class TestLaGratuite:
    @pytest.mark.parametrize("etape", ["sauvegarder_base", "sauvegarder_fichiers"])
    def test_rien_ne_part_au_dela_du_plafond(self, depot, externe, monkeypatch, etape):
        monkeypatch.setenv("BACKUP_EXTERNE_PLAFOND_GO", "0.00000001")  # 10 octets
        with pytest.raises(RuntimeError, match="plafond"):
            getattr(externe, etape)()
        assert depot.envois == 0

    def test_ce_qui_est_deja_copie_ne_compte_qu_une_fois(self, depot, externe, monkeypatch):
        externe.sauvegarder_fichiers()
        occupe = sum(len(o["contenu"]) for o in depot.buckets[EXTERNE].values())
        monkeypatch.setenv("BACKUP_EXTERNE_PLAFOND_GO", str((occupe + 1) / 10**9))
        externe.sauvegarder_fichiers()

    def test_une_alerte_previent_avant_le_plafond(self, depot, externe, monkeypatch):
        envoi = 2 * len(b"dump de la base")
        monkeypatch.setenv("BACKUP_EXTERNE_PLAFOND_GO", str(envoi * 1.1 / 10**9))
        externe.sauvegarder_base()
        assert any("gratuits" in alerte for alerte in externe.alertes)

    def test_dix_gigaoctets_par_defaut(self, depot, externe, monkeypatch):
        monkeypatch.delenv("BACKUP_EXTERNE_PLAFOND_GO", raising=False)
        externe._controler_place(depot, 7 * 10**9)
        assert externe.alertes == []
        with pytest.raises(RuntimeError, match="10 Go"):
            externe._controler_place(depot, 11 * 10**9)


class TestLesLecturesComptees:
    """L'offre gratuite s'arrête à 2 500 lectures par jour, pour 2 600 fichiers."""

    @pytest.fixture
    def cinquante(self, depot):
        for numero in range(48):
            depot.poser(SITE, f"lms/{numero}.pdf", f"copie {numero}".encode())
        return depot

    def test_une_copie_complete_ne_relit_pas_chaque_fichier(self, cinquante, externe):
        externe.sauvegarder_fichiers()
        assert cinquante.envois == 51
        assert cinquante.lectures == 2  # le premier fichier et le manifeste

    def test_une_restauration_lit_chaque_copie_une_seule_fois(self, cinquante, externe):
        externe.sauvegarder_fichiers()
        cinquante.buckets[SITE].clear()
        cinquante.lectures = 0
        externe.restaurer_fichiers(None, SITE, False, True, PRIVEE)
        assert cinquante.lectures == 51

    def test_une_copie_tronquee_est_vue_sans_etre_relue(self, cinquante, externe):
        cinquante.tronquer = 7
        with pytest.raises(RuntimeError, match="1 copie"):
            externe.sauvegarder_fichiers()
        assert _cles(cinquante, "fichiers/manifestes/") == []


class TestLePointDAcces:
    @pytest.mark.parametrize(
        "saisie", ["s3.eu-central-003.backblazeb2.com", "https://s3.eu-central-003.backblazeb2.com/"]
    )
    def test_la_region_se_lit_dans_l_adresse(self, externe, monkeypatch, saisie):
        monkeypatch.setenv("BACKUP_EXTERNE_ENDPOINT_URL", saisie)
        assert externe._point_d_acces() == ("https://s3.eu-central-003.backblazeb2.com", "eu-central-003")

    @pytest.mark.parametrize("saisie", ["", "http://s3.eu-central-003.backblazeb2.com", "backblaze.com/b2"])
    def test_une_adresse_fausse_est_refusee(self, externe, monkeypatch, saisie):
        monkeypatch.setenv("BACKUP_EXTERNE_ENDPOINT_URL", saisie)
        with pytest.raises(RuntimeError, match="ENDPOINT_URL"):
            externe._point_d_acces()


class TestLaReprise:
    def test_les_fichiers_reviennent_avec_leur_nom_et_leur_type(self, depot, externe):
        externe.sauvegarder_fichiers()
        attendu = {cle: (o["contenu"], o["ContentType"]) for cle, o in depot.buckets[SITE].items()}
        depot.buckets[SITE].clear()

        externe.restaurer_fichiers(None, SITE, False, True, PRIVEE)

        assert {cle: (o["contenu"], o["ContentType"]) for cle, o in depot.buckets[SITE].items()} == attendu

    def test_elle_laisse_les_fichiers_presents(self, depot, externe):
        externe.sauvegarder_fichiers()
        depot.poser(SITE, "documents/releve.pdf", b"releve v2")
        externe.restaurer_fichiers(None, SITE, False, True, PRIVEE)
        assert depot.buckets[SITE]["documents/releve.pdf"]["contenu"] == b"releve v2"

    def test_une_copie_manquante_n_empeche_pas_de_rendre_les_autres(self, depot, externe):
        externe.sauvegarder_fichiers()
        del depot.buckets[EXTERNE][_cles(depot, "fichiers/objets/")[0]]
        depot.buckets[SITE].clear()
        with pytest.raises(RuntimeError, match="1 fichier"):
            externe.restaurer_fichiers(None, SITE, False, True, PRIVEE)
        assert len(depot.buckets[SITE]) == 1

    def test_la_production_est_refusee_sans_accord_explicite(self, externe):
        with pytest.raises(RuntimeError, match="bucket en service"):
            externe.restaurer_fichiers(None, SITE, False, False, PRIVEE)
        with pytest.raises(RuntimeError, match="base de production"):
            externe.restaurer_base(None, "iteag", False, False, PRIVEE)

    def test_une_mauvaise_cle_ne_touche_pas_a_la_base(self, externe, monkeypatch):
        externe.sauvegarder_base()
        remises = []
        monkeypatch.setattr(
            externe.postgres, "restaurer_archive", lambda archive, *_: remises.append(archive.read_bytes())
        )
        with pytest.raises(RuntimeError, match="refusé"):
            externe.restaurer_base(None, "iteag", False, True, "AGE-SECRET-KEY-1AUTRE")
        assert remises == []

        externe.restaurer_base(None, "iteag", False, True, PRIVEE)
        assert remises == [b"dump de la base"]


class TestLesCles:
    def test_la_cle_privee_collee_dans_coolify_est_refusee_sans_etre_affichee(self, externe, monkeypatch):
        monkeypatch.setenv("BACKUP_EXTERNE_CLE_PUBLIQUE", PRIVEE)
        with pytest.raises(RuntimeError, match="clé privée") as erreur:
            externe.sauvegarder_base()
        assert PRIVEE not in str(erreur.value)

    def test_la_cle_privee_ne_passe_jamais_en_argument(self, externe, monkeypatch):
        lances = []

        def lancer(commande, **options):
            lances.append((commande, options))
            return type("Resultat", (), {"returncode": 0})

        monkeypatch.setattr(externe.subprocess, "run", lancer)
        chiffrer, dechiffrer = externe.vrais
        chiffrer(Path("clair"), Path("chiffre"))
        dechiffrer(Path("chiffre"), Path("clair"), PRIVEE)

        assert PUBLIQUE in lances[0][0]
        assert PRIVEE not in lances[1][0]
        assert lances[1][1]["input"] == PRIVEE.encode()

    def test_un_chiffrement_refuse_dit_pourquoi(self, externe, monkeypatch):
        refus = type("Resultat", (), {"returncode": 1, "stderr": "malformed recipient\n"})
        monkeypatch.setattr(externe.subprocess, "run", lambda *_args, **_options: refus)
        with pytest.raises(RuntimeError, match="malformed recipient"):
            externe.vrais[0](Path("clair"), Path("chiffre"))

    def test_elle_se_lit_dans_la_sortie_complete_de_age_keygen(self, externe, monkeypatch):
        monkeypatch.setattr(sys, "stdin", io.StringIO(f"# created: hier\n# public key: {PUBLIQUE}\n{PRIVEE}\n"))
        assert externe.lire_cle_privee() == PRIVEE


class TestHealthchecks:
    @pytest.fixture
    def pointage(self, monkeypatch):
        module = _charger("alerte_healthchecks")
        module.envois, module.code = [], 201

        class Connexion:
            def __init__(self, hote, timeout):
                self.hote = hote

            def request(self, methode, chemin):
                module.envois.append(f"{methode} {self.hote}{chemin}")

            def getresponse(self):
                return type("Reponse", (), {"status": module.code})

            def close(self):
                pass

        monkeypatch.setattr(module.http.client, "HTTPSConnection", Connexion)
        monkeypatch.setenv("HEALTHCHECKS_PING_KEY", "cle-essai")
        return module

    def test_reussite_et_echec_se_distinguent(self, pointage):
        assert pointage.pointer_etape("iteag-base", reussie=True) is True
        pointage.pointer_etape("iteag-base", reussie=False)
        assert pointage.envois == [
            "POST hc-ping.com/cle-essai/iteag-base?create=1",
            "POST hc-ping.com/cle-essai/iteag-base/fail?create=1",
        ]

    def test_sans_cle_rien_ne_part(self, pointage, monkeypatch):
        monkeypatch.delenv("HEALTHCHECKS_PING_KEY")
        assert pointage.pointer_etape("iteag-base", reussie=True) is False
        assert pointage.envois == []

    def test_une_adresse_collee_a_la_place_de_la_cle_est_signalee(self, pointage, monkeypatch, capsys):
        monkeypatch.setenv("HEALTHCHECKS_PING_KEY", "https://hc-ping.com/secret")
        assert pointage.pointer_etape("iteag-base", reussie=True) is False
        sortie = capsys.readouterr().err
        assert "invalide" in sortie
        assert "secret" not in sortie

    def test_un_refus_ou_une_panne_ne_fait_pas_echouer_la_sauvegarde(self, pointage, monkeypatch):
        pointage.code = 404
        assert pointage.pointer_etape("iteag-base", reussie=True) is False

        def en_panne(*_args, **_options):
            raise OSError("réseau")

        monkeypatch.setattr(pointage.http.client.HTTPSConnection, "request", en_panne)
        assert pointage.pointer_etape("iteag-base", reussie=True) is False


def test_les_cles_de_la_copie_externe_n_atteignent_que_le_conteneur_de_sauvegarde():
    compose = (SCRIPTS.parent / "docker-compose.prod.yml").read_text(encoding="utf-8")
    application = compose[: compose.index("\nservices:")]
    for variable in ("BACKUP_EXTERNE_ACCESS_KEY_ID", "BACKUP_EXTERNE_SECRET_ACCESS_KEY", "HEALTHCHECKS_PING_KEY"):
        assert f'{variable}: ""' in application
        assert compose.count(f"${{{variable}:-}}") == 1

"""Ouverture des comptes nominatifs du personnel."""

import importlib
import re
from pathlib import Path

import pytest
from django.conf import settings
from django.core import mail
from django.urls import reverse

from apps.accounts.models import User
from apps.administration.services.personnel import (
    MOT_DE_PASSE_DEMONSTRATION,
    MembreDuPersonnel,
    installer_personnel_iteag,
    personnel_declare,
)
from apps.formations.models import Professeur

pytestmark = pytest.mark.django_db

# Personnes fictives : le dépôt est public.
PERSONNEL = [
    {
        "identifiant": "claire.martin",
        "prenom": "Claire",
        "nom": "Martin",
        "role": "secretariat",
        "courriel": "secretariat.iteag@gmail.com",
    },
    {
        "identifiant": "paul.durand",
        "prenom": "Paul",
        "nom": "Durand",
        "role": "enseignant",
        "courriel": "paul.durand@example.org",
        "fiche_professeur": "paul-durand",
    },
    {
        "identifiant": "anne.petit",
        "prenom": "Anne",
        "nom": "Petit",
        "role": "admin",
        "courriel": "anne.petit@example.org",
    },
]


@pytest.fixture(autouse=True)
def _boites_reelles(settings):
    settings.ITEAG_PERSONNEL = PERSONNEL
    settings.SITE_URL = "https://iteag.org"
    settings.ITEAG_COURRIEL_SECRETARIAT = "secretariat.iteag@gmail.com"
    settings.ITEAG_COURRIEL_COPIE = "contact.iteag@gmail.com"


def _lien(message) -> str:
    return re.search(r"https://iteag\.org(/mot-de-passe/confirmer/[^\"\s<]+/)", message.alternatives[0].content)[1]


class TestOuverture:
    def test_chacun_recoit_le_role_de_son_espace(self):
        installer_personnel_iteag()

        identifiants = [membre.identifiant for membre in personnel_declare()]
        roles = dict(User.objects.filter(username__in=identifiants).values_list("username", "role"))
        assert roles == {
            "claire.martin": User.Role.SECRETARIAT,
            "paul.durand": User.Role.ENSEIGNANT,
            "anne.petit": User.Role.ADMIN,
        }

    def test_la_secretaire_utilise_la_boite_du_secretariat(self):
        installer_personnel_iteag()

        assert User.objects.get(username="claire.martin").email == "secretariat.iteag@gmail.com"

    def test_le_professeur_est_rattache_a_sa_fiche(self):
        fiche = Professeur.objects.create(nom="Durand", prenom="Paul", slug="paul-durand")

        installer_personnel_iteag()

        fiche.refresh_from_db()
        assert fiche.user.username == "paul.durand"

    def test_personne_ne_connait_le_mot_de_passe(self):
        installer_personnel_iteag()

        compte = User.objects.get(username="claire.martin")
        # Utilisable, pour que « Mot de passe oublié » reste un recours.
        assert compte.has_usable_password()
        assert not compte.check_password(MOT_DE_PASSE_DEMONSTRATION)


class TestInvitation:
    def test_une_invitation_par_adresse_connue_et_aucune_copie(self):
        bilan = installer_personnel_iteag()

        assert sorted(bilan["invites"]) == ["anne.petit", "claire.martin", "paul.durand"]
        assert sorted(m.to[0] for m in mail.outbox) == [
            "anne.petit@example.org",
            "paul.durand@example.org",
            "secretariat.iteag@gmail.com",
        ]
        # Le lien ouvre le compte : il ne doit pas atterrir dans la boîte de contact.
        assert all(m.cc == [] for m in mail.outbox)

    def test_la_secretaire_est_prevenue_du_second_facteur(self, settings):
        settings.OTP_ENFORCE = True
        installer_personnel_iteag()

        html = next(m for m in mail.outbox if m.to == ["secretariat.iteag@gmail.com"]).alternatives[0].content
        assert "Google Authenticator" in html
        assert "l&#x27;espace secrétariat" in html or "l'espace secrétariat" in html

    def test_le_lien_permet_de_choisir_son_mot_de_passe_puis_mene_au_second_facteur(self, client, settings):
        settings.OTP_ENFORCE = True
        installer_personnel_iteag()
        message = next(m for m in mail.outbox if m.to == ["secretariat.iteag@gmail.com"])

        formulaire = client.get(_lien(message), follow=True)
        assert formulaire.status_code == 200
        reponse = client.post(
            formulaire.redirect_chain[-1][0],
            {"new_password1": "Un-vrai-secret-2026", "new_password2": "Un-vrai-secret-2026"},
        )
        assert reponse.status_code == 302

        compte = User.objects.get(username="claire.martin")
        assert compte.check_password("Un-vrai-secret-2026")
        client.force_login(compte)
        espace = client.get(reverse("secretariat:dashboard"))
        assert espace.status_code == 302
        assert espace.url.startswith(reverse("accounts:otp_activation"))

    def test_sans_adresse_le_compte_existe_sans_invitation(self):
        bilan = installer_personnel_iteag(
            membres=(MembreDuPersonnel("sans.adresse", "Sans", "Adresse", User.Role.ADMIN),)
        )

        assert "sans.adresse" in bilan["ouverts"]
        assert "sans.adresse" not in bilan["invites"]
        assert mail.outbox == []


def _cids(message) -> set[str]:
    return {piece["Content-ID"].strip("<>") for piece in message.attachments if piece.get("Content-ID")}


class TestInvitationIllustree:
    def test_le_secretariat_recoit_les_quatre_captures_jointes(self, settings):
        settings.OTP_ENFORCE = True
        installer_personnel_iteag()

        message = next(m for m in mail.outbox if m.to == ["secretariat.iteag@gmail.com"])
        html = message.alternatives[0].content
        attendues = {"guide-connexion", "guide-activation", "guide-telephone", "guide-verification"}
        assert attendues <= _cids(message)
        assert all(f"cid:{cid}" in html for cid in attendues)

    def test_l_enseignant_recoit_aussi_le_guide_du_second_facteur(self, settings):
        settings.OTP_ENFORCE = True
        installer_personnel_iteag()

        message = next(m for m in mail.outbox if m.to == ["paul.durand@example.org"])
        assert {"guide-connexion", "guide-activation"} <= _cids(message)

    def test_sans_second_facteur_exige_seule_la_page_de_connexion_est_jointe(self, settings):
        settings.OTP_ENFORCE = False
        installer_personnel_iteag()

        message = next(m for m in mail.outbox if m.to == ["paul.durand@example.org"])
        assert "guide-connexion" in _cids(message)
        assert "guide-activation" not in _cids(message)
        assert "cid:guide-activation" not in message.alternatives[0].content

    def test_le_renvoi_ne_vise_que_les_comptes_a_second_facteur_jamais_connectes(self, settings):
        from django.utils import timezone

        from apps.administration.services.personnel import renvoyer_invitations_illustrees

        settings.OTP_ENFORCE = True
        installer_personnel_iteag()
        User.objects.exclude(username="anne.petit").update(last_login=timezone.now())
        mail.outbox.clear()

        renvoyes = renvoyer_invitations_illustrees()

        assert renvoyes == ["anne.petit"]
        assert [m.to for m in mail.outbox] == [["anne.petit@example.org"]]
        html = mail.outbox[0].alternatives[0].content
        assert "remplace le précédent" in html
        assert mail.outbox[0].cc == []
        # Le nouveau lien est valable.
        assert _lien(mail.outbox[0])

    def test_la_migration_de_renvoi_ne_fait_rien_sans_arborescence_wagtail(self, settings):
        from django.apps import apps

        settings.OTP_ENFORCE = True
        installer_personnel_iteag()
        mail.outbox.clear()

        importlib.import_module("apps.accounts.migrations.0008_invitations_illustrees").renvoyer(apps, None)

        assert mail.outbox == []


class TestReprise:
    def test_un_second_passage_ne_reinvite_ni_ne_reecrit(self):
        installer_personnel_iteag()
        compte = User.objects.get(username="claire.martin")
        compte.set_password("Choisi-par-elle-2026")
        compte.phone = "0690000000"
        compte.save()
        mail.outbox.clear()

        installer_personnel_iteag()

        compte.refresh_from_db()
        assert compte.check_password("Choisi-par-elle-2026")
        assert compte.phone == "0690000000"
        assert [m.to for m in mail.outbox] == []

    def test_le_compte_de_demonstration_du_professeur_est_repris(self):
        ancien = User.objects.create_user(
            username="paul.durand",
            email="paul.durand@iteag.org",
            password=MOT_DE_PASSE_DEMONSTRATION,
            role=User.Role.ENSEIGNANT,
        )
        Professeur.objects.create(nom="Durand", prenom="Paul", slug="paul-durand", user=ancien)

        installer_personnel_iteag()

        ancien.refresh_from_db()
        assert ancien.email == "paul.durand@example.org"
        assert not ancien.check_password(MOT_DE_PASSE_DEMONSTRATION)
        assert User.objects.filter(role=User.Role.ENSEIGNANT, last_name="Durand").count() == 1

    def test_les_comptes_de_service_de_demonstration_sont_refermes(self):
        for identifiant, role in (("secretariat_iteag", User.Role.SECRETARIAT), ("direction_iteag", User.Role.ADMIN)):
            User.objects.create_user(username=identifiant, password=MOT_DE_PASSE_DEMONSTRATION, role=role)
        enseignant = User.objects.create_user(
            username="marc.leroy", password=MOT_DE_PASSE_DEMONSTRATION, role=User.Role.ENSEIGNANT
        )
        etudiant = User.objects.create_user(username="etu", password=MOT_DE_PASSE_DEMONSTRATION)

        bilan = installer_personnel_iteag()

        assert sorted(bilan["neutralises"]) == ["direction_iteag", "marc.leroy", "secretariat_iteag"]
        assert not User.objects.filter(username__in=["secretariat_iteag", "direction_iteag"], is_active=True).exists()
        enseignant.refresh_from_db()
        assert enseignant.is_active and not enseignant.check_password(MOT_DE_PASSE_DEMONSTRATION)
        etudiant.refresh_from_db()
        assert etudiant.check_password(MOT_DE_PASSE_DEMONSTRATION)


class TestMigration:
    migration = importlib.import_module("apps.accounts.migrations.0006_personnel_iteag")

    def test_sans_arborescence_wagtail_la_migration_ne_cree_rien(self):
        from django.apps import apps

        self.migration.ouvrir_les_comptes(apps, None)

        assert not User.objects.filter(username="claire.martin").exists()

    def test_sur_la_base_en_service_la_migration_ouvre_les_comptes(self):
        from django.apps import apps
        from wagtail.models import Page

        from apps.website.models import HomePage

        Page.get_first_root_node().add_child(instance=HomePage(title="Accueil", slug="accueil-personnel"))

        self.migration.ouvrir_les_comptes(apps, None)

        assert User.objects.filter(username="claire.martin", role=User.Role.SECRETARIAT).exists()


def test_sans_personnel_declare_aucun_compte_n_est_ouvert(settings):
    settings.ITEAG_PERSONNEL = []

    assert installer_personnel_iteag()["ouverts"] == []


def test_le_depot_public_ne_porte_aucune_adresse_personnelle():
    """Seules les boîtes de l'institut et les domaines d'exemple y ont leur place."""
    racine = Path(settings.BASE_DIR)
    institut = {"contact.iteag@gmail.com", "secretariat.iteag@gmail.com"}
    motif = re.compile(r"[\w.+-]+@(?:gmail|orange|wanadoo|hotmail|outlook|yahoo|live|free|sfr|icloud)\.\w+", re.I)
    fautifs = [
        str(chemin.relative_to(racine))
        for dossier, extensions in ((racine / "apps", {".py"}), (racine.parent / "docs", {".md"}))
        for chemin in dossier.rglob("*")
        if chemin.suffix in extensions
        and set(map(str.lower, motif.findall(chemin.read_text(encoding="utf-8")))) - institut
    ]
    assert fautifs == []

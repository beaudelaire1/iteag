"""Une seule page de connexion, et elle passe par l'anti-robot.

Les administrations de Django et de Wagtail apportent chacune leur formulaire.
Ouverts au public et dépourvus de Turnstile, ils permettaient d'essayer des mots
de passe sans défi, et de verrouiller le compte de quelqu'un d'autre en cinq
requêtes. Ces tests tiennent la porte fermée.
"""

import pytest
from django.contrib.auth.models import Permission
from django.core import mail

from apps.accounts.models import User

MOT_DE_PASSE = "motdepasse-long-12"
PORTES_ANNEXES = ["/admin/login/", "/django-admin/login/"]


@pytest.fixture
def etudiant(db):
    return User.objects.create_user(username="etu.porte", email="etu.porte@example.org", password=MOT_DE_PASSE)


@pytest.fixture
def direction(db):
    return User.objects.create_superuser(
        username="direction.porte", email="direction.porte@example.org", password=MOT_DE_PASSE
    )


@pytest.mark.django_db
@pytest.mark.parametrize("porte", PORTES_ANNEXES)
class TestLesPortesAnnexesSontFermees:
    def test_elles_renvoient_vers_la_connexion_en_gardant_la_destination(self, client, porte):
        reponse = client.get(porte, {"next": "/admin/pages/"})

        assert reponse.status_code == 302
        assert reponse.url == "/connexion/?next=%2Fadmin%2Fpages%2F"

    def test_un_mot_de_passe_juste_n_y_ouvre_aucune_session(self, client, etudiant, porte):
        client.post(porte, {"username": etudiant.username, "password": MOT_DE_PASSE})

        assert "_auth_user_id" not in client.session

    def test_des_echecs_repetes_n_y_verrouillent_personne(self, client, etudiant, settings, porte):
        settings.AXES_ENABLED = True
        for _ in range(settings.AXES_FAILURE_LIMIT + 1):
            assert client.post(porte, {"username": etudiant.username, "password": "faux"}).status_code == 302

        reponse = client.post("/connexion/", {"username": etudiant.username, "password": MOT_DE_PASSE})

        assert reponse.status_code == 302
        assert client.session["_auth_user_id"] == str(etudiant.pk)


@pytest.mark.django_db
class TestLeRetourVersLAdministration:
    @pytest.mark.parametrize("cible", ["/admin/", "/django-admin/accounts/user/"])
    def test_qui_en_a_le_droit_arrive_ou_il_allait(self, client, direction, cible):
        assert client.get(cible, follow=True).redirect_chain[-1][0].startswith("/connexion/?next=")

        reponse = client.post(
            f"/connexion/?next={cible}", {"username": direction.username, "password": MOT_DE_PASSE, "next": cible}
        )

        assert reponse.url == cible

    @pytest.mark.parametrize("cible", ["/admin/", "/django-admin/"])
    def test_qui_n_en_a_pas_le_droit_ne_tourne_pas_en_rond(self, client, etudiant, cible):
        client.force_login(etudiant)

        # Une boucle lèverait RedirectCycleError.
        reponse = client.get(cible, follow=True)

        assert not reponse.request["PATH_INFO"].startswith(cible)

    def test_le_droit_wagtail_n_ouvre_pas_l_administration_django(self, client, etudiant):
        etudiant.user_permissions.add(Permission.objects.get(codename="access_admin"))
        donnees = {"username": etudiant.username, "password": MOT_DE_PASSE}

        assert client.post("/connexion/", {**donnees, "next": "/admin/"}).url == "/admin/"
        client.logout()
        assert client.post("/connexion/", {**donnees, "next": "/django-admin/"}).url != "/django-admin/"

    @pytest.mark.parametrize("cible", ["https://pirate.example/admin/", "//pirate.example/admin/"])
    def test_une_destination_exterieure_est_ignoree(self, client, direction, cible):
        reponse = client.post("/connexion/", {"username": direction.username, "password": MOT_DE_PASSE, "next": cible})

        assert "pirate" not in reponse.url


@pytest.mark.django_db
class TestWagtailNeDoublePasLeProfil:
    def test_sa_reinitialisation_de_mot_de_passe_est_coupee(self, client, etudiant):
        reponse = client.post("/admin/password_reset/", {"email": etudiant.email})

        assert reponse.status_code == 404
        assert mail.outbox == []

    def test_son_ecran_de_compte_ne_change_ni_adresse_ni_mot_de_passe(self, client, direction):
        client.force_login(direction)

        contenu = client.get("/admin/account/").content.decode()

        assert 'name="name_email-email"' not in contenu
        assert "new_password1" not in contenu

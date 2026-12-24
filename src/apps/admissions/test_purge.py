"""Une candidature refusée disparaît au terme annoncé, pièces comprises."""

from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from django.core.files.storage import FileSystemStorage
from django.utils import timezone

from apps.admissions.models import DossierCandidature, HistoriqueStatut, PieceDemandee
from apps.admissions.tasks import purger_candidatures_refusees
from apps.formations.models import Parcours

Statut = DossierCandidature.Statut


@pytest.fixture(autouse=True)
def _medias_isoles(settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path


@pytest.fixture
def dossier(db):
    """Fabrique un dossier avec ses fichiers, décidé il y a `jours` jours."""
    parcours = Parcours.objects.create(nom="Purge", slug="purge", type_parcours=Parcours.TypeParcours.LIBRE)

    def fabriquer(jours, statut=Statut.REFUSE, historique=True, **champs):
        instance = DossierCandidature.objects.create(
            nom="Test",
            prenom="Candidat",
            email="candidat@example.org",
            parcours_souhaite=parcours,
            motivations="…",
            statut=statut,
            piece_identite=ContentFile(b"identite", name="cni.pdf"),
            **champs,
        )
        PieceDemandee.objects.create(
            dossier=instance, libelle="Baptême", fichier=ContentFile(b"piece", name="piece.pdf")
        )
        quand = timezone.now() - timedelta(days=jours)
        if historique:
            ligne = HistoriqueStatut.objects.create(
                dossier=instance, ancien_statut=Statut.EN_EXAMEN, nouveau_statut=statut
            )
            HistoriqueStatut.objects.filter(pk=ligne.pk).update(created_at=quand)
        else:
            DossierCandidature.objects.filter(pk=instance.pk).update(date_derniere_maj=quand)
        return instance

    return fabriquer


def _fichiers_presents(racine) -> list:
    return [chemin for chemin in racine.rglob("*") if chemin.is_file()]


def test_le_dossier_et_tous_ses_fichiers_partent_au_seuil_et_pas_avant(dossier, settings, tmp_path):
    jours = settings.RETENTION_CANDIDATURES_REFUSEES_JOURS
    ancien, recent = dossier(jours + 1), dossier(jours - 1)
    assert len(_fichiers_presents(tmp_path)) == 4

    assert purger_candidatures_refusees() == 1

    assert not DossierCandidature.objects.filter(pk=ancien.pk).exists()
    assert DossierCandidature.objects.filter(pk=recent.pk).exists()
    assert len(_fichiers_presents(tmp_path)) == 2


def test_sans_historique_la_derniere_mise_a_jour_fait_foi(dossier, settings):
    dossier(settings.RETENTION_CANDIDATURES_REFUSEES_JOURS + 1, historique=False)

    assert purger_candidatures_refusees() == 1


@pytest.mark.parametrize("statut", [s for s in Statut if s != Statut.REFUSE])
def test_seuls_les_refus_sont_concernes(dossier, statut):
    dossier(5000, statut=statut)

    assert purger_candidatures_refusees() == 0


def test_un_dossier_relie_a_un_compte_est_conserve(dossier):
    compte = get_user_model().objects.create_user(username="inscrit", password="motdepasse-long-12")
    dossier(5000, utilisateur_cree=compte)

    assert purger_candidatures_refusees() == 0


def test_une_panne_du_stockage_laisse_le_dossier_pour_la_fois_suivante(dossier, monkeypatch):
    bloque, sain = dossier(5000), dossier(5000)
    supprimer = FileSystemStorage.delete

    def en_panne(self, nom):
        if nom == bloque.piece_identite.name:
            raise OSError("stockage injoignable")
        return supprimer(self, nom)

    with monkeypatch.context() as contexte:
        contexte.setattr(FileSystemStorage, "delete", en_panne)
        assert purger_candidatures_refusees() == 1
    assert DossierCandidature.objects.filter(pk=bloque.pk).exists()
    assert not DossierCandidature.objects.filter(pk=sain.pk).exists()

    assert purger_candidatures_refusees() == 1

"""Tâches planifiées des admissions."""

import logging
from datetime import timedelta

from django.conf import settings
from django.db.models import DateTimeField, OuterRef, Subquery
from django.db.models.functions import Coalesce
from django.utils import timezone

from celery import shared_task

from .models import DossierCandidature, HistoriqueStatut

logger = logging.getLogger(__name__)


@shared_task(name="admissions.purger_candidatures_refusees")
def purger_candidatures_refusees(jours: int | None = None) -> int:
    """Efface les candidatures refusées, fichiers compris, au terme annoncé.

    Le délai court depuis la décision, lue dans l'historique ; à défaut, depuis
    la dernière mise à jour du dossier, qui lui est forcément postérieure.

    Les fichiers partent avant la ligne. Dans l'autre sens, une panne du
    stockage laisserait une pièce d'identité que plus rien ne référence : ici,
    le dossier reste et la purge suivante le reprend.
    """
    if jours is None:
        jours = settings.RETENTION_CANDIDATURES_REFUSEES_JOURS
    limite = timezone.now() - timedelta(days=jours)
    refus = HistoriqueStatut.objects.filter(
        dossier=OuterRef("pk"), nouveau_statut=DossierCandidature.Statut.REFUSE
    ).order_by("-created_at")
    dossiers = (
        # Un dossier relié à un compte relève du dossier étudiant, pas d'ici.
        DossierCandidature.objects.filter(statut=DossierCandidature.Statut.REFUSE, utilisateur_cree__isnull=True)
        .annotate(
            decision=Coalesce(
                Subquery(refus.values("created_at")[:1]), "date_derniere_maj", output_field=DateTimeField()
            )
        )
        .filter(decision__lt=limite)
        .prefetch_related("pieces_demandees")
    )

    nombre = 0
    for dossier in dossiers:
        try:
            for fichier in _fichiers(dossier):
                fichier.storage.delete(fichier.name)
            dossier.delete()
        except Exception:
            # Un dossier récalcitrant ne doit pas retenir les suivants.
            logger.exception("Purge de la candidature %s impossible : elle sera reprise", dossier.pk)
        else:
            nombre += 1
    logger.info("Purge des candidatures refusées : %s dossier(s) supprimé(s)", nombre)
    return nombre


def _fichiers(dossier) -> list:
    candidats = [dossier.piece_identite, dossier.diplomes, dossier.autre_document]
    candidats += [piece.fichier for piece in dossier.pieces_demandees.all()]
    return [fichier for fichier in candidats if fichier]

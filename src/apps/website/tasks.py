"""Tâches planifiées du site public."""

import logging
from datetime import timedelta

from django.conf import settings
from django.utils import timezone
from wagtail.contrib.forms.models import FormSubmission

from celery import shared_task

from .models import ContactPage

logger = logging.getLogger(__name__)


@shared_task(name="website.purger_messages_contact")
def purger_messages_contact(jours: int | None = None) -> int:
    """Efface les messages du formulaire de contact au terme annoncé.

    La suite de l'échange se tient par courriel : la plateforme n'en garde que
    le premier message, dont la date fait donc foi ici.
    """
    if jours is None:
        jours = settings.RETENTION_MESSAGES_CONTACT_JOURS
    limite = timezone.now() - timedelta(days=jours)
    pages = ContactPage.objects.values_list("pk", flat=True)
    nombre, _ = FormSubmission.objects.filter(page_id__in=list(pages), submit_time__lt=limite).delete()
    logger.info("Purge des messages de contact : %s supprimé(s)", nombre)
    return nombre

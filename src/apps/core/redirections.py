"""Retours vers la page d'où vient la personne."""

from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme


def page_precedente(request, repli: str) -> str:
    """Page précédente si elle appartient au site, sinon la route `repli`.

    L'en-tête Referer est fourni par le navigateur : le suivre sans contrôle
    ferait du site un tremplin vers n'importe quelle adresse.
    """
    precedente = request.META.get("HTTP_REFERER", "")
    if url_has_allowed_host_and_scheme(
        precedente, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    ):
        return precedente
    return reverse(repli)

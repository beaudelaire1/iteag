"""Le retour à la page précédente ne quitte jamais le site."""

import pytest
from django.test import RequestFactory

from apps.core.redirections import page_precedente


@pytest.mark.parametrize(
    ("precedente", "attendue"),
    [
        ("http://testserver/bibliotheque/?q=grec", "http://testserver/bibliotheque/?q=grec"),
        ("https://pirate.example/bibliotheque/", "/bibliotheque/"),
        ("//pirate.example/", "/bibliotheque/"),
        ("javascript:alert(1)", "/bibliotheque/"),
        ("", "/bibliotheque/"),
    ],
)
def test_seule_une_page_du_site_est_suivie(precedente, attendue):
    requete = RequestFactory().get("/", HTTP_REFERER=precedente)

    assert page_precedente(requete, "library:catalogue") == attendue

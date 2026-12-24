"""
URL configuration — ITEAG Platform.
"""

from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.contrib.sitemaps.views import sitemap
from django.shortcuts import redirect
from django.templatetags.static import static as url_statique
from django.urls import include, path, re_path
from django.views.generic import RedirectView, TemplateView
from wagtail import urls as wagtail_urls
from wagtail.admin import urls as wagtailadmin_urls
from wagtail.contrib.sitemaps.sitemap_generator import Sitemap as WagtailSitemap
from wagtail.documents import urls as wagtaildocs_urls

from apps.core import views as views_core
from apps.website.sitemaps import (
    ArticlesRechercheSitemap,
    CoursSitemap,
    ModulesPubliesSitemap,
    NoticesBibliothequeSitemap,
    PagesPubliquesSitemap,
    ParcoursSitemap,
    ProfesseursSitemap,
    TemoignagesPubliesSitemap,
)

sitemaps = {
    "wagtail": WagtailSitemap,
    "pages-publiques": PagesPubliquesSitemap,
    "articles": ArticlesRechercheSitemap,
    "parcours": ParcoursSitemap,
    "cours": CoursSitemap,
    "professeurs": ProfesseursSitemap,
    "temoignages": TemoignagesPubliesSitemap,
    "modules": ModulesPubliesSitemap,
    "bibliotheque": NoticesBibliothequeSitemap,
}

# Compatibilité passive avec quelques anciennes adresses publiques. Ce bloc ne
# pilote pas le go-live : la release est validée sur la nouvelle application et
# sa préproduction. Les redirections restent néanmoins utiles pour ne pas casser
# des liens historiques déjà partagés.
URLS_PUBLIQUES_HISTORIQUES = {
    "presentation": "/presentation/",
    "education": "/formations/",
    "diploma": "/formations/parcours/diplomant-iteag/",
    "educationinministry": "/formations/parcours/iteag-pro/",
    "enroll": "/admissions/candidature/",
    "formations/parcours/parcours-diplomant-iteag/": "/formations/parcours/diplomant-iteag/",
    "formations/parcours/parcours-bachelor-flte/": "/formations/parcours/bachelor-flte/",
}

urlpatterns = [
    *[
        path(
            ancienne_url,
            RedirectView.as_view(url=nouvelle_url, permanent=True, query_string=True),
            name=f"ancienne_url_publique_{index}",
        )
        for index, (ancienne_url, nouvelle_url) in enumerate(URLS_PUBLIQUES_HISTORIQUES.items())
    ],
    # Une seule porte d'entrée. Les formulaires de connexion de Django et de
    # Wagtail ne connaissent ni Turnstile, ni le journal des connexions : laissés
    # ouverts, ils permettaient d'essayer des mots de passe, ou de verrouiller le
    # compte d'un tiers, sans résoudre aucun défi. Déclarés avant les deux
    # administrations, qui apportent chacune leur propre « login/ ».
    path("django-admin/login/", RedirectView.as_view(pattern_name="accounts:login", query_string=True)),
    path("admin/login/", RedirectView.as_view(pattern_name="accounts:login", query_string=True)),
    # Django admin
    path("django-admin/", admin.site.urls),
    # SEO
    path("sitemap.xml", sitemap, {"sitemaps": sitemaps}, name="django.contrib.sitemaps.views.sitemap"),
    path("robots.txt", TemplateView.as_view(template_name="robots.txt", content_type="text/plain")),
    # Navigateurs et moteurs demandent /favicon.ico sans lire le <head>. Redirection
    # temporaire : le nom du fichier statique change à chaque version.
    path("favicon.ico", lambda request: redirect(url_statique("img/favicon.ico")), name="favicon"),
    # Sonde de santé (supervision et HEALTHCHECK du conteneur)
    path("healthz", views_core.HealthzView.as_view(), name="healthz"),
    # Wagtail admin
    path("admin/", include(wagtailadmin_urls)),
    path("documents/", include(wagtaildocs_urls)),
    # Local apps
    path("", include("apps.core.urls", namespace="core")),
    path("", include("apps.accounts.urls", namespace="accounts")),
    path("espace-admin/", include("apps.administration.urls", namespace="administration")),
    path(
        "espace-secretariat/",
        include("apps.administration.secretariat_urls", namespace="secretariat"),
    ),
    path("formations/", include("apps.formations.urls", namespace="formations")),
    path("admissions/", include("apps.admissions.urls", namespace="admissions")),
    path("bibliotheque/", include("apps.library.urls", namespace="library")),
    path("espace-etudiant/", include("apps.portail_etudiant.urls", namespace="etudiant")),
    path("espace-enseignant/", include("apps.portail_enseignant.urls", namespace="enseignant")),
    path("espace-enseignant/", include("apps.lms.urls", namespace="lms")),
    path("mes-documents/", include("apps.documents.urls", namespace="documents")),
    # Même application, second public : l'étudiant génère ses pièces sous
    # « mes-documents/ », le personnel rédige les courriers de l'institut ici.
    path(
        "espace-admin/documents/",
        include("apps.documents.redaction_urls", namespace="redaction"),
    ),
    path("e-learning/", include("apps.elearning.urls", namespace="elearning")),
    re_path(
        r"^formations-video/(?P<chemin>.*)$",
        RedirectView.as_view(
            url="/e-learning/%(chemin)s",
            permanent=True,
            query_string=True,
        ),
        name="ancienne_url_elearning",
    ),
    re_path(
        r"^gnant/(?P<chemin>.*)$",
        RedirectView.as_view(
            url="/espace-enseignant/%(chemin)s",
            permanent=True,
            query_string=True,
        ),
        name="ancienne_url_enseignant",
    ),
    path("", include("apps.website.urls", namespace="website")),
    # Wagtail catch-all (must be last)
    path("", include(wagtail_urls)),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)

    if "debug_toolbar" in settings.INSTALLED_APPS:
        import debug_toolbar

        urlpatterns = [path("__debug__/", include(debug_toolbar.urls))] + urlpatterns

    if "django_browser_reload" in settings.INSTALLED_APPS:
        import django_browser_reload

        urlpatterns = [path("__reload__/", include(django_browser_reload.urls))] + urlpatterns

handler400 = "apps.core.views.erreur_400"
handler403 = "apps.core.views.erreur_403"
handler404 = "apps.core.views.erreur_404"
handler500 = "apps.core.views.erreur_500"

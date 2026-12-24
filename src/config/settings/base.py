"""
Django settings — ITEAG Platform
Base configuration shared across all environments.
"""

from pathlib import Path

import environ
from celery.schedules import crontab

# ──────────────────────────────────────────────
# Paths
# ──────────────────────────────────────────────

BASE_DIR = Path(__file__).resolve().parent.parent.parent  # src/
APPS_DIR = BASE_DIR / "apps"

env = environ.Env()
env.read_env(str(BASE_DIR / ".env"))

# ──────────────────────────────────────────────
# Core
# ──────────────────────────────────────────────

SECRET_KEY = env("DJANGO_SECRET_KEY", default="change-me-in-production")
DEBUG = env.bool("DJANGO_DEBUG", default=False)
ALLOWED_HOSTS = env.list("DJANGO_ALLOWED_HOSTS", default=[])
CSRF_TRUSTED_ORIGINS = env.list("DJANGO_CSRF_TRUSTED_ORIGINS", default=[])

# ──────────────────────────────────────────────
# Apps
# ──────────────────────────────────────────────

DJANGO_APPS = [
    "jazzmin",
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.sitemaps",
]

THIRD_PARTY_APPS = [
    "wagtail.contrib.forms",
    # Tableaux à colonnes typées dans les documents rédigés.
    # « typed_table_block » et non « table_block » : le second embarque
    # Handsontable, un tableur de plusieurs centaines de kilo-octets, pour
    # un usage où l'on saisit six lignes.
    "wagtail.contrib.typed_table_block",
    "wagtail.contrib.redirects",
    "wagtail.contrib.sitemaps",
    "wagtail.embeds",
    "wagtail.sites",
    "wagtail.users",
    "wagtail.snippets",
    "wagtail.documents",
    "wagtail.images",
    "wagtail.search",
    "wagtail.admin",
    "wagtail",
    "modelcluster",
    "taggit",
    "django_htmx",
    "axes",
    "csp",
    "django_otp",
    "django_otp.plugins.otp_totp",
    "django_otp.plugins.otp_static",
]

LOCAL_APPS = [
    "apps.core",
    "apps.accounts",
    "apps.administration",
    "apps.website",
    "apps.formations",
    "apps.admissions",
    "apps.academics",
    "apps.portail_etudiant",
    "apps.portail_enseignant",
    "apps.lms",
    "apps.library",
    "apps.documents",
    "apps.elearning",
]

INSTALLED_APPS = DJANGO_APPS + THIRD_PARTY_APPS + LOCAL_APPS

# ──────────────────────────────────────────────
# Middleware
# ──────────────────────────────────────────────

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    # Sous-classe de csp.middleware.CSPMiddleware : voir apps/core/middleware.py.
    "apps.core.middleware.CSPAvecAdminDjango",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django_otp.middleware.OTPMiddleware",
    "apps.accounts.middleware.Force2FAStaffMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "django_htmx.middleware.HtmxMiddleware",
    "wagtail.contrib.redirects.middleware.RedirectMiddleware",
    "axes.middleware.AxesMiddleware",
]

# ──────────────────────────────────────────────
# URLs & WSGI
# ──────────────────────────────────────────────

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"

# ──────────────────────────────────────────────
# Templates
# ──────────────────────────────────────────────

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [
            BASE_DIR / "templates",
        ],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "apps.core.context_processors.site_context",
                "apps.core.context_processors.navigation_publique",
                "apps.core.context_processors.notifications_context",
                "apps.administration.context_processors.taches_en_attente",
                "apps.portail_enseignant.context_processors.propositions_en_attente",
            ],
        },
    },
]

# ──────────────────────────────────────────────
# Database
# ──────────────────────────────────────────────

DATABASES = {
    "default": env.db("DATABASE_URL", default=f"sqlite:///{BASE_DIR / 'db.sqlite3'}"),
}
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# ──────────────────────────────────────────────
# Authentication
# ──────────────────────────────────────────────

AUTH_USER_MODEL = "accounts.User"

AUTHENTICATION_BACKENDS = [
    "axes.backends.AxesStandaloneBackend",
    "django.contrib.auth.backends.ModelBackend",
]

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 12}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

# PBKDF2 à un million d'itérations prend plus de deux secondes sur le poste
# local de référence. Scrypt est mémoire-dur, fourni par Python sans dépendance
# supplémentaire, et divise ce temps par près de trois sur la même machine.
# Les formats historiques restent listés : Django les accepte puis les
# remplace automatiquement par scrypt après une connexion réussie.
PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.ScryptPasswordHasher",
    "django.contrib.auth.hashers.PBKDF2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2SHA1PasswordHasher",
    "django.contrib.auth.hashers.Argon2PasswordHasher",
    "django.contrib.auth.hashers.BCryptSHA256PasswordHasher",
]

LOGIN_URL = "/connexion/"
LOGIN_REDIRECT_URL = "/"
LOGOUT_REDIRECT_URL = "/"

# ──────────────────────────────────────────────
# Comptes nominatifs du personnel
# ──────────────────────────────────────────────

# Liste JSON, utile à la seule ouverture d'une installation neuve. Elle vit dans
# l'environnement : ce dépôt est public.
ITEAG_PERSONNEL = env.json("ITEAG_PERSONNEL", default=[])

# ──────────────────────────────────────────────
# Double authentification (django-otp)
# ──────────────────────────────────────────────

OTP_TOTP_ISSUER = "ITEAG"
# Sans cela, django-otp recentre la fenêtre sur chaque code accepté : deux
# saisies tardives (code expiré depuis 30 à 60 s) suffisent à faire refuser
# ensuite le code affiché à l'instant. Serveur et téléphones sont à l'heure
# réseau : la tolérance fixe d'une période de part et d'autre suffit.
OTP_TOTP_SYNC = False
OTP_ENFORCE = env.bool("DJANGO_OTP_ENFORCE", default=True)
# Rôles pour lesquels le second facteur est obligatoire (audit du CDC v1 §5).
# L'enseignant en fait partie : son espace ouvre les noms, adresses, copies et
# notes de ses étudiants.
ROLES_2FA_OBLIGATOIRE = ["admin", "secretariat", "enseignant"]

# ──────────────────────────────────────────────
# Axes (brute force protection)
# ──────────────────────────────────────────────

AXES_FAILURE_LIMIT = 5
AXES_COOLOFF_TIME = 0.5  # 30 minutes
# Verrouillage par identifiant, et non par adresse IP. L'arbitrage se lit dans
# les deux sens :
#
# - par IP seule, une attaque distribuée qui essaie un même mot de passe courant
#   sur beaucoup de comptes ne déclenche jamais rien — chaque adresse reste sous
#   le seuil ;
# - par identifiant seul, quelqu'un qui connaît l'identifiant d'un membre du
#   personnel peut le tenir verrouillé.
#
# Le second risque est borné par le fait que le formulaire de connexion valide
# Turnstile **avant** d'appeler `authenticate()` (voir apps/accounts/forms.py),
# et qu'il est le seul : les connexions de Django et de Wagtail y renvoient
# (config/urls.py, verrouillé par apps/accounts/test_porte_unique.py).
# Un échec de Turnstile n'incrémente donc aucun compteur, et verrouiller un
# compte suppose de résoudre cinq défis valides. Le personnel porte en outre un
# second facteur obligatoire (ROLES_2FA_OBLIGATOIRE).
AXES_LOCKOUT_PARAMETERS = ["username"]
AXES_RESET_ON_SUCCESS = True
# Sans gabarit, le verrouillage répondait par une page blanche d'une ligne,
# sans durée ni issue : la personne bloquée ne savait ni combien de temps
# attendre, ni qui appeler.
AXES_LOCKOUT_TEMPLATE = "accounts/verrouillage.html"

# ──────────────────────────────────────────────
# Internationalization
# ──────────────────────────────────────────────

LANGUAGE_CODE = "fr-fr"
TIME_ZONE = "America/Guadeloupe"
USE_I18N = True
USE_TZ = True

# ──────────────────────────────────────────────
# Static & Media
# ──────────────────────────────────────────────

STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STATICFILES_DIRS = [
    BASE_DIR / "static",
]

MEDIA_URL = "/media/"
MEDIA_ROOT = BASE_DIR / "media"

# ──────────────────────────────────────────────
# Jazzmin (Django Admin theme)
# ──────────────────────────────────────────────

JAZZMIN_SETTINGS = {
    "site_title": "ITEAG Admin",
    "site_header": "ITEAG",
    "site_brand": "ITEAG",
    "site_logo": None,
    "login_logo": None,
    "welcome_sign": "Administration ITEAG",
    "copyright": "ITEAG — Institut de Théologie Évangélique des Antilles et de la Guyane",
    "search_model": ["accounts.User"],
    "topmenu_links": [
        {"name": "Accueil site", "url": "/", "new_window": True},
        {"name": "Portail admin", "url": "/espace-admin/"},
    ],
    "show_sidebar": True,
    "navigation_expanded": True,
    "icons": {
        "auth": "fas fa-users-cog",
        "accounts.User": "fas fa-user",
        "formations.Parcours": "fas fa-graduation-cap",
        "formations.Cours": "fas fa-book",
        "formations.Professeur": "fas fa-chalkboard-teacher",
        "formations.Discipline": "fas fa-layer-group",
        "formations.Tarif": "fas fa-euro-sign",
        "academics.SessionAcademique": "fas fa-calendar-alt",
        "academics.ProfilEtudiant": "fas fa-user-graduate",
        "academics.Promotion": "fas fa-users",
        "academics.Paiement": "fas fa-credit-card",
        "admissions.DossierCandidature": "fas fa-file-alt",
        "library.NoticeBibliographique": "fas fa-book-open",
        "documents.DocumentAdministratif": "fas fa-folder-open",
    },
    "default_icon_parents": "fas fa-folder",
    "default_icon_children": "fas fa-circle",
    "related_modal_active": True,
    "custom_css": None,
    "custom_js": None,
    "use_google_fonts_cdn": False,
    "show_ui_builder": False,
    "changeform_format": "horizontal_tabs",
}

JAZZMIN_UI_TWEAKS = {
    "navbar_small_text": False,
    "footer_small_text": False,
    "body_small_text": False,
    "brand_small_text": False,
    "brand_colour": False,
    "accent": "accent-navy",
    "navbar": "navbar-dark",
    "no_navbar_border": False,
    "navbar_fixed": True,
    "layout_boxed": False,
    "footer_fixed": False,
    "sidebar_fixed": True,
    "sidebar": "sidebar-dark-primary",
    "sidebar_nav_small_text": False,
    "sidebar_disable_expand": False,
    "sidebar_nav_child_indent": True,
    "sidebar_nav_compact_style": False,
    "sidebar_nav_legacy_style": False,
    "sidebar_nav_flat_style": False,
    "theme": "default",
    "dark_mode_theme": None,
    "button_classes": {
        "primary": "btn-primary",
        "secondary": "btn-secondary",
        "info": "btn-info",
        "warning": "btn-warning",
        "danger": "btn-danger",
        "success": "btn-success",
    },
}

# ──────────────────────────────────────────────
# Wagtail
# ──────────────────────────────────────────────

WAGTAIL_SITE_NAME = "ITEAG"
WAGTAILADMIN_BASE_URL = env("WAGTAILADMIN_BASE_URL", default="http://localhost:8000")
WAGTAIL_ENABLE_UPDATE_CHECK = False
# Mot de passe et adresse se changent depuis « Mon profil », et nulle part
# ailleurs. Les écrans équivalents de Wagtail contournaient Turnstile (lien de
# réinitialisation), le mot de passe actuel (changement d'adresse) et l'alerte
# envoyée au titulaire.
WAGTAIL_PASSWORD_RESET_ENABLED = False
WAGTAIL_PASSWORD_MANAGEMENT_ENABLED = False
WAGTAIL_EMAIL_MANAGEMENT_ENABLED = False
WAGTAILIMAGES_MAX_UPLOAD_SIZE = 10 * 1024 * 1024  # 10 Mo
# La bibliothèque de documents doit accepter ce que le portail accepte
# (« REGLE_BROCHURE »). Une affiche arrive le plus souvent en image, et l'ODT
# passait déjà le formulaire sans figurer ici : le dépôt par le portail ne
# valide pas le modèle, mais l'administration Wagtail, elle, refusait le même
# fichier.
WAGTAILDOCS_EXTENSIONS = ["pdf", "docx", "doc", "odt", "pptx", "xlsx", "csv", "txt", "jpg", "jpeg", "png", "webp"]
# Une affiche jointe à une actualité s'affiche dans la page. Servie en pièce
# jointe — le comportement par défaut de Wagtail hors PDF — elle se serait
# téléchargée au lieu de se montrer.
WAGTAILDOCS_INLINE_CONTENT_TYPES = ["application/pdf", "image/jpeg", "image/png"]

# Draftail reste l'éditeur natif de Wagtail. La liste est explicite pour que
# tous les champs RichTextField / RichTextBlock partagent le même profil et
# pour éviter qu'une mise à jour modifie silencieusement leur barre d'outils.
# « h1 » reste réservé au titre de page. Les embeds arbitraires sont exclus :
# la CSP stricte n'autorise pas les iframes éditoriales non contrôlées.
WAGTAILADMIN_RICH_TEXT_EDITORS = {
    "default": {
        "WIDGET": "wagtail.admin.rich_text.DraftailRichTextArea",
        "OPTIONS": {
            "features": [
                "h2",
                "h3",
                "h4",
                "h5",
                "h6",
                "bold",
                "italic",
                "underline",
                "strikethrough",
                "superscript",
                "subscript",
                "code",
                "ol",
                "ul",
                "blockquote",
                "align-left",
                "align-center",
                "align-right",
                "align-justify",
                "hr",
                "link",
                "document-link",
                "image",
            ]
        },
    }
}

# ──────────────────────────────────────────────
# Security defaults (overridden per env)
# ──────────────────────────────────────────────

SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_HTTPONLY = True
X_FRAME_OPTIONS = "DENY"
SECURE_CONTENT_TYPE_NOSNIFF = True

# ──────────────────────────────────────────────
# File upload limits
# ──────────────────────────────────────────────

FILE_UPLOAD_MAX_MEMORY_SIZE = 10 * 1024 * 1024  # 10 Mo
DATA_UPLOAD_MAX_MEMORY_SIZE = 10 * 1024 * 1024

# ──────────────────────────────────────────────
# Email
# ──────────────────────────────────────────────

# Boîtes Gmail réelles de l'institut. Le domaine iteag.org ne porte pas de
# messagerie : il ne doit donc pas être utilisé comme expéditeur ni comme
# destinataire technique. contact.iteag@gmail.com est la boîte d'expédition ;
# les réponses fonctionnelles reviennent au secrétariat via Reply-To.
ITEAG_COURRIEL_ENVOI = env("ITEAG_COURRIEL_ENVOI", default="contact.iteag@gmail.com")
ITEAG_COURRIEL_SECRETARIAT = env("ITEAG_COURRIEL_SECRETARIAT", default="secretariat.iteag@gmail.com")
ITEAG_COURRIEL_COPIE = env("ITEAG_COURRIEL_COPIE", default="contact.iteag@gmail.com")

EMAIL_BACKEND = env("EMAIL_BACKEND", default="django.core.mail.backends.console.EmailBackend")
EMAIL_HOST = env("EMAIL_HOST", default="")
EMAIL_PORT = env.int("EMAIL_PORT", default=587)
EMAIL_HOST_USER = env("EMAIL_HOST_USER", default=ITEAG_COURRIEL_ENVOI)
EMAIL_HOST_PASSWORD = env("EMAIL_HOST_PASSWORD", default="")
DEFAULT_FROM_EMAIL = env("DEFAULT_FROM_EMAIL", default=ITEAG_COURRIEL_ENVOI)
EMAIL_FROM_NAME = env("EMAIL_FROM_NAME", default="ITEAG")
SERVER_EMAIL = env("SERVER_EMAIL", default=ITEAG_COURRIEL_ENVOI)
EMAIL_USE_TLS = env.bool("EMAIL_USE_TLS", default=True)
EMAIL_USE_SSL = env.bool("EMAIL_USE_SSL", default=False)
EMAIL_TIMEOUT = env.int("EMAIL_TIMEOUT", default=10)
# Les imports peuvent créer des dizaines de comptes en une transaction. Sans
# cadence, le worker expédie alors un lot quasi instantané : c'est précisément
# le profil que les filtres de réception (notamment Orange) classent facilement
# comme envoi automatisé agressif.
EMAIL_TASK_RATE_LIMIT = env("EMAIL_TASK_RATE_LIMIT", default="6/m")
EMAIL_TEST_RECIPIENT = env("EMAIL_TEST_RECIPIENT", default="")
SITE_URL = env("SITE_URL", default="http://localhost:8000")

# ──────────────────────────────────────────────
# Identité légale de l'éditeur — mentions légales
# ──────────────────────────────────────────────
#
# Ces valeurs ne sont pas des réglages techniques : ce sont les informations que
# la loi impose de publier (LCEN art. 6-III pour les mentions légales, Code de
# la consommation art. L221-5 pour la vente à distance). Elles vivent ici, et
# non en dur dans un gabarit, pour deux raisons : elles ne sont connues que de
# l'ITEAG, et une valeur manquante doit pouvoir bloquer l'ouverture publique.
#
# `verifier_production` refuse une instance de production dont l'une d'elles est
# vide : une page de mentions légales incomplète ne vaut pas mieux qu'une page
# absente, et le manque doit se voir au déploiement plutôt qu'en lecture.
ITEAG_FORME_JURIDIQUE = env("ITEAG_FORME_JURIDIQUE", default="")
# Numéro RNA (W…) pour une association, ou SIREN/SIRET si l'institut en a un.
ITEAG_IMMATRICULATION = env("ITEAG_IMMATRICULATION", default="")
# Personne physique responsable au sens de la LCEN.
ITEAG_DIRECTEUR_PUBLICATION = env("ITEAG_DIRECTEUR_PUBLICATION", default="")
# Numéro de déclaration d'activité de formation, si l'ITEAG en détient un.
# Facultatif : il n'est pas contrôlé par `verifier_production`.
ITEAG_NUMERO_DECLARATION_ACTIVITE = env("ITEAG_NUMERO_DECLARATION_ACTIVITE", default="")
# Hébergeur : raison sociale et adresse complètes, à publier telles quelles.
# La valeur par défaut décrit l'hébergeur documenté dans
# docs/exploitation/coolify.md ; elle reste à confirmer par l'ITEAG.
ITEAG_HEBERGEUR = env("ITEAG_HEBERGEUR", default="OVH SAS")
ITEAG_HEBERGEUR_ADRESSE = env("ITEAG_HEBERGEUR_ADRESSE", default="2 rue Kellermann, 59100 Roubaix, France")

# Date de dernière révision des mentions légales, affichée sur la page publique.
ITEAG_MENTIONS_VERSION = env("ITEAG_MENTIONS_VERSION", default="9 août 2026")

# ──────────────────────────────────────────────
# Cloudflare Turnstile — protection des formulaires publics
# ──────────────────────────────────────────────

CLOUDFLARE_TURNSTILE_SITE_KEY = env("CLOUDFLARE_TURNSTILE_SITE_KEY", default="").strip()
CLOUDFLARE_TURNSTILE_SECRET_KEY = env("CLOUDFLARE_TURNSTILE_SECRET_KEY", default="").strip()
# Avec les deux clés, la protection s'active sans troisième variable. Le
# booléen reste disponible pour une désactivation d'urgence maîtrisée.
CLOUDFLARE_TURNSTILE_ENABLED = env.bool(
    "CLOUDFLARE_TURNSTILE_ENABLED",
    default=bool(CLOUDFLARE_TURNSTILE_SITE_KEY and CLOUDFLARE_TURNSTILE_SECRET_KEY),
)
CLOUDFLARE_TURNSTILE_TIMEOUT = env.float("CLOUDFLARE_TURNSTILE_TIMEOUT", default=5.0)

# ──────────────────────────────────────────────
# Durées de conservation
# ──────────────────────────────────────────────
#
# Une durée de conservation vit à trois endroits : la tâche qui purge, le
# registre des traitements et la politique publiée. Tant qu'elle était recopiée
# dans les trois, elle a divergé — le code appliquait deux ans quand la
# politique en annonçait un, ce qui est une information trompeuse au sens de
# l'article 13 du RGPD, opposable lors d'une réclamation.
#
# Ces constantes sont désormais la seule source. Les tâches lisent ici, et
# `apps/core/test_retention.py` échoue si un document annonce autre chose.
# Changer une durée, c'est changer la ligne ci-dessous **et** les documents que
# le test vérifie : aucun des deux ne peut plus bouger seul.
#
# Valeurs arbitrées le 9 août 2026 — voir `docs/conformite/registre_traitements.md` §3 bis.

# Le cahier des charges engage l'ITEAG sur douze mois de journaux de sécurité,
# et la politique publiée l'annonce déjà. C'est donc le code qui s'aligne.
RETENTION_JOURNAL_AUDIT_JOURS = env.int("RETENTION_JOURNAL_AUDIT_JOURS", default=365)

# La finalité codée — repérer un compte partagé — n'exploite qu'une fenêtre de
# quelques heures. Trois mois laissent de quoi instruire un signalement tardif
# sans conserver un an d'adresses IP nominatives dont personne ne fait rien.
RETENTION_JOURNAL_ACCES_VIDEO_JOURS = env.int("RETENTION_JOURNAL_ACCES_VIDEO_JOURS", default=90)

# Deux durées déjà publiées par la politique de gestion des données, mais que
# rien n'appliquait. Une candidature refusée emporte ses pièces d'identité et
# ses diplômes : c'est le fichier le plus sensible que conserve l'ITEAG.
RETENTION_CANDIDATURES_REFUSEES_JOURS = env.int("RETENTION_CANDIDATURES_REFUSEES_JOURS", default=730)
RETENTION_MESSAGES_CONTACT_JOURS = env.int("RETENTION_MESSAGES_CONTACT_JOURS", default=365)

# ──────────────────────────────────────────────
# Celery
# ──────────────────────────────────────────────

CELERY_BROKER_URL = env("CELERY_BROKER_URL", default="redis://localhost:6379/0")
CELERY_RESULT_BACKEND = env("CELERY_RESULT_BACKEND", default="redis://localhost:6379/0")
CELERY_TASK_ALWAYS_EAGER = env.bool("CELERY_TASK_ALWAYS_EAGER", default=False)
CELERY_TASK_EAGER_PROPAGATES = env.bool("CELERY_TASK_EAGER_PROPAGATES", default=False)
# Repli volontairement désactivé par défaut : en production, perdre le broker
# doit rester visible et ne doit pas créer des tâches dans le processus web.
DOCUMENTS_PDF_LOCAL_FALLBACK = False
CELERY_BROKER_CONNECTION_TIMEOUT = env.float("CELERY_BROKER_CONNECTION_TIMEOUT", default=0.5)
CELERY_BROKER_TRANSPORT_OPTIONS = {
    "socket_connect_timeout": CELERY_BROKER_CONNECTION_TIMEOUT,
    "socket_timeout": CELERY_BROKER_CONNECTION_TIMEOUT,
    "retry_on_timeout": False,
}
CELERY_ACCEPT_CONTENT = ["json"]
CELERY_TASK_SERIALIZER = "json"
CELERY_RESULT_SERIALIZER = "json"
CELERY_TIMEZONE = TIME_ZONE
# Les purges sont fixées à une date, jamais à un intervalle. Beat range la
# mémoire de ses passages dans le conteneur : chaque déploiement l'efface, et un
# « tous les 30 jours » repartait alors de zéro sans jamais arriver à terme.
CELERY_BEAT_SCHEDULE = {
    "elearning-recuperer-videos-bunny": {
        "task": "elearning.recuperer_videos_bunny_en_cours",
        "schedule": 60,
    },
    "elearning-expirer-acces": {
        "task": "elearning.expirer_acces",
        "schedule": crontab(hour=0, minute=5),
    },
    "core-purger-notifications": {
        "task": "core.purger_notifications",
        "schedule": crontab(hour=4, minute=10, day_of_week="sunday"),
    },
    # À heure creuse : la purge balaie une table écrite à chaque requête, et
    # le verrou qu'elle prend se paierait aux heures d'affluence.
    "core-purger-sessions": {
        "task": "core.purger_sessions",
        "schedule": crontab(hour=4, minute=0),
    },
    "core-purger-journal-audit": {
        "task": "core.purger_journal_audit",
        "schedule": crontab(hour=4, minute=20, day_of_month="2"),
    },
    "elearning-purger-journal-acces": {
        "task": "elearning.purger_journal_acces",
        "schedule": crontab(hour=4, minute=30, day_of_month="2"),
    },
    "admissions-purger-candidatures-refusees": {
        "task": "admissions.purger_candidatures_refusees",
        "schedule": crontab(hour=4, minute=40, day_of_month="2"),
    },
    "website-purger-messages-contact": {
        "task": "website.purger_messages_contact",
        "schedule": crontab(hour=4, minute=50, day_of_month="2"),
    },
}

# Sonde de santé. Vide — le défaut — la sonde publie son détail par dépendance
# à qui la consulte : deux booléens, une position tenable et assumée. Renseigné,
# le code de réponse reste public (la supervision et le HEALTHCHECK en vivent)
# mais le détail exige l'en-tête « X-Healthz-Token ». Voir apps/core/views.py.
HEALTHZ_JETON = env("HEALTHZ_JETON", default="")

# ──────────────────────────────────────────────
# Formation vidéo (voir ADR-001 et ADR-002)
# ──────────────────────────────────────────────

# Fournisseur de diffusion des modules protégés — voir ADR-005.
# Les nouveaux médias sont toujours référencés chez un fournisseur externe.
# "local" et "s3" ne subsistent que pour relire d'anciennes références.
ELEARNING_DIFFUSION_VIDEO = env("ELEARNING_DIFFUSION_VIDEO", default="bunny")
# Ancien nom, conservé le temps que les environnements soient mis à jour.
ELEARNING_STOCKAGE_VIDEO = ELEARNING_DIFFUSION_VIDEO

# Fournisseurs admis pour le contenu public (bandes-annonces du catalogue).
# Ils ne protègent rien : le modèle refuse de les rattacher à un module
# restreint, cette liste ne sert qu'à autoriser leurs origines dans la CSP.
ELEARNING_DIFFUSION_PUBLIQUE = env.list("ELEARNING_DIFFUSION_PUBLIQUE", default=["youtube", "vimeo"])

# Dérogation de démonstration lue par le modèle uniquement lorsque DEBUG=True.
# Elle ne peut donc jamais assouplir la sécurité d'une instance de production.
ELEARNING_AUTORISER_VIDEO_PUBLIQUE_EN_DEV = False

AWS_STORAGE_BUCKET_NAME_VIDEOS = env("AWS_STORAGE_BUCKET_NAME_VIDEOS", default="iteag-videos")

# Bunny Stream. La clé de signature ne quitte jamais le serveur : elle sert à
# calculer les jetons de lecture, jamais à être transmise au navigateur.
BUNNY_ZONE_DIFFUSION = env("BUNNY_ZONE_DIFFUSION", default="").strip().rstrip("/")
# Compatibilité avec les configurations déjà saisies sous la forme
# « vz-xxxx.b-cdn.net ». Une origine de diffusion doit être absolue dans le
# navigateur ; sans schéma, elle devient une adresse relative au site et aucun
# manifeste HLS ne peut être chargé.
if BUNNY_ZONE_DIFFUSION and "://" not in BUNNY_ZONE_DIFFUSION:
    BUNNY_ZONE_DIFFUSION = f"https://{BUNNY_ZONE_DIFFUSION}"
BUNNY_CLE_SIGNATURE = env("BUNNY_CLE_SIGNATURE", default="")
# Liaison du jeton à l'adresse IP : plus strict, mais coupe la lecture quand
# l'adresse change en cours de séance — fréquent en mobile.
BUNNY_LIER_ADRESSE_IP = env.bool("BUNNY_LIER_ADRESSE_IP", default=False)

# API Stream, employée pour les seuls chapitres éditoriaux du lecteur — jamais
# sur le chemin critique de lecture, qui signe le HLS localement. Ces deux
# valeurs étaient lues directement dans `os.environ` : elles échappaient donc à
# `verifier_production`, et leur absence dégradait en silence — le lecteur
# fonctionnait, sans jamais afficher de chapitres, et rien ne le disait.
BUNNY_STREAM_LIBRARY_ID = env("BUNNY_STREAM_LIBRARY_ID", default="").strip()
BUNNY_STREAM_API_KEY = env("BUNNY_STREAM_API_KEY", default="").strip()

# Nombre de lectures simultanées tolérées par compte. 1 = un seul appareil à la
# fois, ce qui rend le partage de compte inconfortable sans gêner un usage normal.
ELEARNING_FLUX_SIMULTANES_MAX = env.int("ELEARNING_FLUX_SIMULTANES_MAX", default=1)
ELEARNING_FLUX_TTL = 900

# Intervalle des signaux de progression envoyés par le lecteur (secondes).
ELEARNING_INTERVALLE_SIGNAL = 15

# ──────────────────────────────────────────────
# Session
# ──────────────────────────────────────────────

SESSION_ENGINE = "django.contrib.sessions.backends.db"
SESSION_COOKIE_AGE = 1800  # 30 minutes
SESSION_SAVE_EVERY_REQUEST = True

# ──────────────────────────────────────────────
# Content Security Policy (django-csp)
# ──────────────────────────────────────────────

_turnstile_origins = ["https://challenges.cloudflare.com"] if CLOUDFLARE_TURNSTILE_ENABLED else []
_openstreetmap_frame_origins = ["https://www.openstreetmap.org"]
from csp.constants import NONCE  # noqa: E402

CONTENT_SECURITY_POLICY = {
    "DIRECTIVES": {
        "default-src": ["'self'"],
        # « NONCE » est une sentinelle de django-csp 4 : elle est remplacée à
        # chaque réponse par le nonce de la requête. Elle autorise un bloc en
        # ligne précis — la configuration JSON que les bundles Wagtail lisent au
        # démarrage — sans ouvrir « unsafe-inline » à toute la page. Un script
        # injecté ne connaît pas le nonce de la requête.
        #
        # Le premier jet déclarait « include-nonce-in », qui est la forme de
        # django-csp 3. La version 4 l'ignore **en silence** : le bloc portait
        # bien son attribut, l'en-tête ne le reprenait pas, et le navigateur
        # continuait de l'écarter.
        "script-src": [NONCE, "'self'", *_turnstile_origins],
        "style-src": ["'self'"],
        "style-src-elem": ["'self'"],
        "style-src-attr": ["'none'"],
        "img-src": ["'self'", "data:"],
        "media-src": ["'self'", "blob:"],
        "font-src": ["'self'"],
        "connect-src": ["'self'"],
        "frame-src": [*_turnstile_origins, *_openstreetmap_frame_origins],
        "object-src": ["'none'"],
        "base-uri": ["'self'"],
        "form-action": ["'self'"],
    },
}

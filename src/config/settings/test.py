"""
Django settings — Test environment.
"""

from .base import *  # noqa: F401, F403

DEBUG = False
SECRET_KEY = "test-secret-key-not-for-production"

# Les tests locaux restent instantanés avec SQLite. En CI, DATABASE_URL est
# fourni et la suite exerce réellement PostgreSQL, comme en production.
if not env("DATABASE_URL", default=""):  # noqa: F405
    DATABASES = {  # noqa: F811
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": ":memory:",
        }
    }

PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.MD5PasswordHasher",
]

EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"

# L'identité d'envoi est celle de la production : le relais Gmail de l'institut.
# Un compte SMTP personnel présent dans le .env local ne doit pas changer
# l'expéditeur que les tests vérifient.
EMAIL_HOST = "smtp.gmail.com"
EMAIL_HOST_USER = "contact.iteag@gmail.com"
EMAIL_HOST_PASSWORD = ""
ITEAG_COURRIEL_ENVOI = "contact.iteag@gmail.com"
ITEAG_COURRIEL_SECRETARIAT = "secretariat.iteag@gmail.com"
ITEAG_COURRIEL_COPIE = "contact.iteag@gmail.com"
DEFAULT_FROM_EMAIL = ITEAG_COURRIEL_ENVOI
EMAIL_FROM_NAME = "ITEAG"

STATICFILES_STORAGE = "django.contrib.staticfiles.storage.StaticFilesStorage"

# Le personnel réel, s'il est déclaré dans le .env local, ne concerne pas les tests.
ITEAG_PERSONNEL = []

AXES_ENABLED = False

# Le second facteur est vérifié par ses propres tests, qui le réactivent
# explicitement. L'imposer partout obligerait chaque test d'espace
# administratif à jouer l'enrôlement, sans rien démontrer de plus.
OTP_ENFORCE = False

CELERY_TASK_ALWAYS_EAGER = True
CELERY_TASK_EAGER_PROPAGATES = True

WAGTAIL_ENABLE_UPDATE_CHECK = False

# Les tests Turnstile dédiés le réactivent avec override_settings. Les secrets
# présents dans le .env local ne doivent pas modifier le résultat du reste de la suite.
CLOUDFLARE_TURNSTILE_ENABLED = False

CONTENT_SECURITY_POLICY = None
CONTENT_SECURITY_POLICY_REPORT_ONLY = None

"""Sans effet : l'invitation qu'elle renvoyait est partie en septembre 2026.

Voir la migration 0007 : le nom du fichier doit rester celui que connaît la base
en service.
"""

from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [
        ("accounts", "0009_nettoyer_adresses_iteag"),
    ]

    operations = []

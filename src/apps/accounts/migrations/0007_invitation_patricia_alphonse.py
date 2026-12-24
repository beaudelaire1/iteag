"""Sans effet : l'invitation qu'elle envoyait est partie en septembre 2026.

Son contenu désignait une personne et son adresse dans un dépôt public. Le nom
du fichier ne peut pas changer : il est inscrit dans l'historique de la base en
service, et les migrations suivantes en dépendent.
"""

from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [
        ("accounts", "0006_personnel_iteag"),
    ]

    operations = []

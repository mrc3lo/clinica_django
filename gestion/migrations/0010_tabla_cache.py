"""
Crea la tabla de la caché compartida (config.settings.CACHES), que guarda los contadores de
intentos de login y de solicitudes a la encuesta. Se crea sola al ejecutar «migrate».
"""

from django.core.management import call_command
from django.db import migrations


def crear_tabla_cache(apps, schema_editor):
    call_command('createcachetable', verbosity=0)


class Migration(migrations.Migration):

    dependencies = [
        ('gestion', '0009_clinicas_obligatorias'),
    ]

    operations = [
        migrations.RunPython(crear_tabla_cache, migrations.RunPython.noop),
    ]

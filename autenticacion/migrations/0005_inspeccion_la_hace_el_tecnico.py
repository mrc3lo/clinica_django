"""
La inspección visual previa la hace el técnico en taller y no Recepción: actualiza la descripción de los
perfiles del sistema (solo si todavía tienen el texto original, para no pisar cambios del administrador).
"""

from django.db import migrations

CAMBIOS = {
    'recepcion': ('Recibe los equipos, hace la inspección visual y asigna el técnico.',
                  'Recibe los equipos y asigna el técnico (la inspección visual la hace el técnico).'),
    'tecnico': ('Atiende los equipos que tiene asignados y los entrega al cliente.',
                'Atiende los equipos que tiene asignados: inspección visual, trabajo en taller y entrega al cliente.'),
}


def actualizar(apps, schema_editor):
    Perfil = apps.get_model('autenticacion', 'Perfil')
    for codigo, (antes, despues) in CAMBIOS.items():
        Perfil.objects.filter(codigo=codigo, descripcion=antes).update(descripcion=despues)


class Migration(migrations.Migration):

    dependencies = [
        ('autenticacion', '0004_perfiles'),
    ]

    operations = [
        migrations.RunPython(actualizar, migrations.RunPython.noop),
    ]

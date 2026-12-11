"""Perfiles de acceso dinámicos: crea los 4 perfiles del sistema y se los asigna a los usuarios según su rol."""

from django.db import migrations, models
import django.db.models.deletion

PERFILES = {
    'admin': ('Administrador General', 'Acceso total a todo el sistema. No se puede editar ni dar de baja.', {}),
    'docente': ('Docente Supervisor', 'Supervisa a los estudiantes: panel, equipos por estudiante y métricas.',
                {'panel': ['C'], 'estudiantes': ['C'], 'metricas': ['C'], 'bitacora': ['C', 'I'],
                 'equipos_todos': ['C'], 'datos_personales': ['C']}),
    'recepcion': ('Recepción y Atención', 'Recibe los equipos, hace la inspección visual y asigna el técnico.',
                  {'preinscripcion': ['I'], 'recepcion': ['C', 'I', 'M'], 'equipos_todos': ['C'],
                   'datos_personales': ['C']}),
    'tecnico': ('Estudiante Técnico de Taller', 'Atiende los equipos que tiene asignados y los entrega al cliente.',
                {'taller': ['C', 'M'], 'entrega': ['C', 'M'], 'bitacora': ['C', 'I']}),
}


def crear_perfiles(apps, schema_editor):
    Perfil = apps.get_model('autenticacion', 'Perfil')
    Usuario = apps.get_model('autenticacion', 'Usuario')
    for codigo, (nombre, descripcion, permisos) in PERFILES.items():
        perfil, _ = Perfil.objects.get_or_create(codigo=codigo, defaults={
            'nombre': nombre, 'descripcion': descripcion, 'permisos': permisos})
        Usuario.objects.filter(rol=codigo, perfil__isnull=True).update(perfil=perfil)


class Migration(migrations.Migration):

    dependencies = [
        ('autenticacion', '0003_alter_usuario_rol'),
    ]

    operations = [
        migrations.CreateModel(
            name='Perfil',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('nombre', models.CharField(max_length=60, unique=True, verbose_name='Nombre del perfil')),
                ('descripcion', models.CharField(blank=True, default='', max_length=250, verbose_name='Descripción')),
                ('codigo', models.CharField(blank=True, max_length=20, null=True, unique=True, verbose_name='Código (solo perfiles del sistema)')),
                ('vigente', models.BooleanField(default=True, verbose_name='¿Vigente?')),
                ('permisos', models.JSONField(blank=True, default=dict, verbose_name='Permisos por aplicación')),
                ('creado_en', models.DateTimeField(auto_now_add=True, verbose_name='Creado el')),
            ],
            options={
                'verbose_name': 'Perfil de acceso',
                'verbose_name_plural': 'Perfiles de acceso',
                'ordering': ['codigo', 'nombre'],
            },
        ),
        migrations.AddField(
            model_name='usuario',
            name='perfil',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='usuarios', to='autenticacion.perfil', verbose_name='Perfil de acceso'),
        ),
        migrations.RunPython(crear_perfiles, migrations.RunPython.noop),
    ]

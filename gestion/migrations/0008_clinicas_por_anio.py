import django.db.models.deletion
from django.db import migrations, models
from django.utils import timezone


def repartir_en_ediciones(apps, schema_editor):
    """
    Los equipos que ya existen se reparten en una edición por año de ingreso (la más reciente queda Activa).
    Si no hay datos, se crea la edición del año actual para que el sistema parta con una Clínica abierta.
    """
    Clinica = apps.get_model('gestion', 'Clinica')
    Orden = apps.get_model('gestion', 'OrdenServicio')
    Plantilla = apps.get_model('gestion', 'PlantillaChecklist')
    Encuesta = apps.get_model('gestion', 'EncuestaCliente')

    anios = sorted({timezone.localtime(o.fecha_ingreso).year for o in Orden.objects.all()}) or [timezone.localtime().year]
    ultimo = anios[-1]
    ediciones = {}
    for anio in anios:
        ediciones[anio] = Clinica.objects.create(
            anio=anio, nombre=f'Clínica del PC {anio}',
            estado='Activa' if anio == ultimo else 'Cerrada',
            cerrada_en=None if anio == ultimo else timezone.now())

    for orden in Orden.objects.all():
        orden.clinica = ediciones[timezone.localtime(orden.fecha_ingreso).year]
        orden.save(update_fields=['clinica'])
    Plantilla.objects.update(clinica=ediciones[ultimo])
    for encuesta in Encuesta.objects.all():
        reciente = Orden.objects.filter(dispositivo__propietario=encuesta.propietario).order_by('-fecha_ingreso').first()
        encuesta.clinica = reciente.clinica if reciente else ediciones[ultimo]
        encuesta.save(update_fields=['clinica'])


class Migration(migrations.Migration):

    dependencies = [
        ('gestion', '0007_prueba_conjunta'),
    ]

    operations = [
        migrations.CreateModel(
            name='Clinica',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('anio', models.PositiveSmallIntegerField(unique=True, verbose_name='Año')),
                ('nombre', models.CharField(max_length=80, verbose_name='Nombre de la edición')),
                ('estado', models.CharField(choices=[('Activa', 'Activa'), ('Cerrada', 'Cerrada')], default='Activa', max_length=10)),
                ('creada_en', models.DateTimeField(auto_now_add=True)),
                ('cerrada_en', models.DateTimeField(blank=True, null=True)),
            ],
            options={'ordering': ['-anio']},
        ),
        migrations.AddField(
            model_name='ordenservicio', name='clinica',
            field=models.ForeignKey(null=True, on_delete=django.db.models.deletion.PROTECT, related_name='ordenes', to='gestion.clinica', verbose_name='Clínica del PC (año)'),
        ),
        migrations.AddField(
            model_name='plantillachecklist', name='clinica',
            field=models.ForeignKey(null=True, on_delete=django.db.models.deletion.CASCADE, related_name='plantillas', to='gestion.clinica', verbose_name='Clínica del PC (año)'),
        ),
        migrations.AddField(
            model_name='encuestacliente', name='clinica',
            field=models.ForeignKey(null=True, on_delete=django.db.models.deletion.CASCADE, related_name='encuestas', to='gestion.clinica', verbose_name='Clínica del PC (año)'),
        ),
        migrations.RunPython(repartir_en_ediciones, migrations.RunPython.noop),
    ]

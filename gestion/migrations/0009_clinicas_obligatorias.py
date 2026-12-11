import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('gestion', '0008_clinicas_por_anio'),
    ]

    operations = [
        migrations.AlterField(
            model_name='ordenservicio', name='clinica',
            field=models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='ordenes', to='gestion.clinica', verbose_name='Clínica del PC (año)'),
        ),
        migrations.AlterField(
            model_name='plantillachecklist', name='clinica',
            field=models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='plantillas', to='gestion.clinica', verbose_name='Clínica del PC (año)'),
        ),
        migrations.AlterUniqueTogether(name='plantillachecklist', unique_together={('clinica', 'tipo_servicio', 'codigo')}),
        migrations.AlterField(
            model_name='encuestacliente', name='clinica',
            field=models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='encuestas', to='gestion.clinica', verbose_name='Clínica del PC (año)'),
        ),
        migrations.AlterField(
            model_name='encuestacliente', name='propietario',
            field=models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='encuestas', to='gestion.propietario'),
        ),
        migrations.AlterUniqueTogether(name='encuestacliente', unique_together={('propietario', 'clinica')}),
    ]

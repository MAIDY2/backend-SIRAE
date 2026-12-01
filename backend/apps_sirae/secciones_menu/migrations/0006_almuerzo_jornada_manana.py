from django.db import migrations


def asignar_almuerzo_a_manana(apps, schema_editor):
    SeccionMenu = apps.get_model('secciones_menu', 'SeccionMenu')
    Jornada = apps.get_model('jornadas', 'Jornada')

    j_manana = (
        Jornada.objects.filter(nombre_jornada__icontains='mañan').first()
        or Jornada.objects.order_by('id_jornada').first()
    )
    if not j_manana:
        return

    SeccionMenu.objects.filter(nombre_seccion__iexact='Almuerzo').update(id_jornada=j_manana)


class Migration(migrations.Migration):

    dependencies = [
        ('secciones_menu', '0005_limpiar_secciones_canonicas'),
    ]

    operations = [
        migrations.RunPython(asignar_almuerzo_a_manana, migrations.RunPython.noop),
    ]

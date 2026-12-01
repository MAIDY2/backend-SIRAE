from rest_framework import serializers

from ..models import AsistenciaDiaria


class AsistenciaDiariaSerializer(serializers.ModelSerializer):
    jornada = serializers.CharField(write_only=True, required=False, allow_blank=True)

    class Meta:
        model = AsistenciaDiaria
        fields = ['id_asistencia', 'id_grado', 'fecha', 'ninos_presentes', 'id_usuario_manipuladora', 'jornada']

    def validate(self, attrs):
        jornada_raw = str(attrs.pop('jornada', '') or '').strip().lower()
        ninos = attrs.get('ninos_presentes')
        grado = attrs.get('id_grado') or getattr(self.instance, 'id_grado', None)
        request = self.context.get('request')
        user = getattr(request, 'user', None) if request else None

        if ninos is not None and grado is not None and user and getattr(user, 'id_sede_id', None):
            from apps_sirae.contratos_pae.models import DistribucionSede, DistribucionGrado

            dist_sede = (
                DistribucionSede.objects
                .filter(id_sede_id=user.id_sede_id, id_contrato__estado__iexact='Activo')
                .order_by('-id_contrato_id')
                .first()
            )
            if dist_sede and DistribucionGrado.objects.filter(id_distribucion_sede=dist_sede, cupos_asignados__gt=0).exists():
                dg = DistribucionGrado.objects.filter(id_distribucion_sede=dist_sede, id_grado=grado).first()
                if not dg:
                    max_cupos = 0
                elif 'tard' in jornada_raw and (dg.cupos_manana > 0 or dg.cupos_tarde > 0):
                    max_cupos = dg.cupos_tarde
                elif ('mañan' in jornada_raw or 'manan' in jornada_raw) and (dg.cupos_manana > 0 or dg.cupos_tarde > 0):
                    max_cupos = dg.cupos_manana
                else:
                    max_cupos = dg.cupos_asignados

                if int(ninos) > int(max_cupos):
                    raise serializers.ValidationError({
                        'ninos_presentes': (
                            f'La asistencia ({ninos}) supera el límite de cupos del contrato '
                            f'({max_cupos}) para {grado.nombre_grado}.'
                        )
                    })

        return attrs
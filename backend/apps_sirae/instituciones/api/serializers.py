from rest_framework import serializers
from ..models import Institucion, SupervisorInstitucion


class InstitucionSerializer(serializers.ModelSerializer):
    administrador_asignado = serializers.SerializerMethodField()
    supervisor_asignado = serializers.SerializerMethodField()
    sedes = serializers.SerializerMethodField()

    class Meta:
        model = Institucion
        fields = '__all__'

    def get_sedes(self, obj):
        return [
            {
                'id_sede': s.id_sede,
                'nombre_sede': s.nombre_sede,
                'codigo_dane': s.codigo_dane,
                'direccion': s.direccion,
                'telefono': s.telefono,
                'estado': s.estado,
            }
            for s in obj.sedes.all()
        ]

    def get_administrador_asignado(self, obj):
        admins_map = self.context.get('admins_por_inst')
        if admins_map is not None:
            admin = admins_map.get(obj.id_institucion)
        else:
            from apps_sirae.usuarios.models import Usuario
            from django.db.models import Q
            admin = Usuario.objects.filter(
                id_institucion=obj,
                is_active=True,
            ).filter(
                Q(rol__nombre__iexact='Administrador')
                | Q(rol__nombre__iexact='administrador')
                | Q(rol__nombre__iexact='admin')
                | Q(rol__nombre__iexact='Administrador Institucional')
                | (Q(rol__nombre__icontains='admin') & ~Q(rol__nombre__icontains='super'))
            ).first()
        if admin:
            return {
                'id_usuario': admin.id_usuario,
                'nombre_completo': admin.nombre_completo,
                'correo': admin.correo
            }
        return None

    def get_supervisor_asignado(self, obj):
        rel = next(iter(obj.supervisores_asignados.all()), None)
        if rel and rel.id_supervisor and rel.id_supervisor.is_active:
            return {
                'id_usuario': rel.id_supervisor.id_usuario,
                'nombre_completo': rel.id_supervisor.nombre_completo,
                'correo': rel.id_supervisor.correo
            }
        return None


class SupervisorInstitucionSerializer(serializers.ModelSerializer):
    institucion_nombre = serializers.CharField(source='id_institucion.nombre_institucion', read_only=True)
    supervisor_nombre = serializers.CharField(source='id_supervisor.nombre_completo', read_only=True)

    class Meta:
        model = SupervisorInstitucion
        fields = [
            'id_supervisor_institucion',
            'id_supervisor',
            'supervisor_nombre',
            'id_institucion',
            'institucion_nombre',
            'fecha_asignacion',
        ]

    def validate(self, attrs):
        id_inst = attrs.get('id_institucion') or (
            self.instance.id_institucion if self.instance else None
        )
        id_sup = attrs.get('id_supervisor') or (
            self.instance.id_supervisor if self.instance else None
        )

        if id_inst and not id_inst.es_activa():
            raise serializers.ValidationError({
                'id_institucion': (
                    f"No se puede asignar la institución '{id_inst.nombre_institucion}' "
                    "porque se encuentra en estado inactivo."
                )
            })

        if id_sup and not id_sup.es_supervisor():
            raise serializers.ValidationError({
                'id_supervisor': (
                    "Solo los usuarios con rol de Supervisor pueden tener "
                    "múltiples instituciones asignadas mediante esta relación."
                )
            })

        # Regla de negocio PAE: Una institución solo puede tener un único Supervisor responsable
        filtro = SupervisorInstitucion.objects.filter(id_institucion=id_inst)
        if self.instance:
            filtro = filtro.exclude(pk=self.instance.pk)
        if id_sup:
            filtro = filtro.exclude(id_supervisor=id_sup)

        rel_existente = filtro.select_related('id_supervisor', 'id_institucion').first()
        if rel_existente:
            sup_nom = rel_existente.id_supervisor.nombre_completo if rel_existente.id_supervisor else f"ID {rel_existente.id_supervisor_id}"
            inst_nom = rel_existente.id_institucion.nombre_institucion if rel_existente.id_institucion else "esta institución"
            raise serializers.ValidationError({
                'id_institucion': f"La institución '{inst_nom}' ya está asignada al Supervisor '{sup_nom}'. Cada institución solo puede tener un único Supervisor responsable."
            })
        return attrs

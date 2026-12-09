from django.db.models import Q
from rest_framework.viewsets import ModelViewSet

from apps_sirae.menus.models import Menu
from apps_sirae.menus.api.serializer import MenuSerializer
from apps_sirae.usuarios.permissions import IsJefaSupervisorOrAdminRole


class MenuApiViewSet(ModelViewSet):

    serializer_class = MenuSerializer
    queryset = Menu.objects.all()
    permission_classes = [IsJefaSupervisorOrAdminRole]
    pagination_class = None

    def get_queryset(self):
        qs = Menu.objects.all().order_by('-fecha', '-id_menu')
        user = getattr(self.request, 'user', None)
        if not user or not getattr(user, 'is_authenticated', False):
            return qs.none()

        if getattr(user, 'es_super_administrador', None) and user.es_super_administrador():
            return qs

        # Jefa de manipuladoras / Manipuladora: aislada a su propia sede
        if (
            (getattr(user, 'es_jefa_manipuladoras', None) and user.es_jefa_manipuladoras())
            or (getattr(user, 'es_manipuladora', None) and user.es_manipuladora())
        ):
            sede_id = getattr(user, 'id_sede_id', None)
            if not sede_id:
                return qs.none()
            from apps_sirae.contratos_pae.models import DistribucionSede
            contratos_sede = list(
                DistribucionSede.objects.filter(id_sede_id=sede_id).values_list('id_contrato_id', flat=True)
            )
            tag_sede = f'[SEDE:{sede_id}]'
            if contratos_sede:
                return qs.filter(
                    Q(informacion_nutricional__icontains=tag_sede)
                    | (Q(id_contrato__in=contratos_sede) & ~Q(informacion_nutricional__icontains='[SEDE:'))
                )
            return qs.filter(informacion_nutricional__icontains=tag_sede)

        # Administrador: aislado a su institución
        if getattr(user, 'es_administrador', None) and user.es_administrador():
            inst_id = getattr(user, 'id_institucion_id', None)
            if not inst_id:
                return qs.none()
            from apps_sirae.contratos_pae.models import Contrato
            from apps_sirae.sedes.models import Sede
            contratos_inst = list(Contrato.objects.filter(id_institucion_id=inst_id).values_list('id_contrato', flat=True))
            sedes_inst = list(Sede.objects.filter(id_institucion_id=inst_id).values_list('id_sede', flat=True))
            q = Q(id_contrato__in=contratos_inst)
            for sid in sedes_inst:
                q |= Q(informacion_nutricional__icontains=f'[SEDE:{sid}]')
            return qs.filter(q)

        # Supervisor: aislado a sus instituciones/contratos asignados si los tiene
        if getattr(user, 'es_supervisor', None) and user.es_supervisor():
            from apps_sirae.contratos_pae.models import Contrato
            from apps_sirae.sedes.models import Sede
            user_id = getattr(user, 'id_usuario', None) or getattr(user, 'pk', None)
            inst_ids = set()
            if getattr(user, 'id_institucion_id', None):
                inst_ids.add(user.id_institucion_id)
            if user_id:
                try:
                    from apps_sirae.supervisor_instituciones.models import SupervisorInstitucion
                    inst_ids.update(
                        SupervisorInstitucion.objects.filter(id_supervisor_id=user_id).values_list('id_institucion_id', flat=True)
                    )
                except Exception:
                    pass
                inst_ids.update(
                    Contrato.objects.filter(id_usuario_supervisor_id=user_id, id_institucion__isnull=False)
                    .values_list('id_institucion_id', flat=True)
                )
            q_contrato = Q(id_institucion_id__in=inst_ids) if inst_ids else Q(pk__in=[])
            if user_id:
                q_contrato = q_contrato | Q(id_usuario_supervisor_id=user_id)
            contratos_sup = set(Contrato.objects.filter(q_contrato).values_list('id_contrato', flat=True))
            sedes_sup = list(Sede.objects.filter(id_institucion_id__in=inst_ids).values_list('id_sede', flat=True)) if inst_ids else []
            if contratos_sup or sedes_sup:
                q = Q(id_contrato__in=contratos_sup)
                for sid in sedes_sup:
                    q |= Q(informacion_nutricional__icontains=f'[SEDE:{sid}]')
                return qs.filter(q)
            return qs

        return qs

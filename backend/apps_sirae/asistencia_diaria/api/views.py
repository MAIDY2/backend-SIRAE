from rest_framework import viewsets
from rest_framework.permissions import BasePermission, SAFE_METHODS

from ..models import AsistenciaDiaria
from .serializer import AsistenciaDiariaSerializer
from apps_sirae.usuarios.permissions import IsJefaRole


class IsJefaOrManipuladoraReadOnly(BasePermission):
    """
    La Jefa de Manipuladoras puede consultar y registrar asistencia diaria;
    la Manipuladora puede consultarla en modo solo lectura.
    """
    message = "Acceso restringido: Se requiere el rol de Jefa de manipuladoras."

    def has_permission(self, request, view):
        if not (request.user and request.user.is_authenticated):
            return False
        if getattr(request.user, 'es_jefa_manipuladoras', lambda: False)():
            return True
        if request.method in SAFE_METHODS and getattr(request.user, 'es_manipuladora', lambda: False)():
            return True
        return False


class AsistenciaDiariaViewSet(viewsets.ModelViewSet):
    queryset = AsistenciaDiaria.objects.all().order_by(
        '-fecha',
        '-id_asistencia'
    )

    serializer_class = AsistenciaDiariaSerializer

    def get_queryset(self):
        qs = AsistenciaDiaria.objects.all().order_by('-fecha', '-id_asistencia')
        fecha = self.request.query_params.get('fecha')
        fecha_desde = self.request.query_params.get('fecha_desde')
        if fecha:
            qs = qs.filter(fecha=fecha)
        if fecha_desde:
            qs = qs.filter(fecha__gte=fecha_desde)
        user = getattr(self.request, 'user', None)
        if not user or not getattr(user, 'is_authenticated', False):
            return qs.none()

        if getattr(user, 'es_super_administrador', lambda: False)():
            return qs

        from apps_sirae.usuarios.models import Usuario
        user_id = getattr(user, 'id_usuario', None) or getattr(user, 'pk', None)
        sede_id = getattr(user, 'id_sede_id', None)
        inst_id = getattr(user, 'id_institucion_id', None)

        if getattr(user, 'es_jefa_manipuladoras', lambda: False)() or getattr(user, 'es_manipuladora', lambda: False)():
            if sede_id:
                ids_sede = list(Usuario.objects.filter(id_sede_id=sede_id).values_list('id_usuario', flat=True))
                if user_id and user_id not in ids_sede:
                    ids_sede.append(user_id)
                return qs.filter(id_usuario_manipuladora__in=ids_sede) if ids_sede else qs.none()
            if inst_id:
                ids_inst = list(Usuario.objects.filter(id_institucion_id=inst_id).values_list('id_usuario', flat=True))
                return qs.filter(id_usuario_manipuladora__in=ids_inst) if ids_inst else qs.none()
            return qs.filter(id_usuario_manipuladora=user_id) if user_id else qs.none()

        if getattr(user, 'es_administrador', lambda: False)() and inst_id:
            ids_inst = list(Usuario.objects.filter(id_institucion_id=inst_id).values_list('id_usuario', flat=True))
            return qs.filter(id_usuario_manipuladora__in=ids_inst) if ids_inst else qs.none()

        return qs

    def get_permissions(self):
        if self.request.method in SAFE_METHODS:
            return [IsJefaOrManipuladoraReadOnly()]
        return [IsJefaRole()]

    def perform_create(self, serializer):
        serializer.save(
            id_usuario_manipuladora=self.request.user.id_usuario
        )

    def perform_update(self, serializer):
        serializer.save(
            id_usuario_manipuladora=self.request.user.id_usuario
        )
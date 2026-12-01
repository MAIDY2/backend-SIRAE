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
from datetime import date
from django.utils.dateparse import parse_date
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from apps_sirae.preparacion_asignada.models import PreparacionAsignada
from apps_sirae.preparacion_asignada.services import (
    calcular_consumo_plato,
    finalizar_plato_y_descontar,
)
from apps_sirae.usuarios.authentication import OptionalJWTAuthentication

# AQUÍ ESTÁ EL TRUCO: Usamos .serializer (sin S) para que coincida con tu archivo
from .serializer import PreparacionAsignadaSerializer

class PreparacionAsignadaApiViewSet(viewsets.ModelViewSet):
    queryset = PreparacionAsignada.objects.all().order_by('-fecha', '-id_preparacion_asignada')
    serializer_class = PreparacionAsignadaSerializer
    permission_classes = [AllowAny]
    authentication_classes = [OptionalJWTAuthentication]

    def get_queryset(self):
        queryset = super().get_queryset()
        query_params = self.request.query_params

        filters = {
            'estado_preparacion': query_params.get('estado') or query_params.get('estado_preparacion'),
            'id_menu': query_params.get('id_menu'),
            'id_plato': query_params.get('id_plato'),
            'id_usuario_manipuladora': query_params.get('id_usuario_manipuladora'),
            'id_turno': query_params.get('id_turno'),
            'fecha': query_params.get('fecha'),
        }
        return queryset.filter(**{
            field: value for field, value in filters.items() if value not in (None, '')
        })

    @action(detail=False, methods=['get'], url_path='calcular-ingredientes')
    def calcular_ingredientes(self, request):
        id_plato = request.query_params.get('id_plato')
        if not id_plato:
            return Response({'detail': 'id_plato es requerido.'}, status=status.HTTP_400_BAD_REQUEST)

        id_sede = request.query_params.get('id_sede') or getattr(request.user, 'id_sede_id', None)
        fecha_str = request.query_params.get('fecha')
        fecha = parse_date(fecha_str) if fecha_str else date.today()
        if not fecha:
            return Response({'detail': 'Formato de fecha inválido (use YYYY-MM-DD).'}, status=status.HTTP_400_BAD_REQUEST)

        componente = request.query_params.get('componente')
        try:
            resultado = calcular_consumo_plato(
                id_plato=int(id_plato),
                id_sede=int(id_sede) if id_sede else None,
                fecha=fecha,
                componente=componente,
            )
        except ValueError as exc:
            return Response({'detail': str(exc)}, status=status.HTTP_404_NOT_FOUND)
        return Response(resultado, status=status.HTTP_200_OK)

    @action(detail=False, methods=['post'], url_path='finalizar-plato')
    def finalizar_plato(self, request):
        id_plato = request.data.get('id_plato')
        id_sede = request.data.get('id_sede') or getattr(request.user, 'id_sede_id', None)
        if not id_plato or not id_sede:
            return Response(
                {'detail': 'id_plato e id_sede son requeridos.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        fecha_str = request.data.get('fecha')
        fecha = parse_date(str(fecha_str)) if fecha_str else date.today()
        if not fecha:
            return Response({'detail': 'Formato de fecha inválido (use YYYY-MM-DD).'}, status=status.HTTP_400_BAD_REQUEST)

        sustituciones = request.data.get('sustituciones') or None
        ingredientes_usados = request.data.get('ingredientes_usados')
        forzar = bool(request.data.get('forzar', False))

        try:
            resultado = finalizar_plato_y_descontar(
                id_plato=int(id_plato),
                id_sede=int(id_sede),
                fecha=fecha,
                usuario=request.user,
                sustituciones=sustituciones,
                ingredientes_usados=ingredientes_usados,
                forzar=forzar,
            )
        except ValueError as exc:
            return Response({'detail': str(exc)}, status=status.HTTP_404_NOT_FOUND)

        if not resultado.get('ok'):
            return Response(resultado, status=status.HTTP_400_BAD_REQUEST)
        return Response(resultado, status=status.HTTP_200_OK)
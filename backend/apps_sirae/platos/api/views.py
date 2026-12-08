from collections import defaultdict
from rest_framework.response import Response
from rest_framework.viewsets import ModelViewSet

from ..models import Plato
from .serializer import PlatoSerializer
from apps_sirae.pasospreparacion.models import pasospreparacion
from apps_sirae.usuarios.permissions import IsJefaSupervisorOrAdminRole


class PlatoApiViewSet(ModelViewSet):
    serializer_class = PlatoSerializer
    queryset = (
        Plato.objects.all()
        .select_related('id_seccion')
        .prefetch_related('receta_componentes__id_ingrediente')
        .order_by('nombre_plato')
    )
    permission_classes = [IsJefaSupervisorOrAdminRole]

    def list(self, request, *args, **kwargs):
        queryset = self.filter_queryset(self.get_queryset())
        page = self.paginate_queryset(queryset)
        items = list(page) if page is not None else list(queryset)

        plato_ids = [p.id_plato for p in items]
        pasos_por_plato = defaultdict(list)
        if plato_ids:
            for paso in pasospreparacion.objects.filter(id_plato__in=plato_ids):
                pasos_por_plato[paso.id_plato].append(paso)

        context = self.get_serializer_context()
        context['pasos_por_plato'] = pasos_por_plato
        serializer = self.get_serializer(items, many=True, context=context)
        if page is not None:
            return self.get_paginated_response(serializer.data)
        return Response(serializer.data)

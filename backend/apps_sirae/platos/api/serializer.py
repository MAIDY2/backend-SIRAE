from rest_framework import serializers
from ..models import Plato
from apps_sirae.receta_componente.api.serializer import RecetaComponenteSerializer
from apps_sirae.pasospreparacion.models import pasospreparacion
from apps_sirae.pasospreparacion.serializers import PasosPreparacionSerializer


class PlatoSerializer(serializers.ModelSerializer):
    receta_componentes = RecetaComponenteSerializer(many=True, read_only=True)
    pasos_preparacion = serializers.SerializerMethodField()

    class Meta:
        model = Plato
        fields = [
            'id_plato',
            'id_seccion',
            'nombre_plato',
            'componente',
            'imagen_url',
            'receta_componentes',
            'pasos_preparacion',
        ]

    def get_pasos_preparacion(self, obj):
        try:
            pasos_map = self.context.get('pasos_por_plato')
            if pasos_map is not None:
                pasos = pasos_map.get(obj.id_plato, [])
            else:
                pasos = pasospreparacion.objects.filter(id_plato=obj.id_plato)
            return PasosPreparacionSerializer(pasos, many=True).data
        except Exception:
            return []
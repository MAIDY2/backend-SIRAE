
import logging
from decimal import Decimal
from django.db import transaction
from rest_framework import viewsets, status
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response

logger = logging.getLogger(__name__)

from apps_sirae.entregas.models import CalculoEntrega, Entrega
from apps_sirae.entregas.api.serializer import CalculoEntregaSerializer, EntregaSerializer
from apps_sirae.entregas.services import (
    _crear_snapshot_calculo,
    calcular_abastecimiento_sede,
    preparar_entrega_individual,
    validar_alcance_sedes,
    validar_y_registrar_despacho_lote,
)
from rest_framework.permissions import IsAuthenticated
from apps_sirae.usuarios.permissions import IsSupervisorOrAdminRole
from apps_sirae.sedes.models import Sede
from apps_sirae.ingredientes.models import Ingrediente
from apps_sirae.inventario.models import AsignacionInventario, Inventario
from apps_sirae.inventario.services import consumir_asignacion_institucion_fifo


class entregasApiViewset(viewsets.ModelViewSet):
    queryset = Entrega.objects.select_related(
        'id_institucion',
        'id_sede',
        'id_sede__id_institucion',
        'id_usuario_receptor',
        'id_contrato',
    ).order_by('-fecha_entrega', '-id_entrega')
    serializer_class = EntregaSerializer
    permission_classes = [IsSupervisorOrAdminRole]

    def get_permissions(self):
        """
        Permite a la Jefa de Manipuladoras y personal de sede listar entregas
        y confirmar la recepción física con firma y reporte de novedades.
        Crear o despachar requiere rol de Supervisor o Administrador.
        """
        if self.action in ['list', 'retrieve', 'confirmar_recepcion']:
            return [IsAuthenticated()]
        return [IsSupervisorOrAdminRole()]

    def get_queryset(self):
        qs = super().get_queryset()
        user = self.request.user

        # Filtro según rol autenticado
        if user and user.is_authenticated:
            if hasattr(user, 'es_administrador') and user.es_administrador():
                if not user.id_institucion_id:
                    return qs.none()

                from django.db.models import Q

                # Verificar si la institución del administrador maneja sedes activas
                tiene_sedes = Sede.objects.filter(
                    id_institucion_id=user.id_institucion_id,
                    estado='ACTIVO'
                ).exists()

                if tiene_sedes:
                    # Si maneja sedes: entregas directas a la institución o a sus sedes propias
                    qs = qs.filter(
                        Q(id_sede__isnull=True, id_institucion_id=user.id_institucion_id) |
                        Q(id_sede__id_institucion_id=user.id_institucion_id)
                    )
                else:
                    # Institución sin sedes: únicamente entregas dirigidas a la institución sin sede asociada
                    qs = qs.filter(
                        id_institucion_id=user.id_institucion_id,
                        id_sede__isnull=True
                    )

            elif hasattr(user, 'es_supervisor') and user.es_supervisor():
                from django.db.models import Q

                colegios_ids = list(
                    user.instituciones_asignadas.values_list(
                        'id_institucion_id',
                        flat=True
                    )
                )

                qs = qs.filter(
                    Q(id_usuario_supervisor=user.id_usuario) |
                    Q(id_institucion_id__in=colegios_ids, id_sede__isnull=True) |
                    Q(id_sede__id_institucion_id__in=colegios_ids)
                )

            elif (hasattr(user, 'es_jefa_manipuladoras') and user.es_jefa_manipuladoras()) or \
                 (hasattr(user, 'es_manipuladora') and user.es_manipuladora()):
                from django.db.models import Q
                if getattr(user, 'id_sede_id', None):
                    # Incluir entregas dirigidas específicamente a su sede,
                    # o despachos generales de la institución a la que pertenece
                    inst_user_id = getattr(user, 'id_institucion_id', None)
                    if not inst_user_id and getattr(user, 'id_sede', None):
                        inst_user_id = getattr(user.id_sede, 'id_institucion_id', None)

                    if inst_user_id:
                        qs = qs.filter(
                            Q(id_sede_id=user.id_sede_id) |
                            Q(id_sede__isnull=True, id_institucion_id=inst_user_id)
                        )
                    else:
                        qs = qs.filter(id_sede_id=user.id_sede_id)
                elif getattr(user, 'id_institucion_id', None):
                    qs = qs.filter(
                        Q(id_institucion_id=user.id_institucion_id) |
                        Q(id_sede__id_institucion_id=user.id_institucion_id)
                    )

        id_sede = self.request.query_params.get('id_sede')
        if id_sede:
            from django.db.models import Q
            sede_obj = Sede.objects.filter(pk=id_sede).first()
            if sede_obj and sede_obj.id_institucion_id:
                qs = qs.filter(
                    Q(id_sede_id=id_sede) |
                    Q(id_sede__isnull=True, id_institucion_id=sede_obj.id_institucion_id)
                )
            else:
                qs = qs.filter(id_sede_id=id_sede)

        id_institucion = self.request.query_params.get('id_institucion')
        if id_institucion:
            from django.db.models import Q

            qs = qs.filter(
                Q(id_institucion_id=id_institucion) |
                Q(id_sede__id_institucion_id=id_institucion)
            )

        estado = self.request.query_params.get('estado')
        if estado:
            qs = qs.filter(estado__iexact=estado.strip())

        fecha_inicio = self.request.query_params.get('fecha_inicio')
        if fecha_inicio:
            qs = qs.filter(fecha_entrega__gte=fecha_inicio)

        fecha_fin = self.request.query_params.get('fecha_fin')
        if fecha_fin:
            qs = qs.filter(fecha_entrega__lte=fecha_fin)

        return qs

    @staticmethod
    def _parse_int_positivo(valor):
        if valor in (None, ''):
            return None
        try:
            n = int(valor)
            return n if n > 0 else None
        except (TypeError, ValueError):
            return None

    def perform_create(self, serializer):
        user_id = getattr(self.request.user, 'id_usuario', None)
        prep = preparar_entrega_individual(self.request.user, serializer, self.request.data)

        with transaction.atomic():
            extra = dict(prep.get('extra_save_kwargs') or {})
            if 'eval_ctx' in prep:
                try:
                    calc_obj = _crear_snapshot_calculo(
                        prep['sede'],
                        self.request.user,
                        self.request.data,
                        prep['eval_ctx'],
                        prep['fallback_fecha'],
                    )
                    extra['id_calculo_entrega'] = calc_obj
                    extra['documento_entrega'] = calc_obj.codigo_documento
                except Exception as ex_calc:
                    logger.warning("No se pudo crear snapshot de cálculo de entrega: %s", ex_calc)

            entrega = serializer.save(
                id_usuario_supervisor=user_id or 1,
                id_institucion=prep['id_institucion'],
                estado='EN_TRANSITO',
                **extra,
            )
            inst_obj = prep.get('id_institucion')
            inst_id = inst_obj.pk if hasattr(inst_obj, 'pk') else (int(inst_obj) if inst_obj is not None else None)
            if inst_id:
                try:
                    validar_asig = str(self.request.data.get('validar_contra_asignacion', '')).lower() in (
                        '1', 'true', 'si'
                    ) or AsignacionInventario.objects.filter(
                        id_institucion_id=inst_id,
                        estado__in=['ACTIVA', 'COMPLETADA'],
                    ).exists()
                    consumir_asignacion_institucion_fifo(
                        inst_id,
                        entrega.id_ingrediente,
                        Decimal(str(entrega.cantidad or 0)),
                        entrega.unidad or '',
                        validar_saldo=validar_asig,
                    )
                except Exception as ex_asig:
                    logger.warning("No se pudo descontar asignación FIFO institucional: %s", ex_asig)

            # Notificar automáticamente a la sede receptora
            try:
                from apps_sirae.notificaciones.models import Notificacion
                from apps_sirae.usuarios.models import Usuario

                sede = prep.get('sede')
                remitente_id = user_id
                nom_sup = getattr(self.request.user, 'nombre_completo', None) or getattr(self.request.user, 'username', 'Supervisor PAE')
                doc = extra.get('documento_entrega') or f"#{entrega.id_entrega}"

                if sede:
                    manipuladoras_sede = Usuario.objects.filter(
                        id_sede=sede,
                        is_active=True,
                        rol__nombre__icontains='jefa',
                    )
                    if not manipuladoras_sede.exists() and sede.id_institucion:
                        manipuladoras_sede = Usuario.objects.filter(
                            id_institucion=sede.id_institucion,
                            id_sede__isnull=True,
                            is_active=True,
                            rol__nombre__icontains='jefa',
                        )
                    for m in manipuladoras_sede:
                        Notificacion.objects.create(
                            id_usuario=m.id_usuario,
                            id_remitente=remitente_id,
                            titulo=f"📦 Nueva entrega despachada: {doc}",
                            mensaje=f"El Supervisor {nom_sup} ha despachado la remisión {doc} para la sede {sede.nombre_sede}. Ingresa para verificar cantidades, reportar novedades y firmar el acta.",
                        )

                    # Notificar al Administrador de la institución
                    if sede.id_institucion:
                        from django.db.models import Q
                        admins_inst = Usuario.objects.filter(
                            id_institucion=sede.id_institucion,
                            is_active=True
                        ).filter(
                            Q(rol__nombre__icontains='admin') | Q(is_superuser=True)
                        ).exclude(id_usuario=remitente_id)
                        for a in admins_inst:
                            Notificacion.objects.create(
                                id_usuario=a.id_usuario,
                                id_remitente=remitente_id,
                                titulo=f"📦 Despacho en camino para {sede.nombre_sede}",
                                mensaje=f"Se ha despachado la remisión {doc} hacia la sede {sede.nombre_sede}. En tránsito para verificación en cocina.",
                            )
                elif inst_id:
                    # Despacho institucional general: notificar solo a jefas de manipuladoras de la institución
                    manipuladoras_inst = Usuario.objects.filter(
                        id_institucion_id=inst_id,
                        is_active=True,
                        rol__nombre__icontains='jefa',
                    )
                    inst_nom = getattr(entrega.id_institucion, 'nombre_institucion', None) or getattr(entrega.id_institucion, 'nombre', 'tu institución')
                    for m in manipuladoras_inst:
                        Notificacion.objects.create(
                            id_usuario=m.id_usuario,
                            id_remitente=remitente_id,
                            titulo=f"📦 Nueva entrega despachada: {doc}",
                            mensaje=f"El Supervisor {nom_sup} ha despachado la remisión {doc} para {inst_nom}. Ingresa para verificar cantidades, reportar novedades y firmar el acta.",
                        )
            except Exception as ex_notif:
                logger.warning("No se pudo generar notificación de entrega: %s", ex_notif)

    @action(detail=False, methods=['get'], url_path='calcular-mercado')
    def calcular_mercado(self, request):
        """
        Calcula automáticamente las cantidades requeridas y el detalle por grado
        para una sede o institución asignada, sin modificar el inventario central.
        """
        params = request.query_params
        id_sede = self._parse_int_positivo(params.get('id_sede'))
        id_institucion = self._parse_int_positivo(params.get('id_institucion'))
        id_jornada = self._parse_int_positivo(params.get('id_jornada'))
        id_contrato = self._parse_int_positivo(params.get('id_contrato'))
        id_grado_filtro = self._parse_int_positivo(params.get('id_grado'))
        id_grupo_filtro = self._parse_int_positivo(params.get('id_grupo_gramaje'))

        dias_override = self._parse_int_positivo(params.get('dias'))
        dias_per_override = self._parse_int_positivo(params.get('dias_perecederos'))
        dias_no_per_override = self._parse_int_positivo(params.get('dias_no_perecederos'))
        fecha_referencia = params.get('fecha')
        incluir_todos_gramajes = str(params.get('incluir_todos_gramajes', '')).lower() in ('1', 'true', 'si')

        if id_sede:
            sedes = Sede.objects.filter(pk=id_sede).select_related('id_institucion')
            if not sedes.exists():
                return Response(
                    {'error': f"La sede con id {id_sede} no fue encontrada."},
                    status=status.HTTP_404_NOT_FOUND
                )
        elif id_institucion:
            sedes = Sede.objects.filter(
                id_institucion_id=id_institucion,
                estado='ACTIVO'
            ).select_related('id_institucion').order_by('id_sede')
            if not sedes.exists():
                return Response(
                    {
                        'error': (
                            f"No se encontraron sedes activas para "
                            f"la institución {id_institucion}."
                        )
                    },
                    status=status.HTTP_404_NOT_FOUND
                )
        else:
            return Response(
                {
                    'error': (
                        "Debe especificar el parámetro "
                        "'id_sede' o 'id_institucion'."
                    )
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        sedes_autorizadas = validar_alcance_sedes(
            request.user,
            sedes,
            id_institucion=id_institucion,
        )

        resultados_por_sede = [
            calcular_abastecimiento_sede(
                sede,
                dias_override=dias_override,
                dias_perecederos_override=dias_per_override,
                dias_no_perecederos_override=dias_no_per_override,
                id_jornada=id_jornada,
                id_contrato=id_contrato,
                id_grado_filtro=id_grado_filtro,
                id_grupo_filtro=id_grupo_filtro,
                fecha_referencia=fecha_referencia,
                incluir_todos_gramajes=incluir_todos_gramajes,
            )
            for sede in sedes_autorizadas
        ]

        if id_sede:
            return Response(resultados_por_sede[0], status=status.HTTP_200_OK)

        return Response(resultados_por_sede, status=status.HTTP_200_OK)

    @action(detail=False, methods=['post'], url_path='despacho-lote')
    def despacho_lote(self, request):
        """
        Registra entregas de múltiples productos a una sede validando alcance,
        topes calculados vs exceso autorizado/justificado y guardando el soporte del cálculo.
        """
        try:
            resultado = validar_y_registrar_despacho_lote(request.user, request.data)
            sede = resultado['sede']
            calculo_obj = resultado['calculo_obj']
            entregas_creadas = resultado['entregas_creadas']

            serializer = EntregaSerializer(entregas_creadas, many=True)
            calculo_serializer = CalculoEntregaSerializer(calculo_obj)

            return Response(
                {
                    'mensaje': (
                        f"Se registraron exitosamente "
                        f"{len(entregas_creadas)} despachos "
                        f"para la sede {sede.nombre_sede}."
                    ),
                    'codigo_documento': calculo_obj.codigo_documento,
                    'id_calculo_entrega': calculo_obj.id_calculo,
                    'total_items': len(entregas_creadas),
                    'calculo_soporte': calculo_serializer.data,
                    'despachos': serializer.data,
                },
                status=status.HTTP_201_CREATED
            )
        except LookupError as exc:
            return Response({'error': str(exc)}, status=status.HTTP_404_NOT_FOUND)
        except (ValidationError, Exception) as exc:
            if isinstance(exc, ValidationError):
                detail = exc.detail if hasattr(exc, 'detail') else str(exc)
                if isinstance(detail, dict) and 'error' in detail:
                    msg = detail['error']
                elif isinstance(detail, dict):
                    msg = '; '.join(f"{k}: {v}" for k, v in detail.items())
                else:
                    msg = str(detail)
                return Response({'error': msg, 'detalle': detail}, status=status.HTTP_400_BAD_REQUEST)
            elif isinstance(exc, PermissionDenied):
                detail = exc.detail if hasattr(exc, 'detail') else str(exc)
                return Response({'error': str(detail)}, status=status.HTTP_403_FORBIDDEN)
            else:
                logger.exception("Error inesperado en despacho_lote: %s", exc)
                return Response({'error': f"Error al procesar el despacho: {str(exc)}"}, status=status.HTTP_400_BAD_REQUEST)

    @action(detail=False, methods=['get'], url_path='soportes-calculo')
    def soportes_calculo(self, request):
        """Lista los soportes auditables de cálculos vinculados a despachos confirmados."""
        qs = CalculoEntrega.objects.select_related(
            'id_institucion', 'id_sede', 'id_contrato', 'id_jornada'
        )
        user = request.user
        if user and getattr(user, 'is_authenticated', False) and hasattr(user, '_meta'):
            from apps_sirae.usuarios.alcance import obtener_sedes_autorizadas
            sedes_aut = obtener_sedes_autorizadas(user)
            qs = qs.filter(id_sede__in=sedes_aut)

        id_sede = self._parse_int_positivo(request.query_params.get('id_sede'))
        if id_sede:
            qs = qs.filter(id_sede_id=id_sede)
        id_inst = self._parse_int_positivo(request.query_params.get('id_institucion'))
        if id_inst:
            qs = qs.filter(id_institucion_id=id_inst)
        id_contrato = self._parse_int_positivo(request.query_params.get('id_contrato'))
        if id_contrato:
            qs = qs.filter(id_contrato_id=id_contrato)
        codigo = (request.query_params.get('codigo_documento') or '').strip()
        if codigo:
            qs = qs.filter(codigo_documento__icontains=codigo)

        serializer = CalculoEntregaSerializer(qs[:50], many=True)
        return Response(serializer.data, status=status.HTTP_200_OK)

    @action(detail=True, methods=['get'], url_path='soporte-calculo')
    def soporte_calculo(self, request, pk=None):
        """Obtiene el soporte de cálculo original vinculado a una entrega confirmada."""
        entrega = self.get_object()
        if not entrega.id_calculo_entrega:
            return Response(
                {'error': 'Esta entrega no tiene un cálculo de abastecimiento vinculado.'},
                status=status.HTTP_404_NOT_FOUND,
            )
        serializer = CalculoEntregaSerializer(entrega.id_calculo_entrega)
        return Response(serializer.data, status=status.HTTP_200_OK)

    @action(detail=True, methods=['post'], url_path='confirmar-recepcion')
    def confirmar_recepcion(self, request, pk=None):
        entrega = self.get_object()

        if entrega.estado in {
            'RECIBIDA',
            'CON_NOVEDAD',
            'RECHAZADA'
        }:
            return Response(
                {
                    'error': (
                        'Esta entrega ya fue procesada anteriormente '
                        f'con estado: {entrega.estado}.'
                    )
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        data = request.data

        try:
            cant_recibida = Decimal(
                str(data.get('cantidad_recibida', entrega.cantidad))
            )
        except Exception:
            return Response(
                {
                    'error': (
                        'cantidad_recibida debe ser un número válido.'
                    )
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        try:
            cant_rechazada = Decimal(
                str(data.get('cantidad_rechazada', '0.00'))
            )
        except Exception:
            cant_rechazada = Decimal('0.00')

        motivo_rechazo = str(
            data.get('motivo_rechazo', '')
        ).strip()

        if cant_recibida < 0 or cant_rechazada < 0:
            return Response(
                {
                    'error': 'Las cantidades no pueden ser negativas.'
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        if cant_recibida == 0 and cant_rechazada > 0:
            nuevo_estado = 'RECHAZADA'
        elif cant_rechazada > 0:
            nuevo_estado = 'CON_NOVEDAD'
        else:
            nuevo_estado = 'RECIBIDA'

        from django.utils import timezone

        with transaction.atomic():
            entrega = Entrega.objects.select_for_update(of=('self',)).get(pk=entrega.pk)
            if entrega.estado in {
                'RECIBIDA',
                'CON_NOVEDAD',
                'RECHAZADA'
            }:
                return Response(
                    {
                        'error': (
                            'Esta entrega ya fue procesada anteriormente '
                            f'con estado: {entrega.estado}.'
                        )
                    },
                    status=status.HTTP_400_BAD_REQUEST
                )

            if cant_recibida + cant_rechazada > Decimal(str(entrega.cantidad)):
                return Response(
                    {
                        'error': (
                            'La cantidad recibida y rechazada no puede '
                            'superar la cantidad despachada.'
                        )
                    },
                    status=status.HTTP_400_BAD_REQUEST
                )

            entrega.estado = nuevo_estado
            entrega.cantidad_recibida = cant_recibida
            entrega.cantidad_rechazada = cant_rechazada
            entrega.motivo_rechazo = motivo_rechazo
            entrega.id_usuario_receptor = (
                request.user if request.user.is_authenticated else None
            )
            entrega.fecha_recepcion = timezone.now()
            sede_id = entrega.id_sede_id
            institucion_id = entrega.id_institucion_id
            if institucion_id is None and sede_id is not None:
                institucion_id = Sede.objects.filter(pk=sede_id).values_list(
                    'id_institucion_id', flat=True
                ).first()

            filtro_inv = {'id_ingrediente': entrega.id_ingrediente}
            if sede_id is not None:
                filtro_inv['id_sede_id'] = sede_id
            else:
                filtro_inv['id_sede__isnull'] = True

            if not entrega.inventario_preacreditado:
                if institucion_id is not None:
                    filtro_inv['id_institucion_id'] = institucion_id
                else:
                    filtro_inv['id_institucion__isnull'] = True

            registros = list(
                Inventario.objects.select_for_update(of=('self',))
                .filter(**filtro_inv)
                .order_by('id_inventario')
            )
            if registros:
                inv = registros[0]
                if len(registros) > 1:
                    for dup in registros[1:]:
                        inv.cantidad_actual = (inv.cantidad_actual or Decimal('0.00')) + (dup.cantidad_actual or Decimal('0.00'))
                        dup.delete()
                    inv.save()

                if entrega.inventario_preacreditado:
                    diferencia_rechazada = Decimal(str(entrega.cantidad or 0)) - cant_recibida
                    if diferencia_rechazada > 0:
                        inv.cantidad_actual = max(
                            Decimal('0.00'),
                            (inv.cantidad_actual or Decimal('0.00')) - diferencia_rechazada
                        )
                else:
                    inv.cantidad_actual = (
                        Decimal(str(inv.cantidad_actual or 0)) + cant_recibida
                    )
                if cant_recibida > 0 or entrega.inventario_preacreditado:
                    inv.save()
            else:
                if cant_recibida > 0:
                    unidad_id = Ingrediente.objects.filter(
                        pk=entrega.id_ingrediente
                    ).values_list('id_unidad_medida_id', flat=True).first() or 1
                    Inventario.objects.create(
                        id_ingrediente=entrega.id_ingrediente,
                        id_institucion_id=institucion_id,
                        id_sede_id=sede_id,
                        cantidad_actual=cant_recibida,
                        stock_minimo=Decimal('0.00'),
                        id_unidad_medida=unidad_id
                    )

            entrega.inventario_preacreditado = False
            entrega.save()

        # Notificar automáticamente al supervisor y coordinadores sobre la recepción
        try:
            from apps_sirae.notificaciones.models import Notificacion
            from apps_sirae.usuarios.models import Usuario

            from django.db.models import Q
            supervisor_id = getattr(entrega, 'id_usuario_supervisor_id', None)
            destinatarios = set()
            if supervisor_id:
                destinatarios.add(supervisor_id)
            elif entrega.id_sede and entrega.id_sede.id_institucion:
                # Notificar únicamente al supervisor que tiene asignada esta institución
                from apps_sirae.usuarios.alcance import obtener_ids_instituciones_supervisor
                inst_id = entrega.id_sede.id_institucion_id
                sups_candidatos = Usuario.objects.filter(
                    rol__nombre__icontains='supervisor',
                    is_active=True
                )
                for sup in sups_candidatos:
                    if inst_id in obtener_ids_instituciones_supervisor(sup):
                        destinatarios.add(sup.id_usuario)

            # Notificar también al Administrador de la institución
            if entrega.id_sede and entrega.id_sede.id_institucion:
                admins_inst = Usuario.objects.filter(
                    id_institucion=entrega.id_sede.id_institucion,
                    is_active=True
                ).filter(
                    Q(rol__nombre__icontains='admin') | Q(is_superuser=True)
                ).values_list('id_usuario', flat=True)
                destinatarios.update(admins_inst)

            nombre_sede = entrega.id_sede.nombre_sede if entrega.id_sede else "Sede Escolar"
            doc = entrega.documento_entrega or f"#{entrega.id_entrega}"
            usuario_nombre = request.user.nombre_completo if (request.user.is_authenticated and hasattr(request.user, 'nombre_completo')) else "Manipuladora Jefe"
            ingrediente_nombre = entrega.id_ingrediente.nombre if hasattr(entrega.id_ingrediente, 'nombre') else f"Alimento #{entrega.id_ingrediente_id}"

            if nuevo_estado == 'CON_NOVEDAD':
                tit_notif = f"⚠️ Entrega con novedad en {nombre_sede}"
                msg_notif = f"{usuario_nombre} recibió con novedad la remisión {doc}. {ingrediente_nombre}: Recibido {cant_recibida}, Faltante/Rechazado {cant_rechazada}. Motivo: {motivo_rechazo or 'Sin motivo especificado'}."
            elif nuevo_estado == 'RECHAZADA':
                tit_notif = f"❌ Entrega rechazada en {nombre_sede}"
                msg_notif = f"{usuario_nombre} rechazó la remisión {doc} ({ingrediente_nombre}). Motivo: {motivo_rechazo or 'Sin motivo especificado'}."
            else:
                tit_notif = f"✅ Entrega aceptada en {nombre_sede}"
                msg_notif = f"{usuario_nombre} firmó y aceptó conforme la remisión {doc}. Se ingresaron {cant_recibida} de {ingrediente_nombre} al inventario de la sede."

            remitente_id = request.user.id_usuario if (request.user.is_authenticated and hasattr(request.user, 'id_usuario')) else None

            for dest_id in destinatarios:
                Notificacion.objects.create(
                    id_usuario=dest_id,
                    id_remitente=remitente_id,
                    titulo=tit_notif,
                    mensaje=msg_notif
                )
        except Exception:
            pass

        serializer = self.get_serializer(entrega)

        return Response(
            {
                'mensaje': 'Recepción confirmada exitosamente.',
                'estado': nuevo_estado,
                'cantidad_recibida': str(cant_recibida),
                'cantidad_rechazada': str(cant_rechazada),
                'motivo_rechazo': motivo_rechazo,
                'entrega': serializer.data,
            },
            status=status.HTTP_200_OK
        )

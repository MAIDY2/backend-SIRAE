from django.db import transaction
from django.shortcuts import get_object_or_404

from rest_framework import status
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.viewsets import ModelViewSet

from ..models import Contrato, DistribucionSede, DistribucionGrado
from .serializer import ContratoSerializer
from apps_sirae.grados.models import Grados
from apps_sirae.jornadas.models import Jornada
from apps_sirae.sede_jornada.models import SedeJornada, SedeJornadaGrado
from apps_sirae.sedes.models import Sede
from apps_sirae.usuarios.permissions import IsSuperAdminOrReadOnly


class ContratoViewSet(ModelViewSet):
    serializer_class = ContratoSerializer
    queryset = (
        Contrato.objects
        .select_related('id_institucion', 'id_sede', 'id_jornada', 'id_usuario_supervisor')
        .order_by('-id_contrato')
    )
    permission_classes = [IsSuperAdminOrReadOnly]
    pagination_class = None

    def perform_create(self, serializer):
        contrato = serializer.save()
        try:
            from django.db.models import Q
            from apps_sirae.notificaciones.models import Notificacion
            from apps_sirae.usuarios.models import Usuario

            remitente_id = self.request.user.id_usuario if (self.request.user and self.request.user.is_authenticated) else None
            num_contrato = contrato.numero_cor or f"CTO-{contrato.id_contrato}"
            nombre_inst = contrato.institucion or (contrato.id_institucion.nombre_institucion if contrato.id_institucion else 'la institución')

            destinatarios = Usuario.objects.filter(
                is_active=True
            ).filter(
                Q(rol__nombre__icontains='admin') | Q(is_superuser=True)
            )

            for u in destinatarios:
                Notificacion.objects.create(
                    id_usuario=u.id_usuario,
                    id_remitente=remitente_id,
                    titulo=f"📋 Contrato PAE registrado: {num_contrato}",
                    mensaje=f"Se ha registrado el contrato PAE '{num_contrato}' para {nombre_inst}. Vigencia hasta {contrato.fecha_fin}.",
                )
        except Exception:
            pass

    # ──────────────────────────────────────────
    # GET  /api/contratos/{id}/distribucion/
    # PUT  /api/contratos/{id}/distribucion/
    # ──────────────────────────────────────────
    @action(
        detail=True,
        methods=['get', 'put'],
        url_path='distribucion',
        permission_classes=[IsSuperAdminOrReadOnly],
    )
    def distribucion(self, request, pk=None):
        contrato = get_object_or_404(Contrato, pk=pk)

        if request.method == 'GET':
            return self._get_distribucion(contrato)
        return self._put_distribucion(request, contrato)

    # ── Lectura ───────────────────────────────
    def _get_distribucion(self, contrato):
        """Devuelve la distribución de cupos actual del contrato."""
        sedes_data = []

        for dist_sede in (
            DistribucionSede.objects
            .filter(id_contrato=contrato)
            .select_related('id_sede')
            .prefetch_related('grados__id_grado')
        ):
            grados_data = [
                {
                    'id_grado': dg.id_grado.id_grado,
                    'nombre': dg.id_grado.nombre_grado,
                    'nombre_grado': dg.id_grado.nombre_grado,
                    'cupos': dg.cupos_asignados,
                    'cuposAsignados': dg.cupos_asignados,
                    'cupos_asignados': dg.cupos_asignados,
                    'cupos_manana': dg.cupos_manana,
                    'cupos_tarde': dg.cupos_tarde,
                }
                for dg in dist_sede.grados.all()
            ]
            # Buscar jornadas vinculadas a esta sede
            sj_list = SedeJornada.objects.filter(id_sede=dist_sede.id_sede).select_related('id_jornada')
            jornadas_nombres = [sj.id_jornada.nombre_jornada for sj in sj_list if sj.id_jornada]
            tiene_manana = any('mañan' in j.lower() for j in jornadas_nombres)
            tiene_tarde = any('tard' in j.lower() for j in jornadas_nombres)

            secciones_ids_sede = []
            for sec_id in (dist_sede.secciones_ids or []):
                try:
                    secciones_ids_sede.append(int(sec_id))
                except (TypeError, ValueError):
                    pass

            sedes_data.append({
                'id_sede': dist_sede.id_sede.id_sede,
                'nombre_sede': dist_sede.id_sede.nombre_sede,
                'cupos': dist_sede.cupos_asignados,
                'cupos_asignados': dist_sede.cupos_asignados,
                'cuposAsignados': dist_sede.cupos_asignados,
                'jornada_manana': tiene_manana,
                'jornada_tarde': tiene_tarde,
                'jornadas': jornadas_nombres,
                'secciones_ids': secciones_ids_sede,
                'grados': grados_data,
            })

        # Si existen sedes vinculadas a la institución del contrato que aún no están en DistribucionSede, incluirlas
        ids_incluidas = {s['id_sede'] for s in sedes_data}
        inst_id = contrato.id_institucion_id
        if not inst_id and contrato.institucion:
            from apps_sirae.instituciones.models import Institucion
            inst_obj = Institucion.objects.filter(
                nombre_institucion__iexact=contrato.institucion.strip()
            ).first()
            if inst_obj:
                inst_id = inst_obj.id_institucion
        if inst_id:
            for sede_extra in Sede.objects.filter(id_institucion_id=inst_id).order_by('id_sede'):
                if sede_extra.id_sede not in ids_incluidas:
                    sj_list = SedeJornada.objects.filter(id_sede=sede_extra).select_related('id_jornada')
                    jornadas_nombres = [sj.id_jornada.nombre_jornada for sj in sj_list if sj.id_jornada]
                    sedes_data.append({
                        'id_sede': sede_extra.id_sede,
                        'nombre_sede': sede_extra.nombre_sede,
                        'cupos': 0,
                        'cupos_asignados': 0,
                        'cuposAsignados': 0,
                        'jornada_manana': any('mañan' in j.lower() for j in jornadas_nombres),
                        'jornada_tarde': any('tard' in j.lower() for j in jornadas_nombres),
                        'jornadas': jornadas_nombres,
                        'secciones_ids': [],
                        'grados': [],
                    })

        return Response({
            'contratoId': contrato.id_contrato,
            'cuposAutorizados': contrato.cupos,
            'total_distribuido': sum(s['cuposAsignados'] for s in sedes_data),
            'sedes': sedes_data,
        })

    # ── Escritura ─────────────────────────────
    def _put_distribucion(self, request, contrato):
        """Valida y persiste la nueva distribución de cupos."""
        data = request.data

        # 1. Estructura mínima
        sedes = data.get('sedes')
        if not isinstance(sedes, list):
            return Response(
                {'error': 'El campo "sedes" es obligatorio y debe ser una lista.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # 2. Validar negativos y calcular total (soporta camelCase y snake_case)
        total_cupos = 0
        for sede in sedes:
            cupos_raw = sede.get('cuposAsignados') if 'cuposAsignados' in sede else sede.get('cupos_asignados', sede.get('cupos', 0))

            if not isinstance(cupos_raw, (int, float)) or cupos_raw < 0:
                return Response(
                    {'error': f'Cupos de sede {sede.get("id_sede")} no válidos. Deben ser enteros ≥ 0.'},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            cupos_sede = int(cupos_raw)

            grados = sede.get('grados', [])
            if not isinstance(grados, list):
                return Response(
                    {'error': f'La sede {sede.get("id_sede")} debe incluir una lista "grados".'},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            total_grados = 0
            for grado in grados:
                has_mt = 'cupos_manana' in grado or 'cupos_tarde' in grado
                c_m_raw = grado.get('cupos_manana', 0) if has_mt else 0
                c_t_raw = grado.get('cupos_tarde', 0) if has_mt else 0
                if has_mt and (
                    not isinstance(c_m_raw, (int, float)) or c_m_raw < 0
                    or not isinstance(c_t_raw, (int, float)) or c_t_raw < 0
                ):
                    return Response(
                        {'error': f'Cupos Mañana/Tarde del grado {grado.get("id_grado")} en sede {sede.get("id_sede")} no válidos.'},
                        status=status.HTTP_400_BAD_REQUEST,
                    )
                grado_raw = grado.get('cuposAsignados') if 'cuposAsignados' in grado else grado.get('cupos_asignados', grado.get('cupos', 0))
                if has_mt and (int(c_m_raw or 0) + int(c_t_raw or 0)) > 0:
                    grado_raw = int(c_m_raw or 0) + int(c_t_raw or 0)
                if not isinstance(grado_raw, (int, float)) or grado_raw < 0:
                    return Response(
                        {
                            'error': (
                                f'Cupos del grado {grado.get("id_grado")} '
                                f'en sede {sede.get("id_sede")} no válidos.'
                            )
                        },
                        status=status.HTTP_400_BAD_REQUEST,
                    )
                total_grados += int(grado_raw)

            if total_grados > cupos_sede:
                return Response(
                    {
                        'error': (
                            f'La suma de cupos por grado ({total_grados}) '
                            f'supera los cupos de la sede {sede.get("id_sede")} ({cupos_sede}).'
                        )
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )

            total_cupos += cupos_sede

        # 3. Validar contra el tope del contrato
        if total_cupos > contrato.cupos:
            return Response(
                {
                    'error': (
                        f'La distribución total ({total_cupos} cupos) '
                        f'supera los cupos autorizados del contrato ({contrato.cupos}).'
                    )
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        # 4. Persistir (reemplazar distribución completa)
        with transaction.atomic():
            DistribucionSede.objects.filter(id_contrato=contrato).delete()

            jornada_manana_obj = Jornada.objects.filter(nombre_jornada__icontains='mañan').first()
            jornada_tarde_obj = Jornada.objects.filter(nombre_jornada__icontains='tard').first()
            jornada_default = contrato.id_jornada or jornada_manana_obj or Jornada.objects.first()

            for sede in sedes:
                sede_obj = get_object_or_404(Sede, pk=sede['id_sede'])
                c_sede = sede.get('cuposAsignados') if 'cuposAsignados' in sede else sede.get('cupos_asignados', sede.get('cupos', 0))
                cupos_sede_int = int(c_sede or 0)

                raw_secciones = sede.get('secciones_ids') or []
                secciones_ids_clean = []
                if isinstance(raw_secciones, list):
                    vistos_sec = set()
                    for sec_id in raw_secciones:
                        try:
                            sec_int = int(sec_id)
                            if sec_int > 0 and sec_int not in vistos_sec:
                                vistos_sec.add(sec_int)
                                secciones_ids_clean.append(sec_int)
                        except (TypeError, ValueError):
                            pass

                dist_sede = DistribucionSede.objects.create(
                    id_contrato=contrato,
                    id_sede=sede_obj,
                    cupos_asignados=cupos_sede_int,
                    secciones_ids=secciones_ids_clean,
                )

                if hasattr(sede_obj, 'cupos') and getattr(sede_obj, 'cupos', None) != cupos_sede_int:
                    sede_obj.cupos = cupos_sede_int
                    sede_obj.save(update_fields=['cupos'])

                # Sincronizar SedeJornada con las jornadas reales seleccionadas para la sede
                es_manana = bool(sede.get('jornada_manana'))
                es_tarde = bool(sede.get('jornada_tarde'))
                jornadas_list = sede.get('jornadas') or []
                if isinstance(jornadas_list, list):
                    if any('mañan' in str(j).lower() for j in jornadas_list):
                        es_manana = True
                    if any('tard' in str(j).lower() for j in jornadas_list):
                        es_tarde = True

                for grado in sede.get('grados', []):
                    grado_obj = get_object_or_404(Grados, pk=grado['id_grado'])
                    has_mt = 'cupos_manana' in grado or 'cupos_tarde' in grado
                    c_grado = grado.get('cuposAsignados') if 'cuposAsignados' in grado else grado.get('cupos_asignados', grado.get('cupos', 0))
                    c_grado_int = int(c_grado or 0)
                    if has_mt:
                        c_manana_int = int(grado.get('cupos_manana') or 0)
                        c_tarde_int = int(grado.get('cupos_tarde') or 0)
                    elif es_tarde and not es_manana:
                        c_manana_int = 0
                        c_tarde_int = c_grado_int
                    else:
                        c_manana_int = c_grado_int
                        c_tarde_int = 0
                    cupos_grado_int = (c_manana_int + c_tarde_int) if (has_mt and (c_manana_int + c_tarde_int) > 0) else c_grado_int
                    DistribucionGrado.objects.update_or_create(
                        id_distribucion_sede=dist_sede,
                        id_grado=grado_obj,
                        defaults={
                            'cupos_asignados': cupos_grado_int,
                            'cupos_manana': c_manana_int,
                            'cupos_tarde': c_tarde_int,
                        },
                    )

                jornadas_a_sincronizar = []
                if es_manana and jornada_manana_obj:
                    jornadas_a_sincronizar.append(jornada_manana_obj)
                if es_tarde and jornada_tarde_obj:
                    jornadas_a_sincronizar.append(jornada_tarde_obj)
                if not jornadas_a_sincronizar and jornada_default:
                    jornadas_a_sincronizar.append(jornada_default)

                jornadas_ids_activas = [j.id_jornada for j in jornadas_a_sincronizar]
                SedeJornada.objects.filter(id_sede=sede_obj).exclude(id_jornada_id__in=jornadas_ids_activas).delete()

                grados_sede_raw = sede.get('grados', [])
                suma_manana_grados = sum(int(g.get('cupos_manana') or 0) for g in grados_sede_raw)
                suma_tarde_grados = sum(int(g.get('cupos_tarde') or 0) for g in grados_sede_raw)

                for j_obj in jornadas_a_sincronizar:
                    j_nom_low = (j_obj.nombre_jornada or '').lower()
                    es_j_tarde = 'tard' in j_nom_low
                    if es_j_tarde:
                        cupos_jornada_total = suma_tarde_grados if (suma_manana_grados + suma_tarde_grados) > 0 else (0 if es_manana else cupos_sede_int)
                    else:
                        cupos_jornada_total = suma_manana_grados if (suma_manana_grados + suma_tarde_grados) > 0 else cupos_sede_int

                    sj, _ = SedeJornada.objects.update_or_create(
                        id_sede=sede_obj,
                        id_jornada=j_obj,
                        defaults={'cupos': cupos_jornada_total},
                    )

                    for grado in grados_sede_raw:
                        grado_obj = get_object_or_404(Grados, pk=grado['id_grado'])
                        has_mt = 'cupos_manana' in grado or 'cupos_tarde' in grado
                        c_m_i = int(grado.get('cupos_manana') or 0) if has_mt else 0
                        c_t_i = int(grado.get('cupos_tarde') or 0) if has_mt else 0
                        c_grado = grado.get('cuposAsignados') if 'cuposAsignados' in grado else grado.get('cupos_asignados', grado.get('cupos', 0))
                        c_total_i = (c_m_i + c_t_i) if (has_mt and (c_m_i + c_t_i) > 0) else int(c_grado or 0)
                        cupos_jornada_grado = (c_t_i if es_j_tarde else c_m_i) if (c_m_i + c_t_i) > 0 else c_total_i
                        SedeJornadaGrado.objects.update_or_create(
                            id_sede_jornada=sj,
                            id_grado=grado_obj,
                            defaults={'cupos': cupos_jornada_grado, 'estado': 'ACTIVO'},
                        )

        # 5. Devolver la distribución actualizada
        return self._get_distribucion(contrato)

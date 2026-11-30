from collections import defaultdict
from datetime import date as date_type
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Optional, cast
from django.db import transaction
from django.utils import timezone

from apps_sirae.asistencia_diaria.models import AsistenciaDiaria
from apps_sirae.gramage.models import Gramage
from apps_sirae.inventario.models import Inventario
from apps_sirae.platos.models import Plato
from apps_sirae.preparacion_asignada.models import PreparacionAsignada
from apps_sirae.receta_componente.models import RecetaComponente
from apps_sirae.salidas_inventario.models import SalidaInventario
from apps_sirae.unidades_medida.models import UnidadMedida
from apps_sirae.usuarios.models import Usuario


ESTADOS_FINALIZADOS = {'finalizada', 'finalizado', 'completada', 'completado', 'listo', 'lista'}


def _es_estado_finalizado(estado: Optional[str]) -> bool:
    if not estado:
        return False
    norm = estado.strip().lower()
    return any(tok in norm for tok in ESTADOS_FINALIZADOS)


def _resolver_asistencia_por_grado(id_sede: Optional[int], fecha: date_type) -> dict[int, int]:
    qs: Any = cast(Any, AsistenciaDiaria).objects.filter(fecha=fecha)
    if id_sede:
        usuarios_sede = list(
            cast(Any, Usuario).objects.filter(id_sede_id=id_sede).values_list('id_usuario', flat=True)
        )
        if usuarios_sede:
            qs_sede = qs.filter(id_usuario_manipuladora__in=usuarios_sede)
            if qs_sede.exists():
                qs = qs_sede

    ninos_por_grado: dict[int, int] = {}
    ultimo_id_por_grado: dict[int, int] = {}
    for row in qs:
        r: Any = row
        gid = r.id_grado_id
        if not gid or r.ninos_presentes <= 0:
            continue
        prev_id = ultimo_id_por_grado.get(gid, -1)
        if r.id_asistencia >= prev_id:
            ultimo_id_por_grado[gid] = r.id_asistencia
            ninos_por_grado[gid] = r.ninos_presentes
    return ninos_por_grado


def _filtrar_receta_por_componente_y_sustituciones(
    recetas: list[Any],
    componente: Optional[str] = None,
    sustituciones: Optional[dict[str, int]] = None,
    ingredientes_usados: Optional[list[int]] = None,
) -> list[Any]:
    filtradas: list[Any] = recetas
    if componente:
        comp_norm = componente.strip().lower()
        con_comp = [
            rc for rc in filtradas
            if rc.componente and str(rc.componente).strip().lower() == comp_norm
        ]
        if con_comp:
            filtradas = con_comp

    if sustituciones:
        resultado: list[Any] = []
        for rc in filtradas:
            if rc.grupo_sustitucion and rc.grupo_sustitucion in sustituciones:
                elegido = int(sustituciones[rc.grupo_sustitucion])
                if rc.id_ingrediente_id != elegido:
                    continue
            resultado.append(rc)
        filtradas = resultado

    if ingredientes_usados is not None:
        permitidos = {int(x) for x in ingredientes_usados}
        filtradas = [rc for rc in filtradas if rc.id_ingrediente_id in permitidos]

    return filtradas


def _convertir_cantidad(
    cantidad_bruta: Decimal,
    unidad_origen: Any,
    unidad_destino: Any,
) -> Decimal:
    if cantidad_bruta <= 0:
        return Decimal('0.00')
    if (
        unidad_origen is not None
        and unidad_destino is not None
        and unidad_origen.tipo_magnitud == unidad_destino.tipo_magnitud
        and Decimal(str(unidad_origen.factor_conversion_base)) > 0
        and Decimal(str(unidad_destino.factor_conversion_base)) > 0
    ):
        factor_orig = Decimal(str(unidad_origen.factor_conversion_base))
        factor_dest = Decimal(str(unidad_destino.factor_conversion_base))
        return (cantidad_bruta * factor_orig) / factor_dest
    return cantidad_bruta


def calcular_consumo_plato(
    id_plato: int,
    id_sede: Optional[int],
    fecha: date_type,
    componente: Optional[str] = None,
    sustituciones: Optional[dict[str, int]] = None,
    ingredientes_usados: Optional[list[int]] = None,
) -> dict[str, Any]:
    plato: Any = cast(Any, Plato).objects.filter(id_plato=id_plato).first()
    if not plato:
        raise ValueError(f'No existe el plato con id {id_plato}.')

    ninos_por_grado = _resolver_asistencia_por_grado(id_sede, fecha)
    total_ninos = sum(ninos_por_grado.values())

    recetas_raw: list[Any] = list(
        cast(Any, RecetaComponente).objects.filter(id_plato_id=id_plato)
        .select_related('id_ingrediente', 'id_ingrediente__id_unidad_medida')
    )
    recetas = _filtrar_receta_por_componente_y_sustituciones(
        recetas_raw,
        componente=componente,
        sustituciones=sustituciones,
        ingredientes_usados=ingredientes_usados,
    )

    gramajes_activos: list[Any] = list(
        cast(Any, Gramage).objects.filter(estado='ACTIVO', cantidad_gramaje__gt=0)
        .select_related('id_unidad_medida')
    )
    gramaje_por_ing_grado: dict[tuple[int, int], Any] = {}
    gramaje_fallback: dict[int, Any] = {}
    for g in gramajes_activos:
        if not g.id_ingrediente_id:
            continue
        if g.id_grado_id:
            gramaje_por_ing_grado[(g.id_ingrediente_id, g.id_grado_id)] = g
        gramaje_fallback.setdefault(g.id_ingrediente_id, g)

    unidades_map: dict[int, Any] = {
        u.id_unidad_medida: u
        for u in cast(Any, UnidadMedida).objects.all()
    }

    inventarios_por_ing: dict[int, Any] = {}
    if id_sede:
        for inv in cast(Any, Inventario).objects.filter(id_sede_id=id_sede):
            inventarios_por_ing[inv.id_ingrediente] = inv

    acumulado: dict[int, dict[str, Any]] = defaultdict(lambda: {
        'cantidad_inventario': Decimal('0.000'),
        'cantidad_base': Decimal('0.000'),
    })

    for rc in recetas:
        id_ing: int = int(rc.id_ingrediente_id)
        ing: Any = rc.id_ingrediente
        inv: Any = inventarios_por_ing.get(id_ing)
        unidad_inv: Any = unidades_map.get(inv.id_unidad_medida) if inv else ing.id_unidad_medida

        total_inv = Decimal('0.000')
        total_base = Decimal('0.000')
        uso_gramaje = False

        if total_ninos > 0:
            for id_grado, cant_ninos in ninos_por_grado.items():
                g_obj: Any = gramaje_por_ing_grado.get((id_ing, id_grado)) or gramaje_fallback.get(id_ing)
                if g_obj and g_obj.cantidad_gramaje and Decimal(str(g_obj.cantidad_gramaje)) > 0:
                    uso_gramaje = True
                    bruta = Decimal(str(g_obj.cantidad_gramaje)) * Decimal(cant_ninos)
                    unidad_g: Any = g_obj.id_unidad_medida
                    factor_g = Decimal(str(unidad_g.factor_conversion_base)) if unidad_g else Decimal('1')
                    total_base += bruta * factor_g
                    total_inv += _convertir_cantidad(bruta, unidad_g, unidad_inv)

        if not uso_gramaje and rc.cantidad:
            cant_receta = Decimal(str(rc.cantidad))
            if rc.base_cantidad == 'TOTAL_PREPARACION':
                total_inv += cant_receta
                total_base += cant_receta
            elif total_ninos > 0:
                bruta = cant_receta * Decimal(total_ninos)
                total_inv += bruta
                total_base += bruta

        entry = acumulado[id_ing]
        entry['id_ingrediente'] = id_ing
        entry['nombre_ingrediente'] = ing.nombre_ingrediente
        entry['imagen_ingrediente'] = getattr(ing, 'imagen_ingrediente', None)
        entry['componente'] = rc.componente
        entry['grupo_sustitucion'] = rc.grupo_sustitucion
        entry['id_inventario'] = inv.id_inventario if inv else None
        entry['id_unidad_inventario'] = unidad_inv.id_unidad_medida if unidad_inv else None
        entry['unidad_inventario'] = unidad_inv.abreviatura if unidad_inv else ''
        entry['cantidad_inventario'] = Decimal(entry['cantidad_inventario']) + total_inv
        entry['cantidad_base'] = Decimal(entry['cantidad_base']) + total_base

    items = []
    for data in acumulado.values():
        cant_inv = Decimal(data['cantidad_inventario']).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
        cant_base = Decimal(data['cantidad_base']).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
        items.append({
            'id_ingrediente': data['id_ingrediente'],
            'nombre_ingrediente': data['nombre_ingrediente'],
            'imagen_ingrediente': data.get('imagen_ingrediente'),
            'componente': data['componente'],
            'grupo_sustitucion': data['grupo_sustitucion'],
            'id_inventario': data['id_inventario'],
            'id_unidad_inventario': data['id_unidad_inventario'],
            'unidad_inventario': data['unidad_inventario'],
            'cantidad_descontar': str(cant_inv),
            'cantidad_base': str(cant_base),
        })

    return {
        'id_plato': id_plato,
        'nombre_plato': plato.nombre_plato,
        'id_sede': id_sede,
        'fecha': fecha.isoformat(),
        'total_ninos': total_ninos,
        'ninos_por_grado': ninos_por_grado,
        'ingredientes': items,
    }


def finalizar_plato_y_descontar(
    id_plato: int,
    id_sede: int,
    fecha: date_type,
    usuario: Any = None,
    sustituciones: Optional[dict[str, int]] = None,
    ingredientes_usados: Optional[list[int]] = None,
    forzar: bool = False,
) -> dict[str, Any]:
    marker = f'[CIERRE_PLATO id_plato={id_plato} id_sede={id_sede} fecha={fecha.isoformat()}]'

    with transaction.atomic():
        if cast(Any, SalidaInventario).objects.filter(observaciones__contains=marker).exists():
            return {
                'ok': True,
                'ya_descontado': True,
                'mensaje': 'El inventario de este plato ya fue descontado para esta sede y fecha.',
                'descontados': [],
            }

        asignaciones: Any = cast(Any, PreparacionAsignada).objects.filter(id_plato_id=id_plato, fecha=fecha)
        if id_sede:
            usuarios_sede = list(
                cast(Any, Usuario).objects.filter(id_sede_id=id_sede).values_list('id_usuario', flat=True)
            )
            if usuarios_sede:
                asig_sede = asignaciones.filter(id_usuario_manipuladora_id__in=usuarios_sede)
                if asig_sede.exists():
                    asignaciones = asig_sede

        if not forzar and asignaciones.exists():
            pendientes = [
                {
                    'id_preparacion_asignada': a.id_preparacion_asignada,
                    'estado_preparacion': a.estado_preparacion or 'Pendiente',
                }
                for a in asignaciones
                if not _es_estado_finalizado(a.estado_preparacion)
            ]
            if pendientes:
                return {
                    'ok': False,
                    'error': 'Aún hay componentes pendientes por finalizar para este plato.',
                    'pendientes': pendientes,
                }

        calculo = calcular_consumo_plato(
            id_plato=id_plato,
            id_sede=id_sede,
            fecha=fecha,
            sustituciones=sustituciones,
            ingredientes_usados=ingredientes_usados,
        )
        if calculo['total_ninos'] <= 0:
            return {
                'ok': False,
                'error': 'No hay asistencia registrada para esta sede y fecha; no se realizó descuento.',
                'pendientes': [],
            }

        descontados = []
        ahora = timezone.now()
        for item in calculo['ingredientes']:
            cant_desc = Decimal(item['cantidad_descontar'])
            if cant_desc <= 0:
                continue

            inv: Any = cast(Any, Inventario).objects.select_for_update().filter(
                id_sede_id=id_sede,
                id_ingrediente=item['id_ingrediente'],
            ).first()
            if not inv:
                continue

            nueva_cant = max(Decimal('0.00'), Decimal(str(inv.cantidad_actual)) - cant_desc)
            inv.cantidad_actual = nueva_cant
            inv.save(update_fields=['cantidad_actual'])

            unidad_id = item['id_unidad_inventario'] or inv.id_unidad_medida
            cast(Any, SalidaInventario).objects.create(
                id_ingrediente_id=item['id_ingrediente'],
                id_usuario=usuario if getattr(usuario, 'is_authenticated', False) else None,
                fecha=ahora,
                cantidad=cant_desc,
                id_unidad_medida_id=unidad_id,
                observaciones=f"{marker} Plato: {calculo['nombre_plato']} ({calculo['total_ninos']} estudiantes)",
            )
            descontados.append({
                'id_ingrediente': item['id_ingrediente'],
                'nombre_ingrediente': item['nombre_ingrediente'],
                'cantidad_descontada': str(cant_desc),
                'unidad': item['unidad_inventario'],
                'stock_restante': str(nueva_cant),
            })

        return {
            'ok': True,
            'ya_descontado': False,
            'id_plato': id_plato,
            'nombre_plato': calculo['nombre_plato'],
            'id_sede': id_sede,
            'fecha': fecha.isoformat(),
            'total_ninos': calculo['total_ninos'],
            'descontados': descontados,
        }

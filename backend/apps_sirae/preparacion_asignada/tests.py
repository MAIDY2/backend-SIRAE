from datetime import date
from decimal import Decimal
from unittest.mock import patch

from django.test import TestCase
from rest_framework.test import APIClient

from apps_sirae.asistencia_diaria.models import AsistenciaDiaria
from apps_sirae.grados.models import Grados
from apps_sirae.gramage.models import Gramage
from apps_sirae.ingredientes.models import Ingrediente
from apps_sirae.instituciones.models import Institucion
from apps_sirae.inventario.models import Inventario
from apps_sirae.platos.models import Plato
from apps_sirae.preparacion_asignada.models import PreparacionAsignada
from apps_sirae.preparacion_asignada.services import (
    calcular_consumo_plato,
    finalizar_plato_y_descontar,
)
from apps_sirae.receta_componente.models import RecetaComponente
from apps_sirae.secciones_menu.models import SeccionMenu
from apps_sirae.sedes.models import Sede
from apps_sirae.unidades_medida.models import UnidadMedida


class DescuentoInventarioPlatoTests(TestCase):
    def setUp(self):
        self.unidad_gr = UnidadMedida.objects.create(
            nombre='Gramo',
            abreviatura='g',
            tipo_magnitud='MASA',
            factor_conversion_base=Decimal('1.000000'),
        )
        self.unidad_kg = UnidadMedida.objects.create(
            nombre='Kilogramo',
            abreviatura='kg',
            tipo_magnitud='MASA',
            factor_conversion_base=Decimal('1000.000000'),
        )
        self.inst = Institucion.objects.create(
            nombre_institucion='IE Prueba',
            nit='900123456',
        )
        self.sede = Sede.objects.create(
            nombre_sede='Sede Prueba',
            id_institucion=self.inst,
        )
        self.seccion = SeccionMenu.objects.create(nombre_seccion='Almuerzo')
        self.plato = Plato.objects.create(
            id_seccion=self.seccion,
            nombre_plato='Arroz con papaya',
        )

        self.grado_decimo = Grados.objects.create(nombre_grado='Decimo')
        self.grado_once = Grados.objects.create(nombre_grado='Once')
        self.grado_primero = Grados.objects.create(nombre_grado='Primero')

        self.ing_papaya = Ingrediente.objects.create(
            nombre_ingrediente='Papaya',
            id_unidad_medida=self.unidad_kg,
        )
        self.ing_ajo = Ingrediente.objects.create(
            nombre_ingrediente='Ajo',
            id_unidad_medida=self.unidad_kg,
        )
        self.ing_cebolla = Ingrediente.objects.create(
            nombre_ingrediente='Cebolla',
            id_unidad_medida=self.unidad_kg,
        )

        # Receta: Papaya en componente "Papaya picada"; Ajo o Cebolla en "Arroz"
        RecetaComponente.objects.create(
            id_plato=self.plato,
            id_ingrediente=self.ing_papaya,
            cantidad=Decimal('1.00'),
            base_cantidad='POR_NINO',
            componente='Papaya picada',
        )
        RecetaComponente.objects.create(
            id_plato=self.plato,
            id_ingrediente=self.ing_ajo,
            cantidad=Decimal('1.00'),
            base_cantidad='POR_NINO',
            componente='Arroz',
            grupo_sustitucion='sazon_arroz',
        )
        RecetaComponente.objects.create(
            id_plato=self.plato,
            id_ingrediente=self.ing_cebolla,
            cantidad=Decimal('1.00'),
            base_cantidad='POR_NINO',
            componente='Arroz',
            grupo_sustitucion='sazon_arroz',
        )

        # Gramajes de papaya: Decimo 500g, Once 100g, Primero 200g
        Gramage.objects.create(
            id_ingrediente=self.ing_papaya,
            id_grado=self.grado_decimo,
            id_unidad_medida=self.unidad_gr,
            cantidad_gramaje=Decimal('500.000'),
            estado='ACTIVO',
        )
        Gramage.objects.create(
            id_ingrediente=self.ing_papaya,
            id_grado=self.grado_once,
            id_unidad_medida=self.unidad_gr,
            cantidad_gramaje=Decimal('100.000'),
            estado='ACTIVO',
        )
        Gramage.objects.create(
            id_ingrediente=self.ing_papaya,
            id_grado=self.grado_primero,
            id_unidad_medida=self.unidad_gr,
            cantidad_gramaje=Decimal('200.000'),
            estado='ACTIVO',
        )
        # Gramaje de Ajo y Cebolla: 10g por estudiante
        Gramage.objects.create(
            id_ingrediente=self.ing_ajo,
            id_grado=None,
            id_unidad_medida=self.unidad_gr,
            cantidad_gramaje=Decimal('10.000'),
            estado='ACTIVO',
        )
        Gramage.objects.create(
            id_ingrediente=self.ing_cebolla,
            id_grado=None,
            id_unidad_medida=self.unidad_gr,
            cantidad_gramaje=Decimal('10.000'),
            estado='ACTIVO',
        )

        self.hoy = date(2026, 11, 29)
        AsistenciaDiaria.objects.create(id_grado=self.grado_decimo, fecha=self.hoy, ninos_presentes=2)
        AsistenciaDiaria.objects.create(id_grado=self.grado_once, fecha=self.hoy, ninos_presentes=2)
        AsistenciaDiaria.objects.create(id_grado=self.grado_primero, fecha=self.hoy, ninos_presentes=1)

        self.inv_papaya = Inventario.objects.create(
            id_ingrediente=self.ing_papaya.id_ingrediente,
            cantidad_actual=Decimal('10.00'),
            stock_minimo=Decimal('1.00'),
            id_unidad_medida=self.unidad_kg.id_unidad_medida,
            id_sede=self.sede,
        )
        self.inv_ajo = Inventario.objects.create(
            id_ingrediente=self.ing_ajo.id_ingrediente,
            cantidad_actual=Decimal('5.00'),
            stock_minimo=Decimal('0.50'),
            id_unidad_medida=self.unidad_kg.id_unidad_medida,
            id_sede=self.sede,
        )
        self.inv_cebolla = Inventario.objects.create(
            id_ingrediente=self.ing_cebolla.id_ingrediente,
            cantidad_actual=Decimal('5.00'),
            stock_minimo=Decimal('0.50'),
            id_unidad_medida=self.unidad_kg.id_unidad_medida,
            id_sede=self.sede,
        )

    def test_calculo_por_componente_y_sustitucion(self):
        # 2*500g + 2*100g + 1*200g = 1400g = 1.40 kg
        res_papaya = calcular_consumo_plato(
            id_plato=self.plato.id_plato,
            id_sede=self.sede.id_sede,
            fecha=self.hoy,
            componente='Papaya picada',
        )
        self.assertEqual(res_papaya['total_ninos'], 5)
        self.assertEqual(len(res_papaya['ingredientes']), 1)
        self.assertEqual(res_papaya['ingredientes'][0]['cantidad_base'], '1400.00')
        self.assertEqual(res_papaya['ingredientes'][0]['cantidad_descontar'], '1.40')

        # Con sustitucion en Arroz: elegir Ajo y excluir Cebolla
        res_arroz = calcular_consumo_plato(
            id_plato=self.plato.id_plato,
            id_sede=self.sede.id_sede,
            fecha=self.hoy,
            componente='Arroz',
            sustituciones={'sazon_arroz': self.ing_ajo.id_ingrediente},
        )
        nombres = [i['nombre_ingrediente'] for i in res_arroz['ingredientes']]
        self.assertEqual(nombres, ['Ajo'])
        self.assertEqual(res_arroz['ingredientes'][0]['cantidad_descontar'], '0.05')

    @patch('apps_sirae.preparacion_asignada.services.SalidaInventario.objects')
    def test_finalizar_plato_solo_descuenta_cuando_todos_finalizan_y_sin_duplicar(self, mock_salida_mgr):
        asig1 = PreparacionAsignada.objects.create(
            id_plato=self.plato,
            fecha=self.hoy,
            estado_preparacion='Finalizada',
        )
        asig2 = PreparacionAsignada.objects.create(
            id_plato=self.plato,
            fecha=self.hoy,
            estado_preparacion='Pendiente',
        )

        mock_salida_mgr.filter.return_value.exists.return_value = False

        # 1) Con componente pendiente, NO debe descontar
        res_bloqueado = finalizar_plato_y_descontar(
            id_plato=self.plato.id_plato,
            id_sede=self.sede.id_sede,
            fecha=self.hoy,
        )
        self.assertFalse(res_bloqueado['ok'])
        self.assertEqual(len(res_bloqueado['pendientes']), 1)
        self.inv_papaya.refresh_from_db()
        self.assertEqual(self.inv_papaya.cantidad_actual, Decimal('10.00'))

        # 2) Finalizar segundo componente -> ahora sí descuenta plato completo con sustitucion Ajo
        asig2.estado_preparacion = 'Finalizada'
        asig2.save()

        res_ok = finalizar_plato_y_descontar(
            id_plato=self.plato.id_plato,
            id_sede=self.sede.id_sede,
            fecha=self.hoy,
            sustituciones={'sazon_arroz': self.ing_ajo.id_ingrediente},
        )
        self.assertTrue(res_ok['ok'])
        self.assertFalse(res_ok['ya_descontado'])

        self.inv_papaya.refresh_from_db()
        self.inv_ajo.refresh_from_db()
        self.inv_cebolla.refresh_from_db()
        self.assertEqual(self.inv_papaya.cantidad_actual, Decimal('8.60'))
        self.assertEqual(self.inv_ajo.cantidad_actual, Decimal('4.95'))
        self.assertEqual(self.inv_cebolla.cantidad_actual, Decimal('5.00'))
        self.assertEqual(mock_salida_mgr.create.call_count, 2)

        # 3) Repetir llamada -> idempotente, no vuelve a descontar
        mock_salida_mgr.filter.return_value.exists.return_value = True
        res_dup = finalizar_plato_y_descontar(
            id_plato=self.plato.id_plato,
            id_sede=self.sede.id_sede,
            fecha=self.hoy,
        )
        self.assertTrue(res_dup['ok'])
        self.assertTrue(res_dup['ya_descontado'])
        self.inv_papaya.refresh_from_db()
        self.assertEqual(self.inv_papaya.cantidad_actual, Decimal('8.60'))

    def test_endpoint_calcular_ingredientes(self):
        client = APIClient()
        resp = client.get(
            '/api/preparacion-asignada/calcular-ingredientes/',
            {
                'id_plato': self.plato.id_plato,
                'id_sede': self.sede.id_sede,
                'fecha': self.hoy.isoformat(),
                'componente': 'Papaya picada',
            },
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.data['total_ninos'], 5)
        self.assertEqual(resp.data['ingredientes'][0]['cantidad_descontar'], '1.40')

    def test_endpoint_calcular_ingredientes_resuelve_sede_desde_jwt(self):
        from apps_sirae.roles.models import Rol
        from apps_sirae.usuarios.models import Usuario
        from rest_framework_simplejwt.tokens import RefreshToken

        rol_m, _ = Rol.objects.get_or_create(nombre='Manipuladora')
        user = Usuario.objects.create_user(
            correo='manip_jwt@test.com',
            nombre='Manip',
            apellido='JWT',
            password='Password123!',
            tipo_documento='CC',
            numero_documento='99887766',
            rol=rol_m,
            id_sede=self.sede,
            id_institucion=self.inst,
        )
        token = str(RefreshToken.for_user(user).access_token)
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f'Bearer {token}')
        resp = client.get(
            '/api/preparacion-asignada/calcular-ingredientes/',
            {
                'id_plato': self.plato.id_plato,
                'fecha': self.hoy.isoformat(),
                'componente': 'Papaya picada',
            },
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.data['id_sede'], self.sede.id_sede)
        self.assertEqual(resp.data['total_ninos'], 5)

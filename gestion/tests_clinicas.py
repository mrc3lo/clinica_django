"""
Pruebas de las ediciones anuales de la Clínica del PC: datos separados por año, cierre y reapertura,
checklists por edición, encuesta por cliente y por año, y exportación a Excel.
"""

import json
import re
from io import BytesIO

from django.core import mail
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, Client, override_settings
from openpyxl import load_workbook

from autenticacion.models import Perfil
from gestion.models import Clinica, Dispositivo, EncuestaCliente, OrdenServicio, PlantillaChecklist, Propietario
from gestion.tests_flujo_tecnico import BaseFlujo, post
from gestion.utiles_tests import cliente_con_sesion


def preinscribir(rut='11.111.111-1', nombre='Cliente Uno', email='cliente@correo.cl', **extra):
    datos = {'consentimiento': True, 'rut': rut, 'nombre': nombre, 'email': email, 'telefono': '+56 9 1111 2222',
             'fallaReportada': 'No enciende', 'servicios': ['Mantención Física']}
    datos.update(extra)
    return post(Client(), '/api/ordenes/', datos)


def crear_orden_en(clinica, etiqueta, rut='33.333.333-3', nombre='Cliente Antiguo', estado='Entregado Conforme'):
    """Crea un equipo directamente en una edición (para armar el historial de años anteriores)."""
    prop, _ = Propietario.objects.get_or_create(rut=rut, defaults={'nombre_completo': nombre, 'telefono': '+56 9 0000 0000', 'correo': 'viejo@correo.cl'})
    disp = Dispositivo.objects.create(propietario=prop, marca='HP', modelo='X', etiqueta_taller=etiqueta)
    return OrdenServicio.objects.create(clinica=clinica, dispositivo=disp, etiqueta_taller=etiqueta, estado=estado,
                                        falla_reportada='Falla antigua', tecnico_asignado='Ana Técnica')


class PruebasEdicionesAnuales(TestCase):
    def setUp(self):
        self.admin = cliente_con_sesion('admin', 'adm', 'Admin Uno')
        self.docente = cliente_con_sesion('docente', 'doc', 'Docente Uno')
        self.recepcion = cliente_con_sesion('recepcion', 'rec', 'Recepción Uno')
        self.actual = Clinica.activa()
        self.previa = Clinica.objects.create(anio=self.actual.anio - 1, nombre=f'Clínica del PC {self.actual.anio - 1}', estado='Cerrada')

    def ids(self, cliente):
        return {o['etiquetaTaller'] for o in cliente.get('/api/ordenes/').json()['ordenes']}

    def test_01_el_sistema_parte_con_una_edicion_activa(self):
        self.assertIsNotNone(self.actual)
        self.assertEqual(Clinica.objects.filter(estado='Activa').count(), 1)

    def test_02_los_equipos_nuevos_van_a_la_edicion_activa_con_el_ano_en_la_etiqueta(self):
        r = preinscribir()
        self.assertEqual(r.status_code, 201, r.content)
        orden = r.json()['orden']
        self.assertEqual(orden['etiquetaTaller'], f'CLI-PC-{self.actual.anio}-0001')
        self.assertEqual(orden['anio'], self.actual.anio)
        self.assertEqual(preinscribir('22.222.222-2', 'Cliente Dos').json()['orden']['etiquetaTaller'], f'CLI-PC-{self.actual.anio}-0002')

    def test_03_sin_edicion_abierta_no_se_puede_pre_inscribir(self):
        self.actual.estado = 'Cerrada'
        self.actual.save()
        r = preinscribir()
        self.assertEqual(r.status_code, 409)
        self.assertIn('no hay una Clínica del PC abierta', r.json()['error'])

    def test_04_cada_usuario_ve_solo_el_ano_que_eligio(self):
        crear_orden_en(self.previa, f'CLI-PC-{self.previa.anio}-0001')
        preinscribir()
        self.assertEqual(self.ids(self.admin), {f'CLI-PC-{self.actual.anio}-0001'})
        r = post(self.admin, '/api/clinicas/seleccionar/', {'id': self.previa.id})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.ids(self.admin), {f'CLI-PC-{self.previa.anio}-0001'})
        # La elección es por usuario: recepción sigue viendo el año activo
        self.assertEqual(self.ids(self.recepcion), {f'CLI-PC-{self.actual.anio}-0001'})

    def test_05_las_metricas_son_del_ano_elegido(self):
        crear_orden_en(self.previa, f'CLI-PC-{self.previa.anio}-0001')
        crear_orden_en(self.previa, f'CLI-PC-{self.previa.anio}-0002', rut='44.444.444-4', nombre='Otro')
        preinscribir()
        self.assertEqual(self.admin.get('/api/metricas/').json()['total'], 1)
        post(self.admin, '/api/clinicas/seleccionar/', {'id': self.previa.id})
        metricas = self.admin.get('/api/metricas/').json()
        self.assertEqual((metricas['total'], metricas['entregado'], metricas['clinica']['anio']), (2, 2, self.previa.anio))

    def test_06_listado_de_ediciones_y_seleccion_invalida(self):
        r = self.admin.get('/api/clinicas/').json()['clinicas']
        self.assertEqual({c['anio'] for c in r}, {self.actual.anio, self.previa.anio})
        self.assertEqual(sum(c['seleccionada'] for c in r), 1)
        self.assertEqual(post(self.admin, '/api/clinicas/seleccionar/', {'id': 99999}).status_code, 404)
        self.assertEqual(Client().get('/api/clinicas/').status_code, 401)

    def test_06b_sin_permiso_solo_se_ve_la_edicion_vigente(self):
        """Docente, recepción y técnico no ven ediciones anteriores: ni en el listado, ni al elegirlas, ni por ID."""
        orden_vieja = crear_orden_en(self.previa, f'CLI-PC-{self.previa.anio}-0001')
        preinscribir()
        tecnico = cliente_con_sesion('tecnico', 'tec', 'Técnico Uno')
        for cliente in (self.docente, self.recepcion, tecnico):
            listado = cliente.get('/api/clinicas/').json()['clinicas']
            self.assertEqual([c['anio'] for c in listado], [self.actual.anio])
            self.assertEqual(post(cliente, '/api/clinicas/seleccionar/', {'id': self.previa.id}).status_code, 403)
            self.assertEqual(cliente.get(f'/api/ordenes/{orden_vieja.id}/').status_code, 403)
        # Aunque la sesión venga con un año anterior (elegido cuando tenía permiso), ven la edición vigente
        sesion = self.docente.session
        sesion['clinica_id'] = self.previa.id
        sesion.save()
        self.assertEqual(self.ids(self.docente), {f'CLI-PC-{self.actual.anio}-0001'})
        self.assertEqual(self.docente.get('/api/metricas/').json()['clinica']['anio'], self.actual.anio)

    def test_06c_el_permiso_de_clinicas_por_ano_habilita_otro_perfil(self):
        """Quien reciba «Clínicas por año: Consultar» en su perfil puede ver años anteriores."""
        crear_orden_en(self.previa, f'CLI-PC-{self.previa.anio}-0001')
        perfil = Perfil.objects.get(codigo='docente')
        perfil.permisos = {**perfil.permisos, 'clinicas': ['C']}
        perfil.save()
        self.assertEqual(post(self.docente, '/api/clinicas/seleccionar/', {'id': self.previa.id}).status_code, 200)
        self.assertEqual(self.ids(self.docente), {f'CLI-PC-{self.previa.anio}-0001'})

    def test_07_una_edicion_cerrada_es_solo_lectura(self):
        orden = crear_orden_en(self.previa, f'CLI-PC-{self.previa.anio}-0001')
        self.assertEqual(self.admin.get(f'/api/ordenes/{orden.id}/').status_code, 200)
        r = post(self.admin, f'/api/ordenes/{orden.id}/', {'numeroSerie': 'X'})
        self.assertEqual(r.status_code, 409)
        self.assertIn('está cerrada', r.json()['error'])
        for ruta, datos in [(f'/api/ordenes/{orden.id}/estado/', {'estado': 'En Custodia'}),
                            (f'/api/ordenes/{orden.id}/checklists/', {'codigo': 'F-01', 'resultado': 'OK'}),
                            (f'/api/ordenes/{orden.id}/observaciones/', {'texto': 'nota'}),
                            (f'/api/ordenes/{orden.id}/listo/', {}),
                            (f'/api/ordenes/{orden.id}/entrega/', {'pruebaOk': True})]:
            self.assertEqual(post(self.admin, ruta, datos).status_code, 409, ruta)
        self.assertEqual(OrdenServicio.objects.get(id=orden.id).estado, 'Entregado Conforme')

    def test_08_cerrar_con_equipos_en_proceso_exige_decidir(self):
        preinscribir()
        orden = OrdenServicio.objects.get()
        orden.estado = 'En Taller'
        orden.save()
        r = post(self.admin, f'/api/admin/clinicas/{self.actual.id}/cerrar/', {})
        self.assertEqual(r.status_code, 409)
        self.assertEqual(r.json()['pendientes'], 1)
        self.assertTrue(Clinica.objects.get(id=self.actual.id).abierta)
        r = post(self.admin, f'/api/admin/clinicas/{self.actual.id}/cerrar/', {'pasarACustodia': True})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(OrdenServicio.objects.get(id=orden.id).estado, 'En Custodia')
        self.assertFalse(Clinica.objects.get(id=self.actual.id).abierta)

    def test_09_solo_puede_haber_una_edicion_abierta(self):
        r = post(self.admin, f'/api/admin/clinicas/{self.previa.id}/reabrir/', {})
        self.assertEqual(r.status_code, 409)               # la actual sigue abierta
        r = post(self.admin, '/api/admin/clinicas/', {'anio': self.actual.anio + 1})
        self.assertEqual(r.status_code, 409)               # hay que cerrar la actual antes
        post(self.admin, f'/api/admin/clinicas/{self.actual.id}/cerrar/', {})
        self.assertEqual(post(self.admin, f'/api/admin/clinicas/{self.previa.id}/reabrir/', {}).status_code, 200)
        self.assertEqual(Clinica.activa().id, self.previa.id)

    def test_10_crear_la_edicion_del_nuevo_ano(self):
        post(self.admin, f'/api/admin/clinicas/{self.actual.id}/cerrar/', {})
        self.assertEqual(post(self.admin, '/api/admin/clinicas/', {'anio': 'abc'}).status_code, 400)
        self.assertEqual(post(self.admin, '/api/admin/clinicas/', {'anio': 1850}).status_code, 400)
        self.assertEqual(post(self.admin, '/api/admin/clinicas/', {'anio': self.previa.anio}).status_code, 409)   # ya existe
        r = post(self.admin, '/api/admin/clinicas/', {'anio': self.actual.anio + 1})
        self.assertEqual(r.status_code, 201)
        self.assertEqual(Clinica.activa().anio, self.actual.anio + 1)
        # Los equipos nuevos van a la edición nueva, con su propia numeración
        self.assertEqual(preinscribir().json()['orden']['etiquetaTaller'], f'CLI-PC-{self.actual.anio + 1}-0001')

    def test_11_solo_el_admin_gestiona_las_ediciones(self):
        for cliente in (self.docente, self.recepcion):
            self.assertEqual(cliente.get('/api/admin/clinicas/').status_code, 403)
            self.assertEqual(post(cliente, f'/api/admin/clinicas/{self.actual.id}/cerrar/', {}).status_code, 403)
            self.assertEqual(cliente.get(f'/api/admin/clinicas/{self.actual.id}/exportar/').status_code, 403)
        self.assertEqual(Client().get('/api/admin/clinicas/').status_code, 401)
        self.assertEqual(len(self.admin.get('/api/admin/clinicas/').json()['clinicas']), 2)


class PruebasChecklistsPorEdicion(TestCase):
    def setUp(self):
        self.admin = cliente_con_sesion('admin', 'adm', 'Admin Uno')
        self.actual = Clinica.activa()

    def cargar(self, texto):
        archivo = SimpleUploadedFile('c.csv', texto.encode('utf-8-sig'), content_type='text/csv')
        return self.admin.post('/api/admin/checklists/importar/', {'archivo': archivo, 'confirmar': '1'})

    def test_01_el_csv_se_carga_solo_en_la_edicion_activa(self):
        previa = Clinica.objects.create(anio=self.actual.anio - 1, nombre='Previa', estado='Cerrada')
        self.assertEqual(self.cargar('tipo_servicio;codigo;descripcion\nFormateo;Z-01;Paso nuevo\n').status_code, 200)
        self.assertEqual(PlantillaChecklist.objects.filter(clinica=self.actual).count(), 1)
        self.assertEqual(PlantillaChecklist.objects.filter(clinica=previa).count(), 0)

    def test_02_cada_ano_arma_sus_equipos_con_su_propia_plantilla(self):
        self.cargar('tipo_servicio;codigo;descripcion\nFormateo;Z-01;Paso de este año\n')
        orden = preinscribir(servicios=['Formateo']).json()['orden']
        self.assertEqual(list(orden['checklists']), ['Z-01'])
        # Una edición sin plantilla propia usa el catálogo por defecto
        post(self.admin, f'/api/admin/clinicas/{self.actual.id}/cerrar/', {'pasarACustodia': True})
        post(self.admin, '/api/admin/clinicas/', {'anio': self.actual.anio + 1})
        orden = preinscribir('22.222.222-2', 'Otro', servicios=['Formateo']).json()['orden']
        self.assertEqual(list(orden['checklists']), ['R-01', 'R-02', 'R-03', 'R-04', 'R-05'])

    def test_03_al_crear_un_ano_se_pueden_copiar_los_checklists_del_anterior(self):
        self.cargar('tipo_servicio;codigo;descripcion\nFormateo;Z-01;Paso uno\nFormateo;Z-02;Paso dos\n')
        post(self.admin, f'/api/admin/clinicas/{self.actual.id}/cerrar/', {'pasarACustodia': True})
        r = post(self.admin, '/api/admin/clinicas/', {'anio': self.actual.anio + 1, 'copiarChecklistsDe': self.actual.id})
        self.assertEqual(r.status_code, 201)
        orden = preinscribir(servicios=['Formateo']).json()['orden']
        self.assertEqual(list(orden['checklists']), ['Z-01', 'Z-02'])

    def test_04_sin_edicion_abierta_no_se_cargan_checklists(self):
        self.actual.estado = 'Cerrada'
        self.actual.save()
        self.assertEqual(self.cargar('tipo_servicio;codigo;descripcion\nFormateo;Z-01;Paso\n').status_code, 409)

    def test_05_la_pantalla_de_plantillas_muestra_la_edicion(self):
        datos = self.admin.get('/api/admin/checklists/').json()
        self.assertEqual(datos['clinica']['anio'], self.actual.anio)


@override_settings(EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend', DEBUG=False)
class PruebasEncuestaPorAnio(BaseFlujo):
    def test_01_el_mismo_cliente_recibe_una_encuesta_por_cada_edicion(self):
        admin = cliente_con_sesion('admin', 'adm', 'Admin Uno')
        actual = Clinica.activa()
        primero = self.preinscribir()
        self.dejar_listo_para_entrega(primero)
        self.assertEqual(self.entregar(primero).json()['encuesta']['estado'], 'Enviada')

        # Pasa el año: se cierra la edición y se abre la siguiente
        self.assertEqual(post(admin, f'/api/admin/clinicas/{actual.id}/cerrar/', {}).status_code, 200)
        post(admin, '/api/admin/clinicas/', {'anio': actual.anio + 1})

        # El mismo cliente vuelve al año siguiente: es una encuesta nueva (no "Ya enviada")
        segundo = self.preinscribir()
        self.dejar_listo_para_entrega(segundo)
        self.assertEqual(self.entregar(segundo).json()['encuesta']['estado'], 'Enviada')
        self.assertEqual(EncuestaCliente.objects.count(), 2)
        self.assertEqual(len(mail.outbox), 2)

    def test_02_las_metricas_de_satisfaccion_son_por_ano(self):
        admin = cliente_con_sesion('admin', 'adm', 'Admin Uno')
        actual = Clinica.activa()
        id_orden = self.preinscribir()
        self.dejar_listo_para_entrega(id_orden)
        self.entregar(id_orden)
        token = re.search(r'/encuesta/([\w-]+)/', mail.outbox[0].body).group(1)
        post(Client(), f'/api/encuesta/{token}/', {'nota': 2})
        post(admin, f'/api/admin/clinicas/{actual.id}/cerrar/', {})
        post(admin, '/api/admin/clinicas/', {'anio': actual.anio + 1})
        self.assertEqual(admin.get('/api/metricas/').json()['promedioSatisfaccion'], 5.0)   # año nuevo, sin encuestas
        post(admin, '/api/clinicas/seleccionar/', {'id': actual.id})
        self.assertEqual(admin.get('/api/metricas/').json()['promedioSatisfaccion'], 2.0)


class PruebasExportacionExcel(TestCase):
    def setUp(self):
        self.admin = cliente_con_sesion('admin', 'adm', 'Admin Uno')
        self.actual = Clinica.activa()
        orden = preinscribir('11.111.111-1', 'Pedro Pérez Soto', 'pedro.perez@correo.cl', fallaReportada='=HYPERLINK("http://x.cl","clic")').json()['orden']
        OrdenServicio.objects.filter(id=orden['idOrden']).update(retirado_por_tercero=True, nombre_tercero='Tercero Secreto', rut_tercero='5.555.555-5')

    def descargar(self, personales):
        r = self.admin.get(f'/api/admin/clinicas/{self.actual.id}/exportar/', {'datosPersonales': '1' if personales else '0'})
        self.assertEqual(r.status_code, 200)
        self.assertIn('spreadsheetml', r['Content-Type'])
        return r, load_workbook(BytesIO(r.content))

    def celdas(self, libro):
        return [str(c.value) for hoja in libro for fila in hoja.iter_rows() for c in fila if c.value is not None]

    def test_01_el_libro_trae_las_hojas_esperadas(self):
        r, libro = self.descargar(False)
        self.assertEqual(libro.sheetnames, ['Resumen', 'Equipos', 'Checklists', 'Bitácora', 'Encuestas'])
        self.assertIn(f'clinica_del_pc_{self.actual.anio}_anonimizado.xlsx', r['Content-Disposition'])
        equipos = libro['Equipos']
        self.assertEqual(equipos.max_row, 2)       # encabezado + 1 equipo
        self.assertEqual(equipos['A2'].value, f'CLI-PC-{self.actual.anio}-0001')

    def test_02_por_defecto_sale_anonimizado(self):
        _, libro = self.descargar(False)
        todo = ' | '.join(self.celdas(libro))
        for dato in ['11.111.111-1', 'Pedro Pérez', 'pedro.perez@correo.cl', '+56 9 1111 2222', 'Tercero Secreto', '5.555.555-5']:
            self.assertNotIn(dato, todo, dato)
        self.assertIn('Cliente 001', todo)
        self.assertIn('Incluye datos personales', todo)

    def test_03_con_datos_personales_incluye_los_datos_del_cliente(self):
        r, libro = self.descargar(True)
        todo = ' | '.join(self.celdas(libro))
        for dato in ['11.111.111-1', 'Pedro Pérez Soto', 'pedro.perez@correo.cl', 'Tercero Secreto']:
            self.assertIn(dato, todo, dato)
        self.assertNotIn('_anonimizado', r['Content-Disposition'])

    def test_04_los_textos_no_se_ejecutan_como_formulas_en_excel(self):
        _, libro = self.descargar(False)
        falla = next(c for c in self.celdas(libro) if 'HYPERLINK' in c)
        self.assertTrue(falla.startswith("'="), falla)

    def test_05_resumen_con_los_totales_del_ano(self):
        _, libro = self.descargar(False)
        resumen = {fila[0].value: fila[1].value for fila in libro['Resumen'].iter_rows(min_row=2)}
        self.assertEqual(resumen['Año'], self.actual.anio)
        self.assertEqual(resumen['Equipos atendidos (total)'], 1)

    def test_06_edicion_inexistente(self):
        self.assertEqual(self.admin.get('/api/admin/clinicas/99999/exportar/').status_code, 404)


class PruebasDatosDemostracion(TestCase):
    def test_01_la_demostracion_trae_el_ano_actual_abierto_y_el_anterior_cerrado_con_fechas_de_su_ano(self):
        from django.utils import timezone
        from api.views import sembrar_datos_demo
        ok, mensaje = sembrar_datos_demo()
        self.assertTrue(ok, mensaje)
        anio = timezone.localtime().year
        actual, previa = Clinica.objects.get(anio=anio), Clinica.objects.get(anio=anio - 1)
        self.assertEqual((actual.estado, previa.estado), ('Activa', 'Cerrada'))
        self.assertEqual(previa.ordenes.count(), 2)
        for orden in previa.ordenes.all():
            self.assertEqual(timezone.localtime(orden.fecha_ingreso).year, anio - 1)
            self.assertEqual(timezone.localtime(orden.fecha_cierre).year, anio - 1)
        for encuesta in previa.encuestas.all():
            self.assertEqual(timezone.localtime(encuesta.respondida_en).year, anio - 1)
        self.assertEqual(timezone.localtime(previa.cerrada_en).year, anio - 1)

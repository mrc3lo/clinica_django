"""
Pruebas del flujo actualizado: Recepción asigna al técnico, el técnico confirma los servicios, toma los síntomas,
deja sugerencias y cierra la ficha; la encuesta se envía al correo del cliente (una sola por cliente).
"""

import json
import re
from django.core import mail
from django.test import TestCase, Client, override_settings

from gestion.models import OrdenServicio, EncuestaCliente
from gestion.utiles_tests import cliente_con_sesion

JSON = 'application/json'


def post(cliente, url, datos):
    return cliente.post(url, json.dumps(datos), content_type=JSON)


class BaseFlujo(TestCase):
    def setUp(self):
        self.recepcion = cliente_con_sesion('recepcion', 'rec', 'Recepción Uno')
        self.docente = cliente_con_sesion('docente', 'doc', 'Docente Uno')
        self.tecnico = cliente_con_sesion('tecnico', 'tec_a', 'Ana Técnica')
        self.otro_tecnico = cliente_con_sesion('tecnico', 'tec_b', 'Beto Técnico')

    def preinscribir(self, rut='11.111.111-1', nombre='Cliente Uno', email='cliente@correo.cl', **extra):
        datos = {'consentimiento': True, 'rut': rut, 'nombre': nombre, 'email': email, 'telefono': '+56 9 1111 2222',
                 'fallaReportada': 'No enciende', 'servicios': ['Mantención Física']}
        datos.update(extra)
        r = post(Client(), '/api/ordenes/', datos)
        self.assertEqual(r.status_code, 201, r.content)
        return r.json()['orden']['idOrden']

    def recepcionar(self, id_orden, tecnico='Ana Técnica'):
        return post(self.recepcion, f'/api/ordenes/{id_orden}/', {
            'estado': 'Recepcionado', 'tecnicoAsignado': tecnico})

    def completar_trabajo(self, id_orden):
        """El técnico inicia, confirma los servicios con el cliente y completa todo el checklist."""
        post(self.tecnico, f'/api/ordenes/{id_orden}/estado/', {'estado': 'En Taller'})
        post(self.tecnico, f'/api/ordenes/{id_orden}/', {'detalleInspeccionPrevia': 'Sin daños visibles'})   # la hace el técnico
        orden = post(self.tecnico, f'/api/ordenes/{id_orden}/', {'serviciosConfirmados': True}).json()['orden']
        for codigo in orden['checklists']:
            post(self.tecnico, f'/api/ordenes/{id_orden}/checklists/', {'codigo': codigo, 'resultado': 'OK'})

    def dejar_listo_para_entrega(self, id_orden, tecnico='Ana Técnica'):
        self.recepcionar(id_orden, tecnico)
        self.completar_trabajo(id_orden)
        r = post(self.tecnico, f'/api/ordenes/{id_orden}/listo/', {})
        self.assertEqual(r.status_code, 200, r.content)

    def entregar(self, id_orden, **extra):
        datos = {'pruebaOk': True}
        datos.update(extra)
        return post(self.tecnico, f'/api/ordenes/{id_orden}/entrega/', datos)


class PruebasAsignacionDeTecnico(BaseFlujo):
    def test_01_recepcion_ve_la_lista_de_tecnicos_activos(self):
        r = self.recepcion.get('/api/tecnicos/')
        self.assertEqual(r.status_code, 200)
        self.assertEqual([t['nombre'] for t in r.json()['tecnicos']], ['Ana Técnica', 'Beto Técnico'])
        self.assertEqual(self.tecnico.get('/api/tecnicos/').status_code, 403)
        self.assertEqual(Client().get('/api/tecnicos/').status_code, 401)

    def test_02_para_recepcionar_hay_que_asignar_un_tecnico(self):
        id_orden = self.preinscribir()
        r = post(self.recepcion, f'/api/ordenes/{id_orden}/', {'estado': 'Recepcionado'})
        self.assertEqual(r.status_code, 400)
        self.assertIn('asignar un técnico', r.json()['error'])
        self.assertEqual(self.recepcionar(id_orden).status_code, 200)

    def test_03_solo_se_puede_asignar_un_tecnico_real(self):
        id_orden = self.preinscribir()
        r = self.recepcionar(id_orden, 'Nadie Inventado')
        self.assertEqual(r.status_code, 400)
        self.assertEqual(OrdenServicio.objects.get(id=id_orden).estado, 'Preinscrito')

    def test_04_el_tecnico_solo_ve_los_equipos_asignados_a_el(self):
        a = self.preinscribir('11.111.111-1')
        b = self.preinscribir('22.222.222-2', 'Cliente Dos')
        self.recepcionar(a, 'Ana Técnica')
        self.recepcionar(b, 'Beto Técnico')

        def ids(cliente):
            return {o['idOrden'] for o in cliente.get('/api/ordenes/').json()['ordenes']}

        self.assertEqual(ids(self.tecnico), {a})
        self.assertEqual(ids(self.otro_tecnico), {b})

    def test_05_recepcion_puede_reasignar_hasta_que_el_equipo_entre_a_taller(self):
        id_orden = self.preinscribir()
        self.recepcionar(id_orden, 'Ana Técnica')
        r = post(self.recepcion, f'/api/ordenes/{id_orden}/', {'tecnicoAsignado': 'Beto Técnico'})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()['orden']['tecnicoAsignado'], 'Beto Técnico')
        post(self.otro_tecnico, f'/api/ordenes/{id_orden}/estado/', {'estado': 'En Taller'})
        r = post(self.recepcion, f'/api/ordenes/{id_orden}/', {'tecnicoAsignado': 'Ana Técnica'})
        self.assertEqual(r.status_code, 409)

    def test_06_el_tecnico_no_puede_asignar_ni_reasignar(self):
        id_orden = self.preinscribir()
        self.recepcionar(id_orden, 'Ana Técnica')
        post(self.tecnico, f'/api/ordenes/{id_orden}/', {'tecnicoAsignado': 'Beto Técnico'})
        self.assertEqual(OrdenServicio.objects.get(id=id_orden).tecnico_asignado, 'Ana Técnica')

    def test_07_los_accesorios_ya_no_existen(self):
        id_orden = self.preinscribir(accesorios='Cargador y mouse')
        orden = self.recepcion.get(f'/api/ordenes/{id_orden}/').json()['orden']
        self.assertNotIn('accesorios', orden['dispositivo'])


class PruebasTrabajoDelTecnico(BaseFlujo):
    def preparar(self):
        id_orden = self.preinscribir(servicios=['Mantención Física'])
        self.recepcionar(id_orden)
        return id_orden

    def test_01_el_tecnico_ve_la_falla_que_reporto_el_cliente(self):
        id_orden = self.preparar()
        orden = self.tecnico.get(f'/api/ordenes/{id_orden}/').json()['orden']
        self.assertEqual(orden['fallaReportada'], 'No enciende')

    def test_02_el_tecnico_confirma_y_ajusta_los_servicios(self):
        id_orden = self.preparar()
        orden = self.tecnico.get(f'/api/ordenes/{id_orden}/').json()['orden']
        self.assertFalse(orden['serviciosConfirmados'])
        self.assertEqual(orden['servicios'], ['Mantención Física'])      # lo que eligió el cliente

        r = post(self.tecnico, f'/api/ordenes/{id_orden}/', {'servicios': ['Mantención Física', 'Formateo'], 'serviciosConfirmados': True})
        orden = r.json()['orden']
        self.assertTrue(orden['serviciosConfirmados'])
        self.assertEqual(orden['servicios'], ['Mantención Física', 'Formateo'])
        self.assertIn('R-01', orden['checklists'])                        # el checklist suma el de Formateo

    def test_03_recepcion_ya_no_cambia_los_servicios(self):
        id_orden = self.preparar()
        post(self.recepcion, f'/api/ordenes/{id_orden}/', {'servicios': ['Formateo'], 'serviciosConfirmados': True})
        orden = OrdenServicio.objects.get(id=id_orden)
        self.assertEqual(orden.servicios, ['Mantención Física'])
        self.assertFalse(orden.servicios_confirmados)

    def test_04_toma_de_sintomas_lista_y_texto(self):
        id_orden = self.preparar()
        r = post(self.tecnico, f'/api/ordenes/{id_orden}/', {
            'sintomas': ['Muy lento', 'No enciende', 'Síntoma inventado'], 'sintomasDetalle': 'Tarda 10 minutos en iniciar'})
        orden = r.json()['orden']
        # Solo quedan los de la lista oficial, en el orden del catálogo
        self.assertEqual(orden['sintomas'], ['No enciende', 'Muy lento'])
        self.assertEqual(orden['sintomasDetalle'], 'Tarda 10 minutos en iniciar')

    def test_05_sintomas_y_sugerencias_las_registra_solo_el_tecnico(self):
        id_orden = self.preparar()
        post(self.recepcion, f'/api/ordenes/{id_orden}/', {'sintomas': ['Muy lento'], 'sugerencias': 'x'})
        orden = OrdenServicio.objects.get(id=id_orden)
        self.assertEqual((orden.sintomas, orden.sugerencias), ([], ''))
        r = post(self.tecnico, f'/api/ordenes/{id_orden}/', {'sugerencias': 'Cambiar el disco por un SSD'})
        self.assertEqual(r.json()['orden']['sugerencias'], 'Cambiar el disco por un SSD')
        # El docente las puede leer
        self.assertEqual(self.docente.get(f'/api/ordenes/{id_orden}/').json()['orden']['sugerencias'], 'Cambiar el disco por un SSD')


@override_settings(EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend', DEBUG=False)
class PruebasCierreYEncuesta(BaseFlujo):
    def test_01_el_tecnico_cierra_la_ficha_y_se_envia_la_encuesta_al_correo(self):
        id_orden = self.preinscribir()
        self.dejar_listo_para_entrega(id_orden)
        r = self.entregar(id_orden)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()['orden']['estado'], 'Entregado Conforme')
        self.assertIsNotNone(r.json()['orden']['pruebaConjunta'])        # el V°B° final: prueba conjunta con el cliente
        self.assertEqual(r.json()['encuesta']['estado'], 'Enviada')
        self.assertNotIn('enlace', r.json()['encuesta'])          # el enlace solo se muestra en modo desarrollo
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ['cliente@correo.cl'])
        self.assertRegex(mail.outbox[0].body, r'/encuesta/[\w-]+/')

    def test_02_recepcion_ya_no_puede_entregar(self):
        id_orden = self.preinscribir()
        self.dejar_listo_para_entrega(id_orden)
        r = post(self.recepcion, f'/api/ordenes/{id_orden}/entrega/', {'pruebaOk': True})
        self.assertEqual(r.status_code, 403)

    def test_03_el_tecnico_no_entrega_equipos_de_otro_ni_que_no_esten_listos(self):
        id_orden = self.preinscribir()
        self.recepcionar(id_orden)
        self.assertEqual(self.entregar(id_orden).status_code, 409)                       # aún no está listo para entrega
        self.completar_trabajo(id_orden)
        post(self.tecnico, f'/api/ordenes/{id_orden}/listo/', {})
        r = post(self.otro_tecnico, f'/api/ordenes/{id_orden}/entrega/', {'pruebaOk': True})
        self.assertEqual(r.status_code, 403)                                              # equipo de otro técnico

    def test_04_hay_que_confirmar_la_prueba_con_el_cliente(self):
        id_orden = self.preinscribir()
        self.dejar_listo_para_entrega(id_orden)
        self.assertEqual(post(self.tecnico, f'/api/ordenes/{id_orden}/entrega/', {}).status_code, 400)
        self.assertEqual(len(mail.outbox), 0)

    def test_05_si_retira_un_tercero_se_piden_sus_datos(self):
        id_orden = self.preinscribir()
        self.dejar_listo_para_entrega(id_orden)
        self.assertEqual(self.entregar(id_orden, retiradoPorTercero=True).status_code, 400)
        r = self.entregar(id_orden, retiradoPorTercero=True, nombreTercero='Juan Pérez', rutTercero='12.345.678-5')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()['orden']['retiro'], {'terceroRetira': True, 'nombreTercero': 'Juan Pérez', 'rutTercero': '12.345.678-5'})

    def test_06_una_sola_encuesta_por_cliente_se_envia_al_cerrar_el_ultimo_equipo(self):
        primero = self.preinscribir()
        segundo = self.preinscribir()      # mismo cliente, segundo equipo
        self.dejar_listo_para_entrega(primero)
        self.dejar_listo_para_entrega(segundo)

        r = self.entregar(primero)
        self.assertEqual(r.json()['encuesta']['estado'], 'Pendiente')    # aún le queda otro equipo en proceso
        self.assertEqual(len(mail.outbox), 0)

        r = self.entregar(segundo)
        self.assertEqual(r.json()['encuesta']['estado'], 'Enviada')
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(EncuestaCliente.objects.count(), 1)

    def test_07_no_se_vuelve_a_enviar_a_un_cliente_que_ya_recibio_su_encuesta(self):
        primero = self.preinscribir()
        self.dejar_listo_para_entrega(primero)
        self.entregar(primero)
        tercero = self.preinscribir()      # vuelve más tarde con otro equipo
        self.dejar_listo_para_entrega(tercero)
        r = self.entregar(tercero)
        self.assertEqual(r.json()['encuesta']['estado'], 'Ya enviada')
        self.assertEqual(len(mail.outbox), 1)

    def test_08_cliente_sin_correo_queda_registrado_y_no_falla(self):
        id_orden = self.preinscribir(email='')
        self.dejar_listo_para_entrega(id_orden)
        r = self.entregar(id_orden)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()['encuesta']['estado'], 'Sin correo')
        self.assertEqual(len(mail.outbox), 0)
        self.assertEqual(self.docente.get(f'/api/ordenes/{id_orden}/').json()['orden']['encuestaEstado'], 'Sin correo')

    def test_09_el_cliente_responde_desde_el_enlace_una_sola_vez(self):
        id_orden = self.preinscribir()
        self.dejar_listo_para_entrega(id_orden)
        self.entregar(id_orden)
        token = re.search(r'/encuesta/([\w-]+)/', mail.outbox[0].body).group(1)

        publico = Client()
        self.assertEqual(publico.get(f'/encuesta/{token}/').status_code, 200)               # la página es pública
        info = publico.get(f'/api/encuesta/{token}/').json()
        self.assertEqual((info['nombre'], info['respondida']), ('Cliente', False))

        self.assertEqual(post(publico, f'/api/encuesta/{token}/', {'nota': 9}).status_code, 400)
        r = post(publico, f'/api/encuesta/{token}/', {'nota': 5, 'comentario': 'Excelente atención'})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(post(publico, f'/api/encuesta/{token}/', {'nota': 1}).status_code, 409)   # solo una vez

        orden = self.docente.get(f'/api/ordenes/{id_orden}/').json()['orden']
        self.assertEqual(orden['encuestaEstado'], 'Respondida')
        self.assertEqual(orden['encuesta']['nota'], 5)

    def test_10_enlace_invalido(self):
        self.assertEqual(Client().get('/api/encuesta/no-existe/').status_code, 404)
        self.assertEqual(post(Client(), '/api/encuesta/no-existe/', {'nota': 5}).status_code, 404)

    def test_11_el_promedio_de_satisfaccion_usa_las_encuestas_respondidas(self):
        id_orden = self.preinscribir()
        self.dejar_listo_para_entrega(id_orden)
        self.entregar(id_orden)
        token = re.search(r'/encuesta/([\w-]+)/', mail.outbox[0].body).group(1)
        post(Client(), f'/api/encuesta/{token}/', {'nota': 4})
        self.assertEqual(self.docente.get('/api/metricas/').json()['promedioSatisfaccion'], 4.0)

    @override_settings(DEBUG=True)
    def test_12_en_modo_desarrollo_se_muestra_el_enlace_para_la_demostracion(self):
        id_orden = self.preinscribir()
        self.dejar_listo_para_entrega(id_orden)
        self.assertIn('/encuesta/', self.entregar(id_orden).json()['encuesta']['enlace'])

    def test_13_el_cierre_no_se_puede_registrar_por_otra_ruta(self):
        id_orden = self.preinscribir()
        self.dejar_listo_para_entrega(id_orden)
        r = post(self.tecnico, f'/api/ordenes/{id_orden}/estado/', {'estado': 'Entregado Conforme'})
        self.assertEqual(r.status_code, 400)
        self.assertEqual(OrdenServicio.objects.get(id=id_orden).estado, 'Listo para Entrega')


class PruebasMarcarListo(BaseFlujo):
    """Ya no hay V°B° del docente: el técnico marca el equipo listo, pero solo con el checklist completo."""

    def preparar(self):
        id_orden = self.preinscribir()
        self.recepcionar(id_orden)
        post(self.tecnico, f'/api/ordenes/{id_orden}/estado/', {'estado': 'En Taller'})
        post(self.tecnico, f'/api/ordenes/{id_orden}/', {'detalleInspeccionPrevia': 'Sin daños visibles'})
        return id_orden

    def listo(self, id_orden, cliente=None):
        return post(cliente or self.tecnico, f'/api/ordenes/{id_orden}/listo/', {})

    def test_01_sin_confirmar_los_servicios_no_se_puede(self):
        id_orden = self.preparar()
        r = self.listo(id_orden)
        self.assertEqual(r.status_code, 400)
        self.assertIn('Confirma los servicios', r.json()['error'])
        self.assertEqual(OrdenServicio.objects.get(id=id_orden).estado, 'En Taller')

    def test_02_con_el_checklist_incompleto_no_se_puede(self):
        id_orden = self.preparar()
        orden = post(self.tecnico, f'/api/ordenes/{id_orden}/', {'serviciosConfirmados': True}).json()['orden']
        codigos = list(orden['checklists'])
        for codigo in codigos[:-1]:                                         # deja un ítem pendiente
            post(self.tecnico, f'/api/ordenes/{id_orden}/checklists/', {'codigo': codigo, 'resultado': 'OK'})
        r = self.listo(id_orden)
        self.assertEqual(r.status_code, 400)
        self.assertIn('faltan 1 ítem', r.json()['error'])
        self.assertEqual(OrdenServicio.objects.get(id=id_orden).estado, 'En Taller')

    def test_03_con_el_checklist_completo_pasa_a_listo_para_entrega(self):
        id_orden = self.preparar()
        orden = post(self.tecnico, f'/api/ordenes/{id_orden}/', {'serviciosConfirmados': True}).json()['orden']
        for codigo in orden['checklists']:
            post(self.tecnico, f'/api/ordenes/{id_orden}/checklists/', {'codigo': codigo, 'resultado': 'OK'})
        r = self.listo(id_orden)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()['orden']['estado'], 'Listo para Entrega')
        self.assertTrue(any(o['texto'].startswith('[LISTO PARA ENTREGA]') for o in r.json()['orden']['observaciones']))

    def test_04_un_item_con_falla_cuenta_como_revisado(self):
        id_orden = self.preparar()
        orden = post(self.tecnico, f'/api/ordenes/{id_orden}/', {'serviciosConfirmados': True}).json()['orden']
        for i, codigo in enumerate(orden['checklists']):
            datos = {'codigo': codigo, 'resultado': 'FALLA', 'motivo': 'Pieza dañada'} if i == 0 else {'codigo': codigo, 'resultado': 'NO_APLICA'}
            post(self.tecnico, f'/api/ordenes/{id_orden}/checklists/', datos)
        self.assertEqual(self.listo(id_orden).status_code, 200)

    def test_05_el_docente_y_recepcion_no_pueden_marcarlo_listo(self):
        id_orden = self.preparar()
        self.assertEqual(self.listo(id_orden, self.docente).status_code, 403)
        self.assertEqual(self.listo(id_orden, self.recepcion).status_code, 403)

    def test_06_no_se_puede_saltar_el_checklist_cambiando_el_estado_a_mano(self):
        id_orden = self.preparar()
        r = post(self.tecnico, f'/api/ordenes/{id_orden}/estado/', {'estado': 'Listo para Entrega'})
        self.assertEqual(r.status_code, 400)
        r = post(self.tecnico, f'/api/ordenes/{id_orden}/', {'estado': 'Listo para Entrega'})
        self.assertEqual(r.status_code, 400)
        self.assertEqual(OrdenServicio.objects.get(id=id_orden).estado, 'En Taller')

    def test_07_solo_se_marca_listo_un_equipo_en_taller(self):
        id_orden = self.preinscribir()
        self.recepcionar(id_orden)                                           # aún "Recepcionado", sin iniciar
        self.assertEqual(self.listo(id_orden).status_code, 409)

    def test_08_el_equipo_de_otro_tecnico_no_se_puede_marcar(self):
        id_orden = self.preparar()
        self.assertEqual(self.listo(id_orden, self.otro_tecnico).status_code, 403)

    def test_09_el_docente_ya_no_tiene_visto_bueno_ni_pantalla_de_calidad(self):
        id_orden = self.preparar()
        self.assertEqual(post(self.docente, f'/api/ordenes/{id_orden}/visto-bueno/', {}).status_code, 404)
        self.assertEqual(self.docente.get('/control-calidad/').status_code, 404)

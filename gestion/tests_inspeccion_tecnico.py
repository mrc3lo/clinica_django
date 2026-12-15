"""
La inspección visual previa la hace el técnico en taller y no Recepción.
Recepción solo recepciona y asigna al técnico; sin la inspección registrada el equipo no se puede marcar listo.
"""

import json
from django.test import TestCase, Client
from gestion.models import OrdenServicio, Clinica
from gestion.utiles_tests import cliente_con_sesion

JSON = 'application/json'


def post(cliente, url, datos):
    return cliente.post(url, json.dumps(datos), content_type=JSON)


class PruebasInspeccionDelTecnico(TestCase):
    def setUp(self):
        self.recepcion = cliente_con_sesion('recepcion', 'rec_i', 'Recepción Uno')
        self.docente = cliente_con_sesion('docente', 'doc_i', 'Docente Uno')
        self.tecnico = cliente_con_sesion('tecnico', 'tec_i', 'Ana Técnica')
        self.otro = cliente_con_sesion('tecnico', 'tec_j', 'Beto Técnico')

    def nueva_orden(self):
        r = post(Client(), '/api/ordenes/', {'consentimiento': True, 'rut': '11.111.111-1', 'nombre': 'Cliente Uno',
                                             'telefono': '+56 9 1111 2222', 'email': 'c@correo.cl',
                                             'fallaReportada': 'Lento', 'servicios': ['Mantención Lógica']})
        self.assertEqual(r.status_code, 201, r.content)
        return r.json()['orden']['idOrden']

    def recepcionada(self):
        id_orden = self.nueva_orden()
        r = post(self.recepcion, f'/api/ordenes/{id_orden}/', {'estado': 'Recepcionado', 'tecnicoAsignado': 'Ana Técnica'})
        self.assertEqual(r.status_code, 200, r.content)
        return id_orden

    def inspeccion(self, id_orden):
        return OrdenServicio.objects.get(id=id_orden).detalle_inspeccion_previa or ''

    def test_01_recepcionar_no_pide_inspeccion_y_la_deja_pendiente(self):
        id_orden = self.recepcionada()
        self.assertEqual(self.inspeccion(id_orden), '')
        self.assertEqual(OrdenServicio.objects.get(id=id_orden).estado, 'Recepcionado')

    def test_02_recepcion_no_puede_registrar_la_inspeccion(self):
        id_orden = self.recepcionada()
        r = post(self.recepcion, f'/api/ordenes/{id_orden}/', {'detalleInspeccionPrevia': 'Rayón en la tapa'})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.inspeccion(id_orden), '')          # se ignora: no es de Recepción

    def test_03_tampoco_al_recepcionar_enviandola_junto_con_el_estado(self):
        id_orden = self.nueva_orden()
        post(self.recepcion, f'/api/ordenes/{id_orden}/', {'estado': 'Recepcionado', 'tecnicoAsignado': 'Ana Técnica',
                                                           'detalleInspeccionPrevia': 'Inspección de recepción'})
        self.assertEqual(self.inspeccion(id_orden), '')

    def test_04_el_registro_express_tampoco_guarda_inspeccion(self):
        r = post(self.recepcion, '/api/ordenes/', {'consentimiento': True, 'rut': '12.345.678-5', 'nombre': 'Express',
                                                   'telefono': '+56 9 1111 2222', 'fallaReportada': 'x',
                                                   'detalleInspeccionPrevia': 'No debería guardarse'})
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(self.inspeccion(r.json()['orden']['idOrden']), '')

    def test_05_el_tecnico_asignado_la_registra_y_queda_en_la_ficha(self):
        id_orden = self.recepcionada()
        r = post(self.tecnico, f'/api/ordenes/{id_orden}/', {'detalleInspeccionPrevia': 'Bisagra derecha suelta'})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()['orden']['detalleInspeccionPrevia'], 'Bisagra derecha suelta')
        self.assertEqual(self.inspeccion(id_orden), 'Bisagra derecha suelta')

    def test_06_un_tecnico_no_registra_la_inspeccion_de_un_equipo_ajeno(self):
        id_orden = self.recepcionada()
        r = post(self.otro, f'/api/ordenes/{id_orden}/', {'detalleInspeccionPrevia': 'No me corresponde'})
        self.assertEqual(r.status_code, 403)
        self.assertEqual(self.inspeccion(id_orden), '')

    def test_07_el_docente_no_la_registra(self):
        id_orden = self.recepcionada()
        r = post(self.docente, f'/api/ordenes/{id_orden}/', {'detalleInspeccionPrevia': 'Docente'})
        self.assertIn(r.status_code, (200, 403))
        self.assertEqual(self.inspeccion(id_orden), '')

    def preparar_para_listo(self, con_inspeccion):
        id_orden = self.recepcionada()
        post(self.tecnico, f'/api/ordenes/{id_orden}/estado/', {'estado': 'En Taller'})
        if con_inspeccion is not None:
            post(self.tecnico, f'/api/ordenes/{id_orden}/', {'detalleInspeccionPrevia': con_inspeccion})
        orden = post(self.tecnico, f'/api/ordenes/{id_orden}/', {'serviciosConfirmados': True}).json()['orden']
        for codigo in orden['checklists']:
            post(self.tecnico, f'/api/ordenes/{id_orden}/checklists/', {'codigo': codigo, 'resultado': 'OK'})
        return id_orden

    def test_08_sin_inspeccion_no_se_puede_marcar_listo(self):
        id_orden = self.preparar_para_listo(None)
        r = post(self.tecnico, f'/api/ordenes/{id_orden}/listo/', {})
        self.assertEqual(r.status_code, 400)
        self.assertIn('inspección visual', r.json()['error'])
        self.assertEqual(OrdenServicio.objects.get(id=id_orden).estado, 'En Taller')

    def test_09_una_inspeccion_en_blanco_no_cuenta(self):
        id_orden = self.preparar_para_listo('   ')
        self.assertEqual(post(self.tecnico, f'/api/ordenes/{id_orden}/listo/', {}).status_code, 400)

    def test_10_con_la_inspeccion_registrada_se_marca_listo(self):
        id_orden = self.preparar_para_listo('Sin daños visibles')
        r = post(self.tecnico, f'/api/ordenes/{id_orden}/listo/', {})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(OrdenServicio.objects.get(id=id_orden).estado, 'Listo para Entrega')

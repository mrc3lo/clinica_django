"""
Flujo secundario: un propietario que trae más de un dispositivo.
Cada equipo tiene su propia ficha, etiqueta y checklist; los datos del titular no se duplican.
"""

import json
from django.test import TestCase, Client
from gestion.models import Propietario, Dispositivo, OrdenServicio
from gestion.utiles_tests import cliente_con_sesion

JSON = 'application/json'
RUT = '11.111.111-1'


class PruebasPropietarioConVariosDispositivos(TestCase):
    def setUp(self):
        self.admin = cliente_con_sesion('admin')

    def inscribir(self, cliente=None, **extra):
        datos = {'consentimiento': True, 'rut': RUT, 'nombre': 'Cliente Doble', 'fallaReportada': 'Lento',
                 'tipoServicio': 'Mantención Lógica'}
        datos.update(extra)
        r = (cliente or self.admin).post('/api/ordenes/', json.dumps(datos), content_type=JSON)
        self.assertEqual(r.status_code, 201, r.content)
        return r.json()['orden']

    def inscribir_dos(self):
        a = self.inscribir(tipo='Notebook', marca='HP', modelo='Pavilion', numeroSerie='SER-A')
        b = self.inscribir(tipo='PC de Escritorio', marca='Dell', modelo='Optiplex', numeroSerie='SER-B')
        return a, b

    def test_01_dos_equipos_del_mismo_rut_comparten_un_solo_titular(self):
        self.inscribir_dos()
        self.assertEqual(Propietario.objects.filter(rut=RUT).count(), 1)
        self.assertEqual(Dispositivo.objects.filter(propietario__rut=RUT).count(), 2)
        self.assertEqual(OrdenServicio.objects.filter(dispositivo__propietario__rut=RUT).count(), 2)

    def test_02_cada_equipo_tiene_su_propia_ficha_y_etiqueta(self):
        a, b = self.inscribir_dos()
        self.assertNotEqual(a['idOrden'], b['idOrden'])
        etiquetas = set(Dispositivo.objects.filter(propietario__rut=RUT).values_list('etiqueta_taller', flat=True))
        self.assertEqual(len(etiquetas), 2)
        self.assertNotEqual(a['dispositivo']['numeroSerie'], b['dispositivo']['numeroSerie'])

    def test_03_la_busqueda_por_rut_muestra_los_dos_equipos_para_elegir(self):
        self.inscribir_dos()
        r = self.admin.get('/api/ordenes/?rut=11.111.111-1')
        self.assertEqual(r.status_code, 200)
        marcas = sorted(o['dispositivo']['marca'] for o in r.json()['ordenes'])
        self.assertEqual(marcas, ['Dell', 'HP'])

    def test_04_atender_un_equipo_no_cambia_el_estado_del_otro(self):
        a, b = self.inscribir_dos()
        r = self.admin.post(f"/api/ordenes/{a['idOrden']}/estado/", json.dumps({'estado': 'En Taller'}), content_type=JSON)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(OrdenServicio.objects.get(id=a['idOrden']).estado, 'En Taller')
        self.assertEqual(OrdenServicio.objects.get(id=b['idOrden']).estado, 'Preinscrito')

    def test_05_un_titular_existente_no_se_sobrescribe_al_traer_otro_equipo(self):
        self.inscribir(nombre='Nombre Original', numeroSerie='SER-A')
        # El segundo equipo llega por el QR público (sin sesión): no puede cambiar los datos del titular
        self.inscribir(cliente=Client(), nombre='Otro Nombre', numeroSerie='SER-B', marca='Dell')
        self.assertEqual(Propietario.objects.get(rut=RUT).nombre_completo, 'Nombre Original')

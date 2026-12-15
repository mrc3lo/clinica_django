"""
Pruebas de las correcciones de seguridad de la etapa de testeo (informe N°4):
H-01 Content-Security-Policy, H-02 bloqueo de login en caché compartida,
H-03 HSTS configurable y H-04 límite de solicitudes en la encuesta pública.
"""

import json
from django.conf import settings
from django.core.cache import cache
from django.test import TestCase, Client
from autenticacion.models import Usuario
from gestion.models import Propietario, EncuestaCliente, Clinica
from api import views as vistas

JSON = 'application/json'


class PruebasCabeceraCSP(TestCase):
    """H-01 (A05; ISO 27001 A.8.26, A.8.28)."""

    def test_01_las_paginas_y_la_api_envian_content_security_policy(self):
        c = Client()
        for ruta in ['/login/', '/api/salud/']:
            r = c.get(ruta)
            csp = r.headers.get('Content-Security-Policy', '')
            self.assertIn("default-src 'self'", csp, ruta)
            self.assertIn("frame-ancestors 'none'", csp, ruta)
            self.assertIn("object-src 'none'", csp, ruta)
            self.assertIn("base-uri 'self'", csp, ruta)
            self.assertIn("form-action 'self'", csp, ruta)

    def test_02_la_politica_no_permite_scripts_de_otros_origenes(self):
        csp = Client().get('/login/').headers['Content-Security-Policy']
        script = [p for p in csp.split(';') if p.strip().startswith('script-src')][0]
        self.assertNotIn('http', script)
        self.assertNotIn('*', script)

    def test_03_ninguna_plantilla_carga_recursos_externos(self):
        # Si alguna página cargara un recurso externo, la política lo bloquearía y la página se rompería
        import pathlib
        for archivo in pathlib.Path(settings.BASE_DIR, 'templates').glob('*.html'):
            texto = archivo.read_text(encoding='utf-8')
            self.assertNotRegex(texto, r'(src|href)="https?://', archivo.name)


class PruebasLimitesCompartidos(TestCase):
    """H-02 y H-04 (A07, A04; ISO 27001 A.8.5, A.8.6, A.8.20)."""

    def setUp(self):
        cache.clear()

    def test_01_la_cache_es_compartida_entre_procesos(self):
        backend = settings.CACHES['default']['BACKEND']
        self.assertNotIn('locmem', backend.lower())

    def test_02_el_bloqueo_de_login_se_guarda_en_la_cache_compartida(self):
        Usuario.objects.create(nombre_usuario='bloq', nombre_completo='Bloq', rol='tecnico', activo=True)
        c = Client()
        for _ in range(vistas.MAX_INTENTOS_LOGIN):
            c.post('/api/autenticacion/login/', json.dumps({'usuario': 'bloq', 'clave': 'mala'}), content_type=JSON)
        llave = f'login:127.0.0.1:bloq'
        self.assertEqual(cache.get(llave), vistas.MAX_INTENTOS_LOGIN)
        r = c.post('/api/autenticacion/login/', json.dumps({'usuario': 'bloq', 'clave': 'mala'}), content_type=JSON)
        self.assertEqual(r.status_code, 429)

    def test_03_la_encuesta_publica_limita_las_solicitudes_por_ip(self):
        c = Client()
        codigos = [c.get('/api/encuesta/token-inexistente/').status_code for _ in range(vistas.MAX_SOLICITUDES_ENCUESTA + 3)]
        self.assertEqual(codigos[0], 404)
        self.assertEqual(codigos[-1], 429)
        self.assertEqual(codigos.count(429), 3)

    def test_04_el_limite_de_la_encuesta_no_afecta_a_otra_ip(self):
        c = Client()
        for _ in range(vistas.MAX_SOLICITUDES_ENCUESTA + 1):
            c.get('/api/encuesta/token-inexistente/')
        otro = Client(REMOTE_ADDR='10.0.0.9')
        self.assertEqual(otro.get('/api/encuesta/token-inexistente/').status_code, 404)

    def test_05_una_encuesta_valida_sigue_respondiendose_dentro_del_limite(self):
        clinica = Clinica.objects.filter(estado='Activa').first()
        prop = Propietario.objects.create(rut='11.111.111-1', nombre_completo='Ana Prueba', consentimiento_datos=True)
        enc = EncuestaCliente.objects.create(propietario=prop, clinica=clinica, token='tok-valido-123')
        c = Client()
        self.assertEqual(c.get('/api/encuesta/tok-valido-123/').status_code, 200)
        r = c.post('/api/encuesta/tok-valido-123/', json.dumps({'nota': 5}), content_type=JSON)
        self.assertEqual(r.status_code, 200)

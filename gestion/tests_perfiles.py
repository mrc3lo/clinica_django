"""
Pruebas de los perfiles dinámicos: permisos por aplicación (Consultar/Ingresar/Modificar/Eliminar),
ventana de administración de perfiles y cambio de perfil de los usuarios.
"""

import json

from django.test import TestCase, Client

from autenticacion.models import Perfil, Usuario
from gestion.models import Clinica, Dispositivo, OrdenServicio, Propietario
from gestion.utiles_tests import cliente_con_sesion


def post(cliente, url, datos=None):
    return cliente.post(url, json.dumps(datos or {}), content_type='application/json')


def entrar(nombre_usuario, clave='clave1234'):
    cliente = Client()
    r = post(cliente, '/api/autenticacion/login/', {'usuario': nombre_usuario, 'clave': clave})
    return cliente, r


def crear_usuario(nombre_usuario, perfil, nombre_completo=None):
    u = Usuario(nombre_usuario=nombre_usuario, nombre_completo=nombre_completo or nombre_usuario.title(), perfil=perfil)
    u.fijar_contrasena('clave1234')
    u.save()
    return u


class PruebasPerfilesDelSistema(TestCase):
    def test_01_los_cuatro_perfiles_existen_y_cada_usuario_recibe_el_de_su_rol(self):
        self.assertEqual(set(Perfil.objects.values_list('codigo', flat=True)), {'admin', 'docente', 'recepcion', 'tecnico'})
        u = Usuario(nombre_usuario='t1', nombre_completo='Técnico Uno', rol='tecnico')
        u.fijar_contrasena('x12345678')
        u.save()
        self.assertEqual(u.perfil.codigo, 'tecnico')
        self.assertTrue(u.puede('taller', 'M'))
        self.assertFalse(u.puede('panel', 'C'))

    def test_02_el_login_lleva_a_la_primera_seccion_que_permite_el_perfil(self):
        for rol, destino in [('admin', '/'), ('docente', '/'), ('recepcion', '/recepcion/'), ('tecnico', '/taller/')]:
            u = Usuario(nombre_usuario=f'u_{rol}', nombre_completo=rol, rol=rol)
            u.fijar_contrasena('clave1234')
            u.save()
            _, r = entrar(f'u_{rol}')
            self.assertEqual(r.json()['url_destino'], destino, rol)
            self.assertIn('permisos', r.json()['usuario'])


class PruebasPermisosEditables(TestCase):
    def setUp(self):
        self.admin = cliente_con_sesion('admin', 'adm')
        self.docente_perfil = Perfil.objects.get(codigo='docente')

    def test_01_quitar_metricas_al_docente_le_cierra_la_pagina_y_la_api(self):
        docente = cliente_con_sesion('docente', 'doc')
        self.assertEqual(docente.get('/metricas/').status_code, 200)
        permisos = dict(self.docente_perfil.permisos)
        permisos.pop('metricas')
        permisos.pop('panel')
        r = post(self.admin, f'/api/admin/perfiles/{self.docente_perfil.id}/', {'permisos': permisos})
        self.assertEqual(r.status_code, 200, r.content)
        resp = docente.get('/metricas/')
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(resp.url, '/estudiantes/?aviso=sin-acceso')
        self.assertEqual(docente.get('/api/metricas/').status_code, 403)

    def test_02_dar_permiso_de_recepcion_al_docente_le_abre_esa_seccion(self):
        docente = cliente_con_sesion('docente', 'doc')
        self.assertEqual(docente.get('/recepcion/').status_code, 302)
        permisos = dict(self.docente_perfil.permisos, recepcion=['C'])
        post(self.admin, f'/api/admin/perfiles/{self.docente_perfil.id}/', {'permisos': permisos})
        self.assertEqual(docente.get('/recepcion/').status_code, 200)

    def test_03_los_permisos_se_normalizan(self):
        r = post(self.admin, '/api/admin/perfiles/', {'nombre': 'Ayudante', 'permisos': {
            'taller': ['M', 'X'], 'metricas': ['E'], 'inventada': ['C'], 'entrega': ['C']}})
        self.assertEqual(r.status_code, 201, r.content)
        # Modificar implica Consultar; las acciones o aplicaciones que no existen se descartan
        self.assertEqual(r.json()['perfil']['permisos'], {'taller': ['C', 'M'], 'entrega': ['C']})

    def test_04_el_administrador_no_se_edita_ni_nadie_edita_su_propio_perfil(self):
        admin_perfil = Perfil.objects.get(codigo='admin')
        r = post(self.admin, f'/api/admin/perfiles/{admin_perfil.id}/', {'vigente': False})
        self.assertEqual(r.status_code, 409)
        # Un perfil personalizado que administra perfiles no puede editarse a sí mismo
        gestor = Perfil.objects.create(nombre='Gestor de perfiles', permisos={'perfiles': ['C', 'I', 'M']})
        crear_usuario('gestor', gestor)
        cliente, _ = entrar('gestor')
        r = post(cliente, f'/api/admin/perfiles/{gestor.id}/', {'permisos': {'perfiles': ['C', 'I', 'M', 'E'], 'usuarios': ['C', 'M']}})
        self.assertEqual(r.status_code, 409)
        # ...pero sí edita otros
        self.assertEqual(post(cliente, f'/api/admin/perfiles/{self.docente_perfil.id}/', {'descripcion': 'Nueva'}).status_code, 200)

    def test_05_sin_permiso_de_perfiles_no_se_ve_ni_se_modifica(self):
        docente = cliente_con_sesion('docente', 'doc')
        self.assertEqual(docente.get('/api/admin/perfiles/').status_code, 403)
        self.assertEqual(post(docente, f'/api/admin/perfiles/{self.docente_perfil.id}/', {'permisos': {'perfiles': ['C', 'M']}}).status_code, 403)
        self.assertEqual(docente.get('/administracion/').status_code, 302)

    def test_06_solo_consultar_perfiles_no_permite_guardar(self):
        lector = Perfil.objects.create(nombre='Lector', permisos={'perfiles': ['C']})
        crear_usuario('lector', lector)
        cliente, _ = entrar('lector')
        self.assertEqual(cliente.get('/api/admin/perfiles/').status_code, 200)
        self.assertEqual(cliente.get('/administracion/').status_code, 200)
        self.assertEqual(post(cliente, f'/api/admin/perfiles/{self.docente_perfil.id}/', {'descripcion': 'x'}).status_code, 403)
        self.assertEqual(post(cliente, '/api/admin/perfiles/', {'nombre': 'Otro'}).status_code, 403)


class PruebasPerfilesPersonalizados(TestCase):
    def setUp(self):
        self.admin = cliente_con_sesion('admin', 'adm')

    def crear(self, nombre, permisos, **extra):
        r = post(self.admin, '/api/admin/perfiles/', dict(nombre=nombre, permisos=permisos, **extra))
        self.assertEqual(r.status_code, 201, r.content)
        return Perfil.objects.get(pk=r.json()['perfil']['id'])

    def test_01_un_perfil_personalizado_da_exactamente_sus_permisos(self):
        perfil = self.crear('Solo métricas', {'metricas': ['C']})
        crear_usuario('analista', perfil)
        cliente, r = entrar('analista')
        self.assertEqual(r.json()['url_destino'], '/metricas/')
        self.assertEqual(cliente.get('/metricas/').status_code, 200)
        self.assertEqual(cliente.get('/api/metricas/').status_code, 200)
        self.assertEqual(cliente.get('/taller/').status_code, 302)
        self.assertEqual(cliente.get('/api/propietarios/').status_code, 403)

    def test_02_nombre_obligatorio_y_unico(self):
        self.assertEqual(post(self.admin, '/api/admin/perfiles/', {'nombre': 'ab'}).status_code, 400)
        self.assertEqual(post(self.admin, '/api/admin/perfiles/', {'nombre': 'docente supervisor'}).status_code, 400)

    def test_03_dar_de_baja_un_perfil_deja_a_sus_usuarios_sin_acceso(self):
        perfil = self.crear('Temporal', {'metricas': ['C']})
        crear_usuario('temp', perfil)
        cliente, _ = entrar('temp')
        self.assertEqual(cliente.get('/api/metricas/').status_code, 200)
        post(self.admin, f'/api/admin/perfiles/{perfil.id}/', {'vigente': False})
        # La sesión abierta deja de valer y no puede volver a entrar
        self.assertEqual(cliente.get('/api/metricas/').status_code, 401)
        _, r = entrar('temp')
        self.assertEqual(r.status_code, 403)

    def test_04_un_perfil_sin_ninguna_seccion_no_puede_entrar(self):
        perfil = self.crear('Vacío', {})
        crear_usuario('vacio', perfil)
        _, r = entrar('vacio')
        self.assertEqual(r.status_code, 403)

    def test_05_eliminar_solo_perfiles_personalizados_sin_usuarios(self):
        perfil = self.crear('Borrable', {'metricas': ['C']})
        u = crear_usuario('b1', perfil)
        self.assertEqual(self.admin.delete(f'/api/admin/perfiles/{perfil.id}/').status_code, 409)
        u.perfil = Perfil.objects.get(codigo='docente')
        u.save()
        self.assertEqual(self.admin.delete(f'/api/admin/perfiles/{perfil.id}/').status_code, 200)
        self.assertFalse(Perfil.objects.filter(pk=perfil.id).exists())
        sistema = Perfil.objects.get(codigo='recepcion')
        self.assertEqual(self.admin.delete(f'/api/admin/perfiles/{sistema.id}/').status_code, 409)

    def test_06_un_perfil_de_taller_personalizado_se_puede_asignar_como_tecnico(self):
        perfil = self.crear('Ayudante de taller', {'taller': ['C', 'M'], 'bitacora': ['C', 'I']})
        crear_usuario('ayu', perfil, 'Ana Ayudante')
        recepcion = cliente_con_sesion('recepcion', 'rec')
        nombres = [t['nombre'] for t in recepcion.get('/api/tecnicos/').json()['tecnicos']]
        self.assertIn('Ana Ayudante', nombres)


class PruebasPermisosEnLasFichas(TestCase):
    """Los permisos de 'Equipos de todos los técnicos' y 'Datos personales' cambian qué fichas y datos se ven."""

    def setUp(self):
        self.admin = cliente_con_sesion('admin', 'adm')
        prop = Propietario.objects.create(rut='12.345.678-5', nombre_completo='Cliente Uno', telefono='+56 9 1234 5678')
        disp = Dispositivo.objects.create(propietario=prop, tipo='Notebook', marca='HP', modelo='15', etiqueta_taller='CLI-PC-X-0001')
        self.orden = OrdenServicio.objects.create(clinica=Clinica.activa(), dispositivo=disp, etiqueta_taller='CLI-PC-X-0001',
                                                  estado='En Taller', tecnico_asignado='Otra Persona')

    def test_01_sin_equipos_de_todos_solo_ve_los_suyos_y_con_el_permiso_ve_todos(self):
        perfil = Perfil.objects.create(nombre='Taller limitado', permisos={'taller': ['C', 'M']})
        crear_usuario('lim', perfil, 'Técnico Limitado')
        cliente, _ = entrar('lim')
        self.assertEqual(cliente.get('/api/ordenes/').json()['ordenes'], [])
        self.assertEqual(cliente.get(f'/api/ordenes/{self.orden.id}/').status_code, 403)
        post(self.admin, f'/api/admin/perfiles/{perfil.id}/', {'permisos': {'taller': ['C', 'M'], 'equipos_todos': ['C']}})
        self.assertEqual(len(cliente.get('/api/ordenes/').json()['ordenes']), 1)

    def test_02_el_rut_se_enmascara_sin_permiso_de_datos_personales(self):
        perfil = Perfil.objects.create(nombre='Supervisor anónimo', permisos={'panel': ['C'], 'equipos_todos': ['C']})
        crear_usuario('sup', perfil)
        cliente, _ = entrar('sup')
        rut = cliente.get(f'/api/ordenes/{self.orden.id}/').json()['orden']['propietario']['rut']
        self.assertNotEqual(rut, '12.345.678-5')
        post(self.admin, f'/api/admin/perfiles/{perfil.id}/', {'permisos': {'panel': ['C'], 'equipos_todos': ['C'], 'datos_personales': ['C']}})
        self.assertEqual(cliente.get(f'/api/ordenes/{self.orden.id}/').json()['orden']['propietario']['rut'], '12.345.678-5')

    def test_03_solo_consultar_no_permite_modificar_la_ficha(self):
        perfil = Perfil.objects.create(nombre='Observador', permisos={'panel': ['C'], 'equipos_todos': ['C']})
        crear_usuario('obs', perfil)
        cliente, _ = entrar('obs')
        self.assertEqual(post(cliente, f'/api/ordenes/{self.orden.id}/', {'sugerencias': 'x'}).status_code, 403)
        self.assertEqual(post(cliente, f'/api/ordenes/{self.orden.id}/estado/', {'estado': 'Pausado'}).status_code, 403)

    def test_04_exportar_datos_personales_exige_ese_permiso(self):
        perfil = Perfil.objects.create(nombre='Exportador', permisos={'clinicas': ['C'], 'exportacion': ['C']})
        crear_usuario('exp', perfil)
        cliente, _ = entrar('exp')
        clinica = Clinica.activa()
        self.assertEqual(cliente.get(f'/api/admin/clinicas/{clinica.id}/exportar/').status_code, 200)
        self.assertEqual(cliente.get(f'/api/admin/clinicas/{clinica.id}/exportar/?datosPersonales=1').status_code, 403)
        self.assertEqual(post(cliente, f'/api/admin/clinicas/{clinica.id}/cerrar/').status_code, 403)


class PruebasUsuariosYPerfiles(TestCase):
    def setUp(self):
        self.admin = cliente_con_sesion('admin', 'adm')
        self.tecnico = Usuario(nombre_usuario='tec', nombre_completo='Técnico', rol='tecnico')
        self.tecnico.fijar_contrasena('clave1234')
        self.tecnico.save()

    def test_01_el_administrador_cambia_el_perfil_de_un_usuario(self):
        docente = Perfil.objects.get(codigo='docente')
        r = post(self.admin, f'/api/admin/usuarios/{self.tecnico.id}/', {'perfil': docente.id})
        self.assertEqual(r.status_code, 200, r.content)
        self.tecnico.refresh_from_db()
        self.assertEqual((self.tecnico.perfil_id, self.tecnico.rol), (docente.id, 'docente'))

    def test_02_desactivar_una_cuenta_le_quita_el_acceso(self):
        cliente, _ = entrar('tec')
        post(self.admin, f'/api/admin/usuarios/{self.tecnico.id}/', {'activo': False})
        self.assertEqual(cliente.get('/api/ordenes/').status_code, 401)

    def test_03_nadie_cambia_su_propia_cuenta(self):
        yo = Usuario.objects.get(nombre_usuario='adm')
        r = post(self.admin, f'/api/admin/usuarios/{yo.id}/', {'activo': False})
        self.assertEqual(r.status_code, 409)

    def test_04_solo_el_administrador_asigna_el_perfil_de_administrador(self):
        gestor = Perfil.objects.create(nombre='Gestor de usuarios', permisos={'usuarios': ['C', 'M']})
        crear_usuario('gu', gestor)
        cliente, _ = entrar('gu')
        admin_perfil = Perfil.objects.get(codigo='admin')
        self.assertEqual(post(cliente, f'/api/admin/usuarios/{self.tecnico.id}/', {'perfil': admin_perfil.id}).status_code, 403)
        yo_admin = Usuario.objects.get(nombre_usuario='adm')
        self.assertEqual(post(cliente, f'/api/admin/usuarios/{yo_admin.id}/', {'activo': False}).status_code, 403)
        docente = Perfil.objects.get(codigo='docente')
        self.assertEqual(post(cliente, f'/api/admin/usuarios/{self.tecnico.id}/', {'perfil': docente.id}).status_code, 200)

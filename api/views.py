"""
Módulo API REST - Endpoints JSON con Autenticación Local Propia
No depende de django.contrib.auth. Utiliza la tabla propia 'Usuario' en SQLite
y el manejo de sesiones estándar de Django (request.session).
"""

import json
import logging
from datetime import datetime, timedelta
import re
import secrets
import unicodedata
from django.conf import settings
from django.core.cache import cache
from django.core.mail import send_mail
from django.http import JsonResponse
from django.utils import timezone
from django.db import transaction

# Importamos nuestro modelo propio de Usuario y utilidades de sesión
from autenticacion.models import Usuario
from autenticacion.decoradores import obtener_usuario_actual, api_permiso, api_solo_administrador, pagina_de_inicio
from autenticacion.models import Perfil
from autenticacion.permisos import PERMISOS_ESCRITURA_ORDEN
from gestion.models import (
    Propietario, 
    Dispositivo, 
    OrdenServicio, 
    ItemChecklist, 
    ObservacionOrden, 
    VistoBuenoDocente, 
    EvaluacionSatisfaccion,
    PlantillaChecklist,
    EncuestaCliente,
    Clinica,
    ESTADOS_ORDEN,
    TIPOS_DISPOSITIVO,
    normalizar_servicios,
    normalizar_sintomas
)
from gestion.validadores import (
    validar_rut, formatear_rut, enmascarar_rut, validar_telefono, validar_correo,
    texto_seguro, MAX_NOMBRE, MAX_TEXTO_CORTO, MAX_TEXTO_LARGO
)

# Bitácora de seguridad (OWASP A09): intentos de login fallidos, bloqueos y acciones sensibles
registro = logging.getLogger('clinica')

# Roles del personal que puede usar la API (el administrador siempre tiene pase)
ROLES_PERSONAL = ['recepcion', 'docente', 'tecnico']
ESTADOS_VALIDOS = [e for e, _ in ESTADOS_ORDEN]
TIPOS_DISPOSITIVO_VALIDOS = [t for t, _ in TIPOS_DISPOSITIVO]
CRITICIDADES_VALIDAS = ('Baja', 'Media', 'Alta')

# Protección contra fuerza bruta en el login: 5 intentos fallidos por usuario y equipo cada 15 minutos
MAX_INTENTOS_LOGIN = 5
VENTANA_BLOQUEO_SEGUNDOS = 15 * 60

# Encuesta pública (sin sesión): máximo de solicitudes por IP en la ventana
MAX_SOLICITUDES_ENCUESTA = 60
VENTANA_ENCUESTA_SEGUNDOS = 10 * 60

# Catálogo estándar de checklists según el informe técnico de INACAP
CATALOGO_CHECKLISTS = {
    'Mantención Física': [
        ('F-01', 'Inspección y Apertura: Verificación de pernos de chasis y desmontaje seguro'),
        ('F-02', 'Limpieza y Desempolvado: Soplado de coolers y disipador térmico'),
        ('F-03', 'Renovación Térmica: Limpieza y cambio de pasta térmica en CPU/GPU'),
        ('F-04', 'Puertos e Interfaces: Limpieza y desoxidación de puertos I/O'),
        ('F-05', 'Reensamblaje y Torque: Cierre de chasis y torque de tornillos'),
    ],
    'Mantención Lógica': [
        ('L-01', 'Depuración de Almacenamiento: Eliminación de temporales (%temp%) y liberador'),
        ('L-02', 'Optimización de Inicio: Desactivación de apps redundantes y bloatware'),
        ('L-03', 'Seguridad y Malware: Escaneo completo antivirus y antimalware'),
        ('L-04', 'Integridad de Sistema: Comprobación con sfc /scannow y DISM'),
        ('L-05', 'Controladores y Actualizaciones: Actualización de drivers críticos'),
    ],
    'Formateo': [
        ('R-01', 'Verificación de Respaldo: Comprobación obligatoria de consentimiento'),
        ('R-02', 'Configuración de Arranque: Ajuste UEFI/BIOS y Secure Boot'),
        ('R-03', 'Particionamiento e Instalación: Limpieza e instalación limpia de SO'),
        ('R-04', 'Paquetería Base: Instalación de utilitarios base y ofimática'),
        ('R-05', 'Comprobación Funcional: Reconocimiento de drivers y activación'),
    ]
}


def obtener_catalogo_checklist(tipo_servicio, clinica):
    """
    Retorna la lista (codigo, descripcion) de checklist para un tipo de servicio en una edición anual.
    Usa la plantilla cargada por CSV para ese año; si no hay ninguna, usa el catálogo por defecto.
    """
    plantilla = PlantillaChecklist.objects.filter(clinica=clinica, tipo_servicio=tipo_servicio)
    if plantilla.exists():
        return [(p.codigo, p.descripcion) for p in plantilla]
    return CATALOGO_CHECKLISTS.get(tipo_servicio, [])


def _sin_tildes_minusculas(texto):
    texto = unicodedata.normalize('NFD', texto or '')
    return ''.join(c for c in texto if unicodedata.category(c) != 'Mn').lower()


def titular_coincide(propietario, texto):
    """
    True si el texto buscado coincide con el titular:
    - por nombre: todas las palabras escritas aparecen en el nombre (sin importar tildes ni mayúsculas)
    - por RUT: si el texto tiene algún número, se compara sin puntos ni guion
    """
    nombre = _sin_tildes_minusculas(propietario.nombre_completo)
    palabras = _sin_tildes_minusculas(texto).split()
    if palabras and all(p in nombre for p in palabras):
        return True
    if any(c.isdigit() for c in texto):
        rut_buscado = re.sub(r'[^0-9kK]', '', texto).lower()
        rut_titular = re.sub(r'[^0-9kK]', '', propietario.rut).lower()
        return bool(rut_buscado) and rut_buscado in rut_titular
    return False


def orden_oculta_para_tecnico(usuario, orden):
    """
    Recepción asigna cada equipo a un técnico: el técnico solo ve (y puede modificar) los equipos
    que tiene asignados. Los de otros técnicos, o los que aún no tienen técnico, le quedan ocultos.
    """
    # Quien puede ver los equipos de todos los técnicos no tiene restricción
    if not usuario or usuario.puede('equipos_todos', 'C'):
        return False
    return (orden.tecnico_asignado or '').strip().lower() != usuario.nombre_completo.strip().lower()


def puede_ver_ediciones_anteriores(usuario):
    """Solo los perfiles con el permiso «Clínicas por año» (por defecto, el Administrador) ven años anteriores."""
    return bool(usuario and usuario.puede('clinicas', 'C'))


def edicion_vigente():
    """La edición que ve todo el personal sin permiso de años anteriores: la activa o, si no hay, la más reciente."""
    return Clinica.activa() or Clinica.objects.first()


def clinica_seleccionada(request):
    """
    La edición anual que el usuario está viendo (queda en su sesión).
    Si no eligió ninguna: la activa o, si no hay, la más reciente.
    Quien no puede ver años anteriores siempre ve la edición vigente, aunque su sesión diga otra cosa.
    """
    if not puede_ver_ediciones_anteriores(obtener_usuario_actual(request)):
        return edicion_vigente()
    elegida = request.session.get('clinica_id')
    clinica = Clinica.objects.filter(pk=elegida).first() if elegida else None
    return clinica or edicion_vigente()


def orden_de_edicion_anterior_oculta(usuario, orden):
    """True si la ficha es de una edición cerrada y el usuario no tiene permiso para ver años anteriores."""
    return not orden.clinica.abierta and not puede_ver_ediciones_anteriores(usuario)


def respuesta_clinica_cerrada(orden):
    return JsonResponse({
        'error': f'La {orden.clinica.nombre} está cerrada: solo se puede consultar, no modificar.'
    }, status=409)


def respuesta_orden_ajena():
    return JsonResponse({'error': 'Esta orden está asignada a otro técnico.'}, status=403)


def tecnico_existe(nombre):
    """True si hay un técnico activo con ese nombre (Recepción solo puede asignar técnicos reales)."""
    return tecnicos_asignables().filter(nombre_completo=nombre).exists()


def tecnicos_asignables():
    """Usuarios activos a los que se les puede asignar un equipo: su perfil vigente trabaja en taller."""
    ids = [p.id for p in Perfil.objects.filter(vigente=True) if not p.es_admin and p.puede('taller', 'M')]
    return Usuario.objects.filter(activo=True, perfil_id__in=ids)


# Estados en los que un equipo todavía "está en proceso" (aún no se entrega al cliente)
ESTADOS_EN_PROCESO = ['Recepcionado', 'En Taller', 'Pausado', 'Listo para Entrega']


def enmascarar_correo(correo):
    usuario, _, dominio = (correo or '').partition('@')
    return f'{usuario[:1]}***@{dominio}' if dominio else ''


def gestionar_encuesta_al_cerrar(orden, request):
    """
    Se envía UNA sola encuesta por cliente, a su correo, cuando se cierra la ficha de su último equipo.
    Si el cliente ya recibió su encuesta, o aún tiene otros equipos en proceso, no se envía otra.
    Devuelve un resumen para mostrárselo al técnico.
    """
    propietario = orden.dispositivo.propietario
    encuesta = EncuestaCliente.objects.filter(propietario=propietario, clinica=orden.clinica).first()
    if encuesta is not None and encuesta.estado_envio == 'Enviada':
        return {'estado': 'Ya enviada', 'mensaje': 'Este cliente ya recibió su encuesta: no se envía otra.'}

    otros = OrdenServicio.objects.filter(
        dispositivo__propietario=propietario, clinica=orden.clinica, estado__in=ESTADOS_EN_PROCESO).exclude(pk=orden.pk).count()
    if otros:
        return {'estado': 'Pendiente',
                'mensaje': f'El cliente tiene {otros} equipo(s) más en proceso: la encuesta se enviará al cerrar el último.'}

    if encuesta is None:
        encuesta = EncuestaCliente(propietario=propietario, clinica=orden.clinica, token=secrets.token_urlsafe(32))
    enlace = request.build_absolute_uri(f'/encuesta/{encuesta.token}/')

    if not propietario.correo:
        encuesta.estado_envio = 'Sin correo'
        encuesta.save()
        return {'estado': 'Sin correo', 'mensaje': 'El cliente no tiene correo registrado: no se pudo enviar la encuesta.'}

    primer_nombre = propietario.nombre_completo.split()[0] if propietario.nombre_completo else 'cliente'
    cuerpo = (
        f'Hola {primer_nombre},\n\n'
        'Gracias por confiar en la Clínica del PC de INACAP, Sede San Pedro de la Paz. '
        'Tu equipo ya fue entregado y nos gustaría conocer tu opinión.\n\n'
        f'Responde esta breve encuesta (toma menos de un minuto):\n{enlace}\n\n'
        'El enlace es personal y solo se puede usar una vez.\n\n'
        'Equipo Clínica del PC INACAP'
    )
    try:
        send_mail('Clínica del PC INACAP: cuéntanos cómo te fue', cuerpo, None, [propietario.correo], fail_silently=False)
        encuesta.estado_envio = 'Enviada'
        encuesta.enviada_en = timezone.now()
        resultado = {'estado': 'Enviada', 'mensaje': f'Encuesta enviada al correo {enmascarar_correo(propietario.correo)}.'}
    except Exception:
        registro.exception('No se pudo enviar la encuesta de satisfacción')
        encuesta.estado_envio = 'Error'
        resultado = {'estado': 'Error', 'mensaje': 'No se pudo enviar el correo de la encuesta.'}
    encuesta.save()
    if settings.DEBUG:
        resultado['enlace'] = enlace   # solo en modo desarrollo: permite abrir la encuesta en la demostración
    return resultado


def obtener_catalogo_para_servicios(servicios, clinica):
    """Junta los checklists de todos los servicios de la orden (sin repetir códigos)."""
    items, codigos = [], set()
    for servicio in servicios:
        for codigo, descripcion in obtener_catalogo_checklist(servicio, clinica):
            if codigo not in codigos:
                codigos.add(codigo)
                items.append((codigo, descripcion))
    return items


def sincronizar_checklist(orden):
    """
    Ajusta el checklist de una orden cuando cambian sus servicios:
    agrega los ítems que faltan y quita los que quedaron PENDIENTES y ya no corresponden.
    Los ítems ya revisados (OK, FALLA, N/A) nunca se borran.
    """
    catalogo = obtener_catalogo_para_servicios(orden.servicios, orden.clinica)
    codigos = {codigo for codigo, _ in catalogo}
    orden.items_checklist.filter(resultado='PENDIENTE').exclude(codigo_item__in=codigos).delete()
    existentes = set(orden.items_checklist.values_list('codigo_item', flat=True))
    for codigo, descripcion in catalogo:
        if codigo not in existentes:
            ItemChecklist.objects.create(orden=orden, codigo_item=codigo, descripcion=descripcion, resultado='PENDIENTE')


def servicios_desde_datos(datos, por_defecto=None):
    """Lee 'servicios' (lista) o 'tipoServicio' (texto) del JSON recibido."""
    bruto = datos.get('servicios', datos.get('tipoServicio'))
    lista = normalizar_servicios(bruto)
    return lista or (por_defecto if por_defecto is not None else ['Mantención Física'])


def validar_datos_titular(rut, nombre, telefono, email):
    """Valida los datos del titular en el servidor. Devuelve el mensaje de error o None si todo está bien."""
    if not rut or not nombre:
        return 'El RUT y el Nombre del titular son obligatorios.'
    if not validar_rut(rut):
        return 'El RUT no es válido (revise el número y el dígito verificador).'
    if not validar_telefono(telefono):
        return 'El teléfono no tiene un formato válido.'
    if not validar_correo(email):
        return 'El correo electrónico no tiene un formato válido.'
    return None


def dic_orden(orden, usuario):
    """
    Convierte la orden a diccionario JSON aplicando la privacidad por rol (Ley 19.628):
    al técnico se le entrega el RUT enmascarado desde el servidor, no solo oculto en pantalla.
    """
    datos = orden.a_diccionario_completo()
    if usuario and not usuario.puede('datos_personales', 'C'):
        datos['propietario']['rut'] = enmascarar_rut(datos['propietario']['rut'])
    return datos


def leer_json(request):
    """Lee el cuerpo JSON de la petición; si no es un objeto JSON válido, devuelve un diccionario vacío."""
    try:
        datos = json.loads(request.body or b'{}')
    except (ValueError, UnicodeDecodeError):
        return {}
    return datos if isinstance(datos, dict) else {}


def ip_cliente(request):
    return request.META.get('REMOTE_ADDR', 'desconocida')


def limite_excedido(llave, maximo, ventana_segundos):
    """
    Limitador de solicitudes por llave (por ejemplo, por IP). Cuenta esta solicitud y dice si se pasó
    del máximo dentro de la ventana. Usa la caché compartida, así el límite vale entre procesos.
    """
    cache.add(llave, 0, ventana_segundos)
    try:
        return cache.incr(llave) > maximo
    except ValueError:
        cache.set(llave, 1, ventana_segundos)
        return False


def error_interno(contexto):
    """
    Respuesta genérica para errores inesperados (OWASP A05/A09): el detalle técnico queda en la bitácora
    del servidor y no se le muestra al usuario, para no revelar la estructura interna del sistema.
    """
    registro.exception(contexto)
    return JsonResponse({'error': 'Ocurrió un error interno. Intente nuevamente.'}, status=500)


# ==============================================================================
# ENDPOINTS DE AUTENTICACIÓN LOCAL PROPIA
# ==============================================================================

def api_iniciar_sesion(request):
    """
    POST: Valida credenciales contra nuestra tabla local 'Usuario' en SQLite.
    Guarda en request.session el ID y rol del usuario, sin usar django-admin.
    """
    if request.method != 'POST':
        return JsonResponse({'error': 'Método no permitido. Use POST.'}, status=405)

    try:
        datos = leer_json(request)
        nombre_usuario = texto_seguro(datos.get('usuario'), 50)
        clave = texto_seguro(datos.get('clave'), 128)

        # Fuerza bruta (OWASP A07): se bloquea temporalmente tras varios intentos fallidos
        llave_intentos = f'login:{ip_cliente(request)}:{nombre_usuario.lower()}'
        if cache.get(llave_intentos, 0) >= MAX_INTENTOS_LOGIN:
            registro.warning('Login bloqueado por demasiados intentos: usuario=%s ip=%s', nombre_usuario, ip_cliente(request))
            return JsonResponse({
                'error': 'Demasiados intentos fallidos. Espere unos minutos antes de volver a intentar.'
            }, status=429)

        # Buscamos en nuestra tabla propia de usuarios
        usuario = Usuario.objects.filter(nombre_usuario=nombre_usuario, activo=True).first()

        if usuario and usuario.verificar_contrasena(clave):
            cache.delete(llave_intentos)
            # Un perfil dado de baja (o sin ninguna sección permitida) no puede entrar
            url_destino = pagina_de_inicio(usuario) if (usuario.perfil and usuario.perfil.vigente) else None
            if not url_destino:
                registro.warning('Login rechazado por perfil sin acceso: usuario=%s', nombre_usuario)
                return JsonResponse({
                    'error': 'Tu perfil no tiene acceso al sistema (puede estar dado de baja). Consulta al administrador.'
                }, status=403)
            # Se regenera la sesión al autenticar (evita la fijación de sesión)
            request.session.cycle_key()
            # Guardamos los datos directamente en la sesión de Django
            request.session['usuario_id'] = usuario.id
            request.session['usuario_rol'] = usuario.rol
            request.session['usuario_nombre'] = usuario.nombre_completo

            # Destino: la primera sección que permite su perfil (Panel, Recepción, Taller, ...)

            return JsonResponse({
                'mensaje': 'Inicio de sesión exitoso',
                'usuario': usuario.a_diccionario(),
                'url_destino': url_destino
            })
        else:
            cache.set(llave_intentos, cache.get(llave_intentos, 0) + 1, VENTANA_BLOQUEO_SEGUNDOS)
            registro.warning('Login fallido: usuario=%s ip=%s', nombre_usuario, ip_cliente(request))
            # Mensaje único: no revela si el usuario existe o si falló la contraseña
            return JsonResponse({
                'error': 'Usuario o contraseña incorrectos. Por favor verifique.'
            }, status=401)

    except Exception:
        return error_interno('Error en el proceso de login')


def api_cerrar_sesion(request):
    """POST: Limpia la sesión del usuario (solo POST, protegido con token CSRF)."""
    if request.method != 'POST':
        return JsonResponse({'error': 'Use POST'}, status=405)
    request.session.flush()
    return JsonResponse({'mensaje': 'Sesión cerrada correctamente'})


def api_usuario_actual(request):
    """GET: Retorna los datos del usuario conectado en la sesión activa."""
    usuario = obtener_usuario_actual(request)
    if usuario:
        return JsonResponse({
            'autenticado': True,
            'usuario': usuario.a_diccionario()
        })
    return JsonResponse({'autenticado': False, 'usuario': None})


# ==============================================================================
# ENDPOINTS DE PROPIETARIOS Y DISPOSITIVOS
# ==============================================================================

@api_permiso('recepcion:C')
def api_propietarios(request):
    """
    GET y POST para la gestión de propietarios.
    CONTROL DE ACCESO: contiene datos personales de terceros, por eso solo lo usa Recepción.
    """
    if request.method == 'GET':
        rut_buscar = request.GET.get('rut', '').strip()
        if rut_buscar:
            propietarios = Propietario.objects.filter(rut__icontains=rut_buscar)
        else:
            propietarios = Propietario.objects.all().order_by('-fecha_registro')

        return JsonResponse({'propietarios': [p.a_diccionario() for p in propietarios]})

    elif request.method == 'POST':
        try:
            datos = leer_json(request)
            rut = texto_seguro(datos.get('rut'), 20)
            nombre = texto_seguro(datos.get('nombre'), MAX_NOMBRE)
            telefono = texto_seguro(datos.get('telefono'), 30)
            email = texto_seguro(datos.get('email'), 254)
            comuna = texto_seguro(datos.get('comuna') or 'San Pedro de la Paz', MAX_TEXTO_CORTO)
            consentimiento = datos.get('consentimiento') is not False

            error_datos = validar_datos_titular(rut, nombre, telefono, email)
            if error_datos:
                return JsonResponse({'error': error_datos}, status=400)
            rut = formatear_rut(rut)

            propietario, creado = Propietario.objects.update_or_create(
                rut=rut,
                defaults={
                    'nombre_completo': nombre,
                    'telefono': telefono,
                    'correo': email,
                    'comuna': comuna,
                    'consentimiento_datos': consentimiento,
                }
            )

            return JsonResponse({
                'mensaje': 'Propietario registrado con éxito',
                'creado': creado,
                'propietario': propietario.a_diccionario()
            })
        except Exception:
            return error_interno('Error al registrar propietario')

    return JsonResponse({'error': 'Método no soportado'}, status=405)


@api_permiso('recepcion:C')
def api_dispositivos(request):
    """GET: Lista dispositivos en la base de datos (solo Recepción y Administrador)."""
    rut = request.GET.get('rut', '').strip()
    if rut:
        dispositivos = Dispositivo.objects.filter(propietario__rut__icontains=rut)
    else:
        dispositivos = Dispositivo.objects.all().order_by('-id')

    return JsonResponse({'dispositivos': [d.a_diccionario() for d in dispositivos]})


# ==============================================================================
# ENDPOINTS DE ÓRDENES DE SERVICIO
# ==============================================================================

def api_listar_o_crear_ordenes(request):
    """
    GET: Lista órdenes con filtros opcionales (requiere sesión iniciada).
    POST: Crea nueva orden. Es público solo para la pre-inscripción por QR (estado 'Preinscrito');
          el personal autenticado puede registrar otros datos (registro express en recepción).
    """
    usuario = obtener_usuario_actual(request)

    if request.method == 'GET':
        if not usuario:
            return JsonResponse({'error': 'No autenticado. Por favor inicie sesión.'}, status=401)
        filtro_estado = request.GET.get('estado', '').strip()
        filtro_rut = request.GET.get('rut', '').strip()
        filtro_servicio = request.GET.get('servicio', '').strip()

        queryset = OrdenServicio.objects.select_related('clinica', 'dispositivo', 'dispositivo__propietario').filter(
            clinica=clinica_seleccionada(request))

        if filtro_estado:
            queryset = queryset.filter(estado=filtro_estado)
        if filtro_rut:
            queryset = queryset.filter(dispositivo__propietario__rut__icontains=filtro_rut)
        if filtro_servicio:
            queryset = queryset.filter(tipo_servicio__icontains=filtro_servicio)

        queryset = queryset.order_by('-id')
        ordenes = list(queryset)

        # Búsqueda libre por nombre o RUT del titular (ignora mayúsculas y tildes)
        filtro_q = request.GET.get('q', '').strip()
        if filtro_q:
            ordenes = [o for o in ordenes if titular_coincide(o.dispositivo.propietario, filtro_q)]

        # El técnico solo ve los equipos que Recepción le asignó
        ordenes = [o for o in ordenes if not orden_oculta_para_tecnico(usuario, o)]

        return JsonResponse({'ordenes': [dic_orden(orden, usuario) for orden in ordenes]})

    elif request.method == 'POST':
        try:
            with transaction.atomic():
                datos = leer_json(request)

                rut = texto_seguro(datos.get('rut'), 20)
                nombre = texto_seguro(datos.get('nombre'), MAX_NOMBRE)
                telefono = texto_seguro(datos.get('telefono'), 30)
                email = texto_seguro(datos.get('email'), 254)
                comuna = texto_seguro(datos.get('comuna') or 'San Pedro de la Paz', MAX_TEXTO_CORTO)

                error_datos = validar_datos_titular(rut, nombre, telefono, email)
                if error_datos:
                    return JsonResponse({'error': error_datos}, status=400)
                rut = formatear_rut(rut)

                # Consentimiento informado (Ley 19.628): sin aceptación expresa no se registran datos
                if datos.get('consentimiento') is not True:
                    return JsonResponse({'error': 'Debe aceptar el consentimiento informado para continuar.'}, status=400)

                datos_titular = {
                    'nombre_completo': nombre,
                    'telefono': telefono,
                    'correo': email,
                    'comuna': comuna,
                    'consentimiento_datos': True
                }
                if usuario:
                    propietario, _ = Propietario.objects.update_or_create(rut=rut, defaults=datos_titular)
                else:
                    # El público anónimo no puede sobrescribir los datos de un titular ya registrado
                    propietario, _ = Propietario.objects.get_or_create(rut=rut, defaults=datos_titular)

                clinica = Clinica.activa()
                if clinica is None:
                    return JsonResponse({
                        'error': 'Por ahora no hay una Clínica del PC abierta. El administrador debe crear o reabrir la edición del año.'
                    }, status=409)

                # Etiqueta correlativa dentro del año (CLI-PC-<año>-<n>)
                n = OrdenServicio.objects.filter(clinica=clinica).count() + 1
                etiqueta = f"CLI-PC-{clinica.anio}-{n:04d}"
                while Dispositivo.objects.filter(etiqueta_taller=etiqueta).exists():
                    n += 1
                    etiqueta = f"CLI-PC-{clinica.anio}-{n:04d}"

                tipo = datos.get('tipo') if datos.get('tipo') in TIPOS_DISPOSITIVO_VALIDOS else 'Notebook'
                marca = texto_seguro(datos.get('marca') or 'Genérico', MAX_TEXTO_CORTO)
                modelo = texto_seguro(datos.get('modelo') or 'Estándar', MAX_TEXTO_CORTO)
                numero_serie = texto_seguro(datos.get('numeroSerie'), 100)

                dispositivo = Dispositivo.objects.create(
                    propietario=propietario,
                    tipo=tipo,
                    marca=marca,
                    modelo=modelo,
                    numero_serie=numero_serie,
                    etiqueta_taller=etiqueta
                )

                servicios = servicios_desde_datos(datos)
                tipo_servicio = ', '.join(servicios)
                falla = texto_seguro(datos.get('fallaReportada') or 'Mantención preventiva solicitada')
                if usuario and usuario.cumple('preinscripcion:I', 'recepcion:I'):
                    estado_inicial = datos.get('estado') if datos.get('estado') in ESTADOS_VALIDOS else 'Preinscrito'
                    encendido = datos.get('encendidoInicial', None)
                    inspeccion = ''   # la inspección visual previa la registra el técnico en taller
                    tecnico = None
                else:
                    # Público (QR) y otros perfiles: la orden siempre nace "Preinscrito" y sin datos de taller
                    estado_inicial, encendido, inspeccion, tecnico = 'Preinscrito', None, '', None

                orden = OrdenServicio.objects.create(
                    clinica=clinica,
                    dispositivo=dispositivo,
                    etiqueta_taller=etiqueta,
                    estado=estado_inicial,
                    tipo_servicio=tipo_servicio,
                    falla_reportada=falla,
                    encendido_inicial=encendido,
                    detalle_inspeccion_previa=inspeccion,
                    tecnico_asignado=tecnico
                )

                items_plantilla = obtener_catalogo_para_servicios(servicios, clinica)
                for codigo, descripcion in items_plantilla:
                    ItemChecklist.objects.create(
                        orden=orden,
                        codigo_item=codigo,
                        descripcion=descripcion,
                        resultado='PENDIENTE'
                    )

                return JsonResponse({
                    'mensaje': 'Orden creada exitosamente',
                    'orden': dic_orden(orden, usuario)
                }, status=201)

        except Exception:
            return error_interno('Error al registrar la orden')

    return JsonResponse({'error': 'Método no soportado'}, status=405)


@api_permiso()
def api_detalle_orden(request, orden_id):
    """GET o PUT/POST: Consulta o actualiza campos de la orden (solo personal autenticado)."""
    try:
        orden = OrdenServicio.objects.select_related('dispositivo', 'dispositivo__propietario').get(id=orden_id)
    except OrdenServicio.DoesNotExist:
        return JsonResponse({'error': f'No existe una orden con ID {orden_id}'}, status=404)

    usuario = obtener_usuario_actual(request)
    if orden_de_edicion_anterior_oculta(usuario, orden):
        return JsonResponse({'error': 'Las fichas de ediciones anteriores solo las ve quien tiene permiso sobre las clínicas por año.'}, status=403)
    if orden_oculta_para_tecnico(usuario, orden):
        return respuesta_orden_ajena()

    if request.method == 'GET':
        return JsonResponse({'orden': dic_orden(orden, usuario)})

    elif request.method in ['PUT', 'POST']:
        if not usuario.cumple(*PERMISOS_ESCRITURA_ORDEN):
            return JsonResponse({'error': 'Tu perfil solo permite consultar las fichas.'}, status=403)
        if not orden.clinica.abierta:
            return respuesta_clinica_cerrada(orden)
        try:
            datos = leer_json(request)
            es_tecnico_o_admin = usuario.puede('taller', 'M')
            # Solo se aceptan estados que existen en el flujo
            if 'estado' in datos and datos['estado'] not in ESTADOS_VALIDOS:
                return JsonResponse({'error': 'Estado de orden no válido.'}, status=400)
            # El cierre (entregado) solo se registra desde Retiro y Cierre, porque ahí se envía la encuesta
            if datos.get('estado') == 'Entregado Conforme':
                return JsonResponse({'error': 'El cierre del equipo se registra desde Retiro y Cierre.'}, status=400)
            if datos.get('estado') == 'Listo para Entrega':
                return JsonResponse({'error': 'Use "Marcar listo para entrega": exige el checklist completo.'}, status=400)
            # Una orden solo se recepciona una vez: debe venir desde "Preinscrito"
            if datos.get('estado') == 'Recepcionado' and orden.estado != 'Preinscrito':
                return JsonResponse({
                    'error': f'Esta orden ya fue recepcionada (estado actual: {orden.estado}).'
                }, status=409)

            # Técnico asignado: lo asigna Recepción al recepcionar y puede cambiarlo hasta que el equipo entre a taller
            tecnico_final = orden.tecnico_asignado
            if 'tecnicoAsignado' in datos and usuario.cumple('recepcion:M', 'equipos_todos:M'):
                nombre_tecnico = texto_seguro(datos['tecnicoAsignado'], 120)
                if nombre_tecnico and not tecnico_existe(nombre_tecnico):
                    return JsonResponse({'error': 'El técnico indicado no existe o no está activo.'}, status=400)
                if not usuario.puede('equipos_todos', 'M') and orden.estado not in ('Preinscrito', 'Recepcionado'):
                    return JsonResponse({
                        'error': 'El equipo ya está en taller: solo un perfil que modifica equipos de todos los técnicos puede cambiar su técnico.'
                    }, status=409)
                tecnico_final = nombre_tecnico or None
            if datos.get('estado') == 'Recepcionado' and not tecnico_final:
                return JsonResponse({'error': 'Debe asignar un técnico para recepcionar el equipo.'}, status=400)
            orden.tecnico_asignado = tecnico_final

            if 'estado' in datos:
                orden.estado = datos['estado']
            if 'encendidoInicial' in datos and (datos['encendidoInicial'] is None or isinstance(datos['encendidoInicial'], bool)):
                orden.encendido_inicial = datos['encendidoInicial']
            # Inspección visual previa: la registra el técnico en taller (Recepción ya no la hace)
            if 'detalleInspeccionPrevia' in datos and es_tecnico_o_admin:
                orden.detalle_inspeccion_previa = texto_seguro(datos['detalleInspeccionPrevia'])

            # Servicios: el cliente los elige al pre-inscribirse y el técnico los confirma junto a él en taller
            checklist_cambia = False
            if ('servicios' in datos or 'tipoServicio' in datos) and es_tecnico_o_admin:
                nuevos = servicios_desde_datos(datos, por_defecto=orden.servicios)
                checklist_cambia = nuevos != orden.servicios
                orden.tipo_servicio = ', '.join(nuevos)
            if 'serviciosConfirmados' in datos and es_tecnico_o_admin:
                confirmados = datos['serviciosConfirmados'] is True
                checklist_cambia = checklist_cambia or (confirmados and not orden.servicios_confirmados)
                orden.servicios_confirmados = confirmados

            # Toma de síntomas y sugerencias: las registra el técnico
            if 'sintomas' in datos and es_tecnico_o_admin:
                orden.sintomas = normalizar_sintomas(datos['sintomas'])
            if 'sintomasDetalle' in datos and es_tecnico_o_admin:
                orden.sintomas_detalle = texto_seguro(datos['sintomasDetalle'])
            if 'sugerencias' in datos and es_tecnico_o_admin:
                orden.sugerencias = texto_seguro(datos['sugerencias'])

            if 'fallaReportada' in datos:
                orden.falla_reportada = texto_seguro(datos['fallaReportada'])
            if 'llamadaRealizada' in datos:
                orden.llamada_realizada = datos['llamadaRealizada'] is True

            # El número de serie lo registra el técnico en taller
            dispositivo = orden.dispositivo
            if 'numeroSerie' in datos:
                dispositivo.numero_serie = texto_seguro(datos['numeroSerie'], 100)
                dispositivo.save()

            orden.save()
            if checklist_cambia:
                sincronizar_checklist(orden)
            return JsonResponse({
                'mensaje': 'Orden actualizada correctamente',
                'orden': dic_orden(orden, usuario)
            })
        except Exception:
            return error_interno('Error al actualizar orden')

    return JsonResponse({'error': 'Método no soportado'}, status=405)


@api_permiso(*PERMISOS_ESCRITURA_ORDEN)
def api_cambiar_estado_orden(request, orden_id):
    """POST: Cambia el estado de una orden en el flujo operativo."""
    if request.method != 'POST':
        return JsonResponse({'error': 'Use POST'}, status=405)

    try:
        orden = OrdenServicio.objects.get(id=orden_id)
        usuario = obtener_usuario_actual(request)
        if orden_oculta_para_tecnico(usuario, orden):
            return respuesta_orden_ajena()
        if not orden.clinica.abierta:
            return respuesta_clinica_cerrada(orden)
        datos = leer_json(request)
        nuevo_estado = datos.get('estado')

        if not nuevo_estado:
            return JsonResponse({'error': 'Debe especificar el nuevo estado'}, status=400)
        if nuevo_estado not in ESTADOS_VALIDOS:
            return JsonResponse({'error': 'Estado de orden no válido.'}, status=400)
        if nuevo_estado == 'Entregado Conforme':
            return JsonResponse({'error': 'El cierre del equipo se registra desde Retiro y Cierre.'}, status=400)
        if nuevo_estado == 'Listo para Entrega':
            return JsonResponse({'error': 'Use "Marcar listo para entrega": exige el checklist completo.'}, status=400)

        orden.estado = nuevo_estado

        if 'tecnicoAsignado' in datos:
            orden.tecnico_asignado = texto_seguro(datos['tecnicoAsignado'], 120) or None
        # Si lo hace un técnico, el equipo queda siempre a su nombre (no se puede asignar a otro)
        if usuario and not usuario.puede('equipos_todos', 'C'):
            orden.tecnico_asignado = usuario.nombre_completo

        orden.save()

        registro.info('Cambio de estado: orden=%s nuevo_estado=%s por=%s', orden.id, nuevo_estado, usuario)
        return JsonResponse({
            'mensaje': f'Estado cambiado a "{nuevo_estado}"',
            'orden': dic_orden(orden, usuario)
        })
    except OrdenServicio.DoesNotExist:
        return JsonResponse({'error': 'Orden no encontrada'}, status=404)
    except Exception:
        return error_interno('Error al cambiar el estado de la orden')


@api_permiso('taller:M')
def api_actualizar_checklist(request, orden_id):
    """POST: Actualiza el resultado de un ítem de checklist."""
    if request.method != 'POST':
        return JsonResponse({'error': 'Use POST'}, status=405)

    usuario = obtener_usuario_actual(request)

    try:
        orden = OrdenServicio.objects.get(id=orden_id)
        if orden_oculta_para_tecnico(usuario, orden):
            return respuesta_orden_ajena()
        if not orden.clinica.abierta:
            return respuesta_clinica_cerrada(orden)
        datos = leer_json(request)
        codigo = texto_seguro(datos.get('codigo'), 20)
        resultado = datos.get('resultado', 'OK')
        descripcion = texto_seguro(datos.get('desc'), 250)
        motivo = texto_seguro(datos.get('motivo'))

        if not codigo:
            return JsonResponse({'error': 'El código del checklist es obligatorio'}, status=400)
        if resultado not in ('PENDIENTE', 'OK', 'FALLA', 'NO_APLICA'):
            return JsonResponse({'error': 'Resultado de checklist no válido'}, status=400)
        # Si un punto de control falla hay que explicar por qué
        if resultado == 'FALLA' and not motivo:
            return JsonResponse({'error': 'Debe indicar por qué falló este punto de control.'}, status=400)

        item, _ = ItemChecklist.objects.update_or_create(
            orden=orden,
            codigo_item=codigo,
            defaults={
                'resultado': resultado,
                'descripcion': descripcion if descripcion else f'Control {codigo}',
                'motivo_falla': motivo if resultado == 'FALLA' else ''
            }
        )

        return JsonResponse({
            'mensaje': 'Checklist actualizado',
            'item': {'codigo': item.codigo_item, 'resultado': item.resultado, 'motivo': item.motivo_falla}
        })
    except OrdenServicio.DoesNotExist:
        return JsonResponse({'error': 'Orden no encontrada'}, status=404)
    except Exception:
        return error_interno('Error al actualizar el checklist')


@api_permiso('bitacora:I')
def api_agregar_observacion(request, orden_id):
    """POST: Registra anotación en la bitácora técnica de la orden."""
    if request.method != 'POST':
        return JsonResponse({'error': 'Use POST'}, status=405)

    try:
        orden = OrdenServicio.objects.get(id=orden_id)
        if orden_oculta_para_tecnico(obtener_usuario_actual(request), orden):
            return respuesta_orden_ajena()
        if not orden.clinica.abierta:
            return respuesta_clinica_cerrada(orden)
        datos = leer_json(request)
        texto = texto_seguro(datos.get('texto'))
        hallazgo_legal = datos.get('hallazgoLegal') is True
        # El autor sale de la sesión (no del navegador) para que la bitácora no se pueda suplantar
        autor = obtener_usuario_actual(request).nombre_completo
        criticidad = datos.get('criticidad') if datos.get('criticidad') in CRITICIDADES_VALIDAS else 'Baja'

        if not texto:
            return JsonResponse({'error': 'El texto de la observación no puede estar vacío'}, status=400)

        if hallazgo_legal:
            # Protocolo ante contenido ilegal: no se copia el contenido, se alerta al docente y se detiene el trabajo
            texto = f'[HALLAZGO LEGAL] {texto}'
            criticidad = 'Alta'
            orden.estado = 'Pausado'
            orden.save()
            registro.warning('Hallazgo legal reportado: orden=%s por=%s', orden.id, obtener_usuario_actual(request))

        obs = ObservacionOrden.objects.create(
            orden=orden,
            autor=autor,
            criticidad=criticidad,
            texto=texto
        )

        return JsonResponse({
            'mensaje': 'Observación guardada con éxito',
            'observacion': {
                'id': obs.id,
                'autor': obs.autor,
                'criticidad': obs.criticidad,
                'texto': obs.texto,
                'fecha': obs.fecha_registro.strftime('%Y-%m-%d %H:%M')
            }
        })
    except OrdenServicio.DoesNotExist:
        return JsonResponse({'error': 'Orden no encontrada'}, status=404)
    except Exception:
        return error_interno('Error al guardar la observación')


@api_permiso('taller:M')
def api_marcar_listo(request, orden_id):
    """
    POST: El técnico marca el equipo como "Listo para Entrega" al terminar su trabajo.
    Ya no hay un visto bueno previo del docente: el visto bueno es la prueba conjunta con el cliente al entregar.
    Para marcarlo listo, el técnico debe haber registrado la inspección visual previa, confirmado los servicios con el cliente y completado el checklist.
    """
    if request.method != 'POST':
        return JsonResponse({'error': 'Use POST'}, status=405)

    usuario = obtener_usuario_actual(request)

    try:
        orden = OrdenServicio.objects.get(id=orden_id)
        if orden_oculta_para_tecnico(usuario, orden):
            return respuesta_orden_ajena()
        if not orden.clinica.abierta:
            return respuesta_clinica_cerrada(orden)
        if orden.estado != 'En Taller':
            return JsonResponse({'error': 'El equipo debe estar "En Taller" para marcarlo listo para entrega.'}, status=409)
        if not (orden.detalle_inspeccion_previa or '').strip():
            return JsonResponse({'error': 'Registra la inspección visual previa del equipo antes de marcarlo como listo.'}, status=400)
        if not orden.servicios_confirmados:
            return JsonResponse({'error': 'Confirma los servicios con el cliente antes de marcar el equipo como listo.'}, status=400)

        items = orden.items_checklist
        if items.count() == 0:
            return JsonResponse({'error': 'El equipo no tiene checklist: confirma los servicios para generarlo.'}, status=400)
        pendientes = items.filter(resultado='PENDIENTE').count()
        if pendientes:
            return JsonResponse({
                'error': f'Completa el checklist antes de marcar el equipo como listo: faltan {pendientes} ítem(s) por revisar.'
            }, status=400)

        orden.estado = 'Listo para Entrega'
        orden.save()
        ObservacionOrden.objects.create(
            orden=orden, autor=usuario.nombre_completo, criticidad='Baja',
            texto='[LISTO PARA ENTREGA]: trabajo técnico finalizado y checklist completo.'
        )
        registro.info('Equipo marcado listo para entrega: orden=%s por=%s', orden.id, usuario)
        return JsonResponse({'mensaje': 'Equipo listo para entrega.', 'orden': dic_orden(orden, usuario)})
    except OrdenServicio.DoesNotExist:
        return JsonResponse({'error': 'Orden no encontrada'}, status=404)
    except Exception:
        return error_interno('Error al marcar el equipo como listo para entrega')


@api_permiso('entrega:M')
def api_guardar_entrega(request, orden_id):
    """
    POST: El técnico entrega el equipo y cierra la ficha (estado "Entregado Conforme").
    La prueba conjunta con el cliente es el visto bueno final del equipo.
    Al cerrar, se envía al correo del cliente una encuesta de satisfacción (una sola por cliente).
    CONTROL DE ACCESO: el técnico dueño del equipo y el Administrador.
    """
    if request.method != 'POST':
        return JsonResponse({'error': 'Use POST'}, status=405)

    usuario = obtener_usuario_actual(request)

    try:
        orden = OrdenServicio.objects.select_related('dispositivo', 'dispositivo__propietario').get(id=orden_id)
        if orden_oculta_para_tecnico(usuario, orden):
            return respuesta_orden_ajena()
        if not orden.clinica.abierta:
            return respuesta_clinica_cerrada(orden)
        if orden.estado != 'Listo para Entrega':
            return JsonResponse({'error': 'El equipo solo se entrega cuando está marcado como listo para entrega.'}, status=409)

        datos = leer_json(request)
        if datos.get('pruebaOk') is not True:
            return JsonResponse({'error': 'Debe confirmar la prueba de funcionamiento junto al cliente.'}, status=400)

        retirado_tercero = datos.get('retiradoPorTercero') is True
        nombre_tercero = texto_seguro(datos.get('nombreTercero'), MAX_NOMBRE)
        rut_tercero = texto_seguro(datos.get('rutTercero'), 20)
        if retirado_tercero:
            if not nombre_tercero or not validar_rut(rut_tercero):
                return JsonResponse({
                    'error': 'Si retira un tercero debe indicar su nombre y un RUT válido.'
                }, status=400)
            rut_tercero = formatear_rut(rut_tercero)
        else:
            nombre_tercero, rut_tercero = '', ''

        orden.retirado_por_tercero = retirado_tercero
        orden.nombre_tercero = nombre_tercero
        orden.rut_tercero = rut_tercero
        orden.estado = 'Entregado Conforme'
        orden.prueba_conjunta_en = timezone.now()
        orden.fecha_cierre = orden.prueba_conjunta_en
        orden.save()

        resultado_encuesta = gestionar_encuesta_al_cerrar(orden, request)
        registro.info('Entrega registrada: orden=%s por=%s tercero=%s encuesta=%s',
                      orden.id, usuario, retirado_tercero, resultado_encuesta['estado'])
        return JsonResponse({
            'mensaje': 'Ficha cerrada: equipo entregado.',
            'orden': dic_orden(orden, usuario),
            'encuesta': resultado_encuesta
        })
    except OrdenServicio.DoesNotExist:
        return JsonResponse({'error': 'Orden no encontrada'}, status=404)
    except Exception:
        return error_interno('Error al registrar la entrega')


@api_permiso('recepcion:C', 'equipos_todos:M')
def api_listar_tecnicos(request):
    """GET: Técnicos activos, para que Recepción asigne el equipo a uno de ellos."""
    tecnicos = tecnicos_asignables().order_by('nombre_completo')
    return JsonResponse({'tecnicos': [{'nombre': t.nombre_completo} for t in tecnicos]})


def api_encuesta_publica(request, token):
    """
    Encuesta de satisfacción del cliente, a la que llega desde el enlace de su correo (sin iniciar sesión).
    GET: datos mínimos para mostrar la encuesta. POST: guarda la respuesta (una sola vez por cliente).
    """
    # Endpoint sin sesión: se limita por IP para frenar el abuso y los intentos de adivinar enlaces
    if limite_excedido(f'encuesta:{ip_cliente(request)}', MAX_SOLICITUDES_ENCUESTA, VENTANA_ENCUESTA_SEGUNDOS):
        registro.warning('Encuesta: demasiadas solicitudes ip=%s', ip_cliente(request))
        return JsonResponse({'error': 'Demasiadas solicitudes. Espere unos minutos.'}, status=429)
    try:
        encuesta = EncuestaCliente.objects.select_related('propietario').get(token=token)
    except EncuestaCliente.DoesNotExist:
        return JsonResponse({'error': 'El enlace de la encuesta no es válido.'}, status=404)

    if request.method == 'GET':
        equipos = OrdenServicio.objects.filter(dispositivo__propietario=encuesta.propietario, clinica=encuesta.clinica, estado='Entregado Conforme')
        nombre = encuesta.propietario.nombre_completo
        return JsonResponse({
            'nombre': nombre.split()[0] if nombre else '',
            'respondida': encuesta.respondida_en is not None,
            'equipos': [f'{o.dispositivo.tipo} {o.dispositivo.marca} {o.dispositivo.modelo}'.strip() for o in equipos],
        })

    if request.method == 'POST':
        if encuesta.respondida_en is not None:
            return JsonResponse({'error': 'Esta encuesta ya fue respondida. ¡Gracias!'}, status=409)
        datos = leer_json(request)
        try:
            nota = int(datos.get('nota'))
        except (TypeError, ValueError):
            nota = 0
        if not 1 <= nota <= 5:
            return JsonResponse({'error': 'La nota de satisfacción debe estar entre 1 y 5.'}, status=400)
        encuesta.nota = nota
        encuesta.comentario = texto_seguro(datos.get('comentario'))
        encuesta.respondida_en = timezone.now()
        encuesta.save()
        registro.info('Encuesta respondida: propietario=%s nota=%s', encuesta.propietario_id, nota)
        return JsonResponse({'mensaje': '¡Gracias por responder nuestra encuesta!'})

    return JsonResponse({'error': 'Método no soportado'}, status=405)


# ==============================================================================
# ENDPOINT DE MÉTRICAS Y ESTADÍSTICAS
# ==============================================================================

@api_permiso('panel:C', 'metricas:C')
def api_obtener_metricas(request):
    """GET: Retorna contadores de la edición anual que se está viendo."""
    clinica = clinica_seleccionada(request)
    base = OrdenServicio.objects.filter(clinica=clinica)
    total = base.count()
    preinscritos = base.filter(estado='Preinscrito').count()
    recepcionados = base.filter(estado='Recepcionado').count()
    en_taller = base.filter(estado__in=['En Taller', 'Pausado']).count()
    listos = base.filter(estado='Listo para Entrega').count()
    entregados = base.filter(estado='Entregado Conforme').count()
    custodia = base.filter(estado='En Custodia').count()

    # Promedio de satisfacción: encuestas respondidas por los clientes (y evaluaciones antiguas) de esta edición
    notas = list(EvaluacionSatisfaccion.objects.filter(orden__clinica=clinica).values_list('nota', flat=True))
    notas += list(EncuestaCliente.objects.filter(clinica=clinica, respondida_en__isnull=False).values_list('nota', flat=True))
    promedio_satisfaccion = round(sum(notas) / len(notas), 1) if notas else 5.0

    servicios = {
        # Una orden con varios servicios cuenta una vez en cada uno
        'Mantención Física': base.filter(tipo_servicio__icontains='Mantención Física').count(),
        'Mantención Lógica': base.filter(tipo_servicio__icontains='Mantención Lógica').count(),
        'Formateo': base.filter(tipo_servicio__icontains='Formateo').count(),
    }

    return JsonResponse({
        'clinica': {'id': clinica.id, 'anio': clinica.anio, 'nombre': clinica.nombre} if clinica else None,
        'total': total,
        'preinscrito': preinscritos,
        'recepcionado': recepcionados,
        'enTaller': en_taller,
        'listo': listos,
        'entregado': entregados,
        'custodia': custodia,
        'promedioSatisfaccion': promedio_satisfaccion,
        'servicios': servicios
    })


# ==============================================================================
# EDICIONES ANUALES (selector de año para todo el personal)
# ==============================================================================

@api_permiso()
def api_listar_clinicas(request):
    """GET: Ediciones anuales existentes y cuál está viendo el usuario."""
    seleccionada = clinica_seleccionada(request)
    if puede_ver_ediciones_anteriores(obtener_usuario_actual(request)):
        ediciones = list(Clinica.objects.all())
    else:
        ediciones = [seleccionada] if seleccionada else []   # sin permiso, solo la edición vigente
    return JsonResponse({'clinicas': [{
        'id': c.id, 'anio': c.anio, 'nombre': c.nombre, 'estado': c.estado,
        'seleccionada': bool(seleccionada and seleccionada.id == c.id),
    } for c in ediciones]})


@api_permiso()
def api_seleccionar_clinica(request):
    """POST: El usuario elige qué año quiere ver (se guarda en su sesión)."""
    if request.method != 'POST':
        return JsonResponse({'error': 'Use POST'}, status=405)
    clinica = Clinica.objects.filter(pk=leer_json(request).get('id')).first() if str(leer_json(request).get('id', '')).isdigit() else None
    if clinica is None:
        return JsonResponse({'error': 'La edición indicada no existe.'}, status=404)
    vigente = edicion_vigente()
    if not puede_ver_ediciones_anteriores(obtener_usuario_actual(request)) and (vigente is None or clinica.id != vigente.id):
        return JsonResponse({'error': 'Tu perfil solo puede ver la edición vigente.'}, status=403)
    request.session['clinica_id'] = clinica.id
    return JsonResponse({'mensaje': f'Viendo la {clinica.nombre}.', 'clinica': {'id': clinica.id, 'anio': clinica.anio, 'estado': clinica.estado}})


# ==============================================================================
# ENDPOINT PARA RESTAURAR / POBLAR DATOS DE DEMOSTRACIÓN (Semilla Local)
# ==============================================================================

def sembrar_datos_demo():
    """
    Carga los datos de demostración en nuestra propia base de datos SQLite.
    Crea usuarios propios en la tabla Usuario y órdenes de prueba.
    Devuelve (ok, mensaje). La usan el comando 'poblar_datos' y el endpoint de administración.
    """
    try:
        with transaction.atomic():
            # 1. Creamos los usuarios propios de la Clínica en nuestra tabla Usuario
            usuarios_demo = [
                ('admin', 'admin123', 'admin', 'Administrador General', 'admin@inacap.cl'),
                ('docente', 'docente123', 'docente', 'Pablo Pesce Sánchez', 'ppesce@inacap.cl'),
                ('tecnico1', 'tecnico123', 'tecnico', 'Matías Garrido', 'mgarrido@alumnos.inacap.cl'),
                ('tecnico2', 'tecnico123', 'tecnico', 'Fernanda López', 'flopez@alumnos.inacap.cl'),
                ('recepcion', 'recepcion123', 'recepcion', 'Camila Contreras', 'ccontreras@inacap.cl'),
            ]

            for user_name, pass_word, rol, nom, email in usuarios_demo:
                u, _ = Usuario.objects.get_or_create(
                    nombre_usuario=user_name,
                    defaults={'nombre_completo': nom, 'correo': email, 'rol': rol}
                )
                u.fijar_contrasena(pass_word)
                u.nombre_completo = nom
                u.rol = rol
                u.perfil = Perfil.del_sistema(rol)
                u.save()

            # 2. Limpiamos datos previos de demostración
            EncuestaCliente.objects.all().delete()
            EvaluacionSatisfaccion.objects.all().delete()
            VistoBuenoDocente.objects.all().delete()
            ObservacionOrden.objects.all().delete()
            ItemChecklist.objects.all().delete()
            OrdenServicio.objects.all().delete()
            Dispositivo.objects.all().delete()
            Propietario.objects.all().delete()
            Clinica.objects.all().delete()

            # Edición del año en curso (activa) y la del año anterior (cerrada, para mostrar el historial)
            anio = timezone.localtime().year
            clinica = Clinica.objects.create(anio=anio, nombre=f'Clínica del PC {anio}', estado='Activa')
            clinica_previa = Clinica.objects.create(anio=anio - 1, nombre=f'Clínica del PC {anio - 1}', estado='Cerrada', cerrada_en=timezone.now())

            # 3. Propietarios
            p1 = Propietario.objects.create(
                rut="18.452.910-6",
                nombre_completo="Carlos Vega Morales",
                telefono="+56 9 8452 1190",
                correo="carlos.vega@gmail.com",
                comuna="San Pedro de la Paz"
            )
            p2 = Propietario.objects.create(
                rut="12.784.331-7",
                nombre_completo="María Elena Fuentes",
                telefono="+56 9 7781 4420",
                correo="m.fuentes@inacap.cl",
                comuna="Concepción"
            )
            p3 = Propietario.objects.create(
                rut="20.119.458-K",
                nombre_completo="Rodrigo Parra Alarcón",
                telefono="+56 9 6321 0098",
                correo="rodrigo.parra20@inacapmail.cl",
                comuna="Coronel"
            )

            # 4. Dispositivos
            d1 = Dispositivo.objects.create(
                propietario=p1,
                tipo="Notebook",
                marca="Lenovo",
                modelo="IdeaPad 3 15ITL6",
                numero_serie="PF29XKL9",
                etiqueta_taller=f"CLI-PC-{anio}-0001"
            )
            d2 = Dispositivo.objects.create(
                propietario=p1,
                tipo="Notebook",
                marca="HP",
                modelo="Pavilion x360",
                numero_serie="CND918491J",
                etiqueta_taller=f"CLI-PC-{anio}-0002"
            )
            d3 = Dispositivo.objects.create(
                propietario=p2,
                tipo="All-in-One",
                marca="HP",
                modelo="24-df0014la",
                numero_serie="8CC0210MQP",
                etiqueta_taller=f"CLI-PC-{anio}-0003"
            )
            d4 = Dispositivo.objects.create(
                propietario=p3,
                tipo="Notebook",
                marca="Asus",
                modelo="TUF Gaming FX505",
                numero_serie="L4NRCX0184",
                etiqueta_taller=f"CLI-PC-{anio}-0004"
            )

            # 5. Órdenes con estados
            o1 = OrdenServicio.objects.create(
                clinica=clinica,
                dispositivo=d1,
                etiqueta_taller=d1.etiqueta_taller,
                estado="En Taller",
                tecnico_asignado="Matías Garrido",
                servicios_confirmados=True,
                sintomas=["Se calienta en exceso", "Ruidos o ventilador fuerte"],
                sintomas_detalle="El ventilador suena fuerte desde hace semanas y se apaga al jugar.",
                tipo_servicio="Mantención Física",
                falla_reportada="Calienta en exceso y ventilador suena fuerte",
                encendido_inicial=True,
                detalle_inspeccion_previa="Carcasa con rayones leves en tapa. Enciende normalmente a Windows."
            )
            for cod, desc in CATALOGO_CHECKLISTS['Mantención Física']:
                res = 'OK' if cod in ['F-01', 'F-02'] else 'PENDIENTE'
                ItemChecklist.objects.create(orden=o1, codigo_item=cod, descripcion=desc, resultado=res)
            ObservacionOrden.objects.create(
                orden=o1,
                autor="Matías Garrido",
                criticidad="Media",
                texto="Pasta térmica de fábrica totalmente cristalizada. Requiere limpieza con alcohol isopropílico."
            )

            o2 = OrdenServicio.objects.create(
                clinica=clinica,
                dispositivo=d2,
                etiqueta_taller=d2.etiqueta_taller,
                estado="Preinscrito",
                tipo_servicio="Mantención Lógica",
                falla_reportada="Sistema lento y mucha publicidad emergente"
            )
            for cod, desc in CATALOGO_CHECKLISTS['Mantención Lógica']:
                ItemChecklist.objects.create(orden=o2, codigo_item=cod, descripcion=desc, resultado='PENDIENTE')

            o3 = OrdenServicio.objects.create(
                clinica=clinica,
                dispositivo=d3,
                etiqueta_taller=d3.etiqueta_taller,
                estado="Listo para Entrega",
                tecnico_asignado="Fernanda López",
                servicios_confirmados=True,
                sugerencias="Se recomienda ampliar la memoria RAM a 8 GB y mantener el antivirus activo.",
                tipo_servicio="Mantención Lógica",
                falla_reportada="Programas no abren y Windows desactualizado",
                encendido_inicial=True,
                detalle_inspeccion_previa="Pantalla sin rayas, equipo enciende correctamente.",
                llamada_realizada=True
            )
            for cod, desc in CATALOGO_CHECKLISTS['Mantención Lógica']:
                ItemChecklist.objects.create(orden=o3, codigo_item=cod, descripcion=desc, resultado='OK')
            ObservacionOrden.objects.create(
                orden=o3,
                autor="Fernanda López",
                criticidad="Baja",
                texto="Se eliminaron 14 GB de temporales y se desinstalaron 3 programas no deseados."
            )
            VistoBuenoDocente.objects.create(
                orden=o3,
                docente_nombre="Pablo Pesce Sánchez",
                comentario="Equipo verificado en banco de prueba. Rendimiento óptimo comprobado."
            )

            o4 = OrdenServicio.objects.create(
                clinica=clinica,
                dispositivo=d4,
                etiqueta_taller=d4.etiqueta_taller,
                estado="Entregado Conforme",
                tecnico_asignado="Ignacio Soto",
                servicios_confirmados=True,
                tipo_servicio="Formateo",
                falla_reportada="Pantallazos azules tras actualización fallida",
                encendido_inicial=True,
                detalle_inspeccion_previa="Notebook con bisagra derecha suelta. Enciende hasta BIOS.",
                fecha_cierre=timezone.now(),
                llamada_realizada=True
            )
            for cod, desc in CATALOGO_CHECKLISTS['Formateo']:
                ItemChecklist.objects.create(orden=o4, codigo_item=cod, descripcion=desc, resultado='OK')
            ObservacionOrden.objects.create(
                orden=o4,
                autor="Ignacio Soto",
                criticidad="Baja",
                texto="Instalación de SO limpia completada sin incidencias."
            )
            VistoBuenoDocente.objects.create(
                orden=o4,
                docente_nombre="Pablo Pesce Sánchez",
                comentario="Certificado conforme."
            )
            EvaluacionSatisfaccion.objects.create(
                orden=o4,
                nota=5,
                comentario="Excelente servicio de los estudiantes, quedó impecable y muy rápido."
            )

            d5 = Dispositivo.objects.create(
                propietario=p2,
                tipo="Notebook",
                marca="Dell",
                modelo="Inspiron 15",
                etiqueta_taller=f"CLI-PC-{anio}-0005"
            )
            o5 = OrdenServicio.objects.create(
                clinica=clinica,
                dispositivo=d5,
                etiqueta_taller=d5.etiqueta_taller,
                estado="Recepcionado",
                tecnico_asignado="Matías Garrido",
                tipo_servicio="Mantención Lógica",
                falla_reportada="Se queda pegado al iniciar Windows y tiene muchos programas abiertos",
                detalle_inspeccion_previa=""   # recién recepcionado: la inspección la hará el técnico en taller
            )
            for cod, desc in CATALOGO_CHECKLISTS['Mantención Lógica']:
                ItemChecklist.objects.create(orden=o5, codigo_item=cod, descripcion=desc, resultado='PENDIENTE')

            # Edición anterior (cerrada): dos equipos entregados, con su encuesta respondida
            for n, (rut, nombre, correo, tec, marca, modelo, serv) in enumerate([
                ("11.111.111-1", "Sofía Rojas Díaz", "sofia.rojas@correo.cl", "Matías Garrido", "Acer", "Aspire 5", "Mantención Física"),
                ("22.222.222-2", "Luis Herrera Soto", "luis.herrera@correo.cl", "Fernanda López", "Dell", "Vostro 3510", "Formateo"),
            ], start=1):
                cliente = Propietario.objects.create(rut=rut, nombre_completo=nombre, telefono="+56 9 5000 000" + str(n), correo=correo, comuna="Concepción")
                disp = Dispositivo.objects.create(propietario=cliente, tipo="Notebook", marca=marca, modelo=modelo, numero_serie=f"PREV{n}0001", etiqueta_taller=f"CLI-PC-{anio - 1}-{n:04d}")
                # Fechas del año anterior (el equipo ingresó dos días antes de entregarse)
                fecha = timezone.make_aware(datetime(anio - 1, 11, 11 + n, 15, 30))
                prev = OrdenServicio.objects.create(
                    clinica=clinica_previa, dispositivo=disp, etiqueta_taller=disp.etiqueta_taller, estado="Entregado Conforme",
                    tecnico_asignado=tec, tipo_servicio=serv, servicios_confirmados=True, falla_reportada="Mantención solicitada en la edición anterior",
                    encendido_inicial=True, fecha_cierre=fecha, prueba_conjunta_en=fecha, llamada_realizada=True)
                OrdenServicio.objects.filter(pk=prev.pk).update(fecha_ingreso=fecha - timedelta(days=2))
                for cod, desc in CATALOGO_CHECKLISTS[serv]:
                    ItemChecklist.objects.create(orden=prev, codigo_item=cod, descripcion=desc, resultado='OK')
                encuesta = EncuestaCliente.objects.create(propietario=cliente, clinica=clinica_previa, token=f"demo-previa-{n}",
                                               estado_envio='Enviada', nota=5 if n == 1 else 4, enviada_en=fecha,
                                               comentario="Muy buena atención.", respondida_en=fecha + timedelta(days=1))
                EncuestaCliente.objects.filter(pk=encuesta.pk).update(creada_en=fecha)
            Clinica.objects.filter(pk=clinica_previa.pk).update(
                creada_en=timezone.make_aware(datetime(anio - 1, 3, 1, 9, 0)),
                cerrada_en=timezone.make_aware(datetime(anio - 1, 12, 15, 18, 0)))

            return True, 'Base de datos poblada exitosamente con usuarios locales y órdenes de prueba.'

    except Exception:
        registro.exception('Error al restaurar los datos de demostración')
        return False, 'No se pudieron restaurar los datos de demostración.'


@api_solo_administrador
def api_restaurar_datos_demo(request):
    """
    POST: Restaura los datos de demostración.
    CONTROL DE ACCESO: solo el Administrador, y solo en modo desarrollo (borra todas las órdenes).
    """
    if request.method != 'POST':
        return JsonResponse({'error': 'Use POST'}, status=405)
    if not settings.DEBUG:
        return JsonResponse({'error': 'Operación deshabilitada en modo producción.'}, status=403)

    ok, mensaje = sembrar_datos_demo()
    registro.warning('Datos de demostración restaurados por %s (ok=%s)', obtener_usuario_actual(request), ok)
    if ok:
        return JsonResponse({'mensaje': mensaje})
    return JsonResponse({'error': mensaje}, status=500)


def api_salud(request):
    """
    GET público y mínimo para monitorear la disponibilidad (continuidad operacional).
    No entrega datos del sistema: solo confirma si el servidor y la base de datos responden.
    """
    try:
        OrdenServicio.objects.exists()
    except Exception:
        registro.exception('Falla de disponibilidad de la base de datos')
        return JsonResponse({'estado': 'error'}, status=503)
    return JsonResponse({'estado': 'ok'})

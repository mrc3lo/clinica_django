"""
Endpoints de Administración: ediciones anuales, carga masiva por CSV de usuarios y checklists,
y perfiles de acceso con sus permisos. Cada endpoint exige el permiso que corresponde.
"""

import csv
import logging
from django.http import JsonResponse, HttpResponse
from django.utils import timezone

from django.db import transaction
from autenticacion.decoradores import api_permiso
from autenticacion.models import Usuario, Perfil
from autenticacion.permisos import ACCIONES, APLICACIONES, normalizar_permisos
from gestion.importadores import (
    procesar_usuarios, procesar_checklists, CABECERA_USUARIOS, CABECERA_CHECKLISTS
)
from gestion.exportacion import generar_excel
from gestion.models import Clinica, EncuestaCliente, PlantillaChecklist, TIPOS_SERVICIO
from autenticacion.decoradores import obtener_usuario_actual
from .views import CATALOGO_CHECKLISTS, ESTADOS_EN_PROCESO, leer_json, obtener_catalogo_checklist

registro = logging.getLogger('clinica')


def _clinica_para_plantillas(request):
    """La edición cuyos checklists se muestran: la indicada, o la activa (o la más reciente)."""
    pedida = request.GET.get('clinica', '')
    if pedida.isdigit() and Clinica.objects.filter(pk=pedida).exists():
        return Clinica.objects.get(pk=pedida)
    return Clinica.activa() or Clinica.objects.first()


def _respuesta_csv(nombre_archivo, filas):
    """Arma un CSV descargable (UTF-8 con BOM y ';' para que Excel lo abra bien)."""
    respuesta = HttpResponse(content_type='text/csv; charset=utf-8')
    respuesta['Content-Disposition'] = f'attachment; filename="{nombre_archivo}"'
    respuesta.write('﻿')
    escritor = csv.writer(respuesta, delimiter=';')
    for fila in filas:
        escritor.writerow(fila)
    return respuesta


@api_permiso('usuarios:I')
def api_plantilla_usuarios(request):
    """GET: CSV de ejemplo para cargar usuarios."""
    return _respuesta_csv('plantilla_usuarios.csv', [
        CABECERA_USUARIOS,
        ['mgonzalez', 'Marta González Rojas', 'mgonzalez@inacap.cl', 'docente', '+56 9 1111 2222', ''],
        ['jperez', 'Juan Pérez Soto', 'jperez@alumnos.inacap.cl', 'tecnico', '', ''],
    ])


@api_permiso('checklists:C')
def api_plantilla_checklists(request):
    """GET: CSV de ejemplo para cargar checklists (precargado con la plantilla vigente)."""
    filas = [CABECERA_CHECKLISTS]
    clinica = _clinica_para_plantillas(request)
    for servicio, _ in TIPOS_SERVICIO:
        for codigo, descripcion in obtener_catalogo_checklist(servicio, clinica):
            filas.append([servicio, codigo, descripcion])
    return _respuesta_csv('plantilla_checklists.csv', filas)


def _importar(request, procesador, **extra):
    if request.method != 'POST':
        return JsonResponse({'error': 'Use POST'}, status=405)
    archivo = request.FILES.get('archivo')
    if not archivo:
        return JsonResponse({'error': 'Debe adjuntar un archivo CSV.'}, status=400)
    if archivo.size > 2 * 1024 * 1024:
        return JsonResponse({'error': 'El archivo supera los 2 MB.'}, status=400)
    confirmar = request.POST.get('confirmar') == '1'
    resultado = procesador(archivo.read(), confirmar=confirmar, **extra)
    if 'error' in resultado:
        return JsonResponse(resultado, status=400)
    return JsonResponse(resultado)


@api_permiso('usuarios:I')
def api_importar_usuarios(request):
    """POST (multipart): archivo CSV y confirmar=0|1."""
    return _importar(request, procesar_usuarios)


@api_permiso('checklists:I')
def api_importar_checklists(request):
    """POST (multipart): archivo CSV y confirmar=0|1. Los checklists se cargan en la edición activa."""
    clinica = Clinica.activa()
    if clinica is None:
        return JsonResponse({'error': 'No hay una Clínica del PC abierta: crea o reabre la edición del año para cargar sus checklists.'}, status=409)
    return _importar(request, procesar_checklists, clinica=clinica)


@api_permiso('usuarios:C')
def api_listar_usuarios(request):
    """GET: usuarios del sistema (sin contraseñas)."""
    usuarios = Usuario.objects.select_related('perfil').all()
    return JsonResponse({'usuarios': [
        {
            'id': u.id,
            'nombre_usuario': u.nombre_usuario,
            'nombre_completo': u.nombre_completo,
            'correo': u.correo,
            'rol': u.rol,
            'rol_legible': u.nombre_perfil,
            'perfil': u.perfil_id,
            'activo': u.activo,
        } for u in usuarios
    ]})


@api_permiso('checklists:C')
def api_listar_plantillas(request):
    """GET: plantilla de la edición por servicio y si viene del CSV o del catálogo por defecto."""
    clinica = _clinica_para_plantillas(request)
    resultado = []
    for servicio, _ in TIPOS_SERVICIO:
        cargada = PlantillaChecklist.objects.filter(clinica=clinica, tipo_servicio=servicio).exists()
        resultado.append({
            'tipo_servicio': servicio,
            'origen': 'CSV' if cargada else 'Por defecto',
            'items': [{'codigo': c, 'descripcion': d} for c, d in obtener_catalogo_checklist(servicio, clinica)],
        })
    return JsonResponse({
        'clinica': {'id': clinica.id, 'anio': clinica.anio, 'nombre': clinica.nombre, 'estado': clinica.estado} if clinica else None,
        'plantillas': resultado
    })


# ==============================================================================
# EDICIONES ANUALES: crear, cerrar, reabrir y exportar
# ==============================================================================

def _resumen_clinica(c):
    ordenes = c.ordenes
    return {
        'id': c.id, 'anio': c.anio, 'nombre': c.nombre, 'estado': c.estado,
        'creada': timezone.localtime(c.creada_en).strftime('%Y-%m-%d'),
        'cerrada': timezone.localtime(c.cerrada_en).strftime('%Y-%m-%d') if c.cerrada_en else None,
        'equipos': ordenes.count(),
        'entregados': ordenes.filter(estado='Entregado Conforme').count(),
        'enProceso': ordenes.filter(estado__in=ESTADOS_EN_PROCESO).count(),
        'encuestasEnviadas': c.encuestas.exclude(estado_envio='Sin correo').count(),
        'encuestasRespondidas': c.encuestas.filter(respondida_en__isnull=False).count(),
        'checklistsPropios': c.plantillas.exists(),
    }


@api_permiso('clinicas:C')
def api_admin_clinicas(request):
    """
    GET: todas las ediciones con sus cifras.
    POST: crea la edición de un año nueva (queda Activa). Antes hay que cerrar la que esté abierta.
    """
    if request.method == 'GET':
        return JsonResponse({'clinicas': [_resumen_clinica(c) for c in Clinica.objects.all()]})
    if request.method != 'POST':
        return JsonResponse({'error': 'Método no soportado'}, status=405)
    if not obtener_usuario_actual(request).puede('clinicas', 'I'):
        return JsonResponse({'error': 'Tu perfil no permite crear ediciones.'}, status=403)

    datos = leer_json(request)
    try:
        anio = int(datos.get('anio'))
    except (TypeError, ValueError):
        anio = 0
    if not 2000 <= anio <= 2100:
        return JsonResponse({'error': 'Indique un año válido (entre 2000 y 2100).'}, status=400)
    if Clinica.objects.filter(anio=anio).exists():
        return JsonResponse({'error': f'Ya existe la Clínica del PC {anio}.'}, status=409)
    abierta = Clinica.activa()
    if abierta is not None:
        return JsonResponse({'error': f'Primero cierra la {abierta.nombre}: solo puede haber una edición abierta.'}, status=409)

    nombre = str(datos.get('nombre') or '').strip()[:80] or f'Clínica del PC {anio}'
    clinica = Clinica.objects.create(anio=anio, nombre=nombre, estado='Activa')

    # Los checklists varían un poco cada año: se puede partir copiando los de otra edición
    origen = Clinica.objects.filter(pk=datos.get('copiarChecklistsDe')).first() if str(datos.get('copiarChecklistsDe', '')).isdigit() else None
    copiados = 0
    if origen is not None:
        for p in origen.plantillas.all():
            PlantillaChecklist.objects.create(clinica=clinica, tipo_servicio=p.tipo_servicio, codigo=p.codigo,
                                              descripcion=p.descripcion, posicion=p.posicion)
            copiados += 1
    registro.info('Edición creada: %s por=%s checklists_copiados=%s', clinica.nombre, obtener_usuario_actual(request), copiados)
    return JsonResponse({'mensaje': f'Se creó la {clinica.nombre}.', 'clinica': _resumen_clinica(clinica)}, status=201)


@api_permiso('clinicas:M')
def api_cerrar_clinica(request, clinica_id):
    """
    POST: cierra la edición (queda en solo lectura). Si quedan equipos en proceso, hay que decidir qué hacer
    con ellos: con {"pasarACustodia": true} pasan a "En Custodia".
    """
    if request.method != 'POST':
        return JsonResponse({'error': 'Use POST'}, status=405)
    clinica = Clinica.objects.filter(pk=clinica_id).first()
    if clinica is None:
        return JsonResponse({'error': 'La edición no existe.'}, status=404)
    if not clinica.abierta:
        return JsonResponse({'error': f'La {clinica.nombre} ya está cerrada.'}, status=409)

    pendientes = clinica.ordenes.filter(estado__in=ESTADOS_EN_PROCESO)
    n = pendientes.count()
    if n and leer_json(request).get('pasarACustodia') is not True:
        return JsonResponse({
            'error': f'Quedan {n} equipo(s) en proceso. Puedes pasarlos a "En Custodia" para cerrar la edición.',
            'pendientes': n
        }, status=409)
    pendientes.update(estado='En Custodia')

    clinica.estado = 'Cerrada'
    clinica.cerrada_en = timezone.now()
    clinica.save()
    registro.warning('Edición cerrada: %s por=%s equipos_a_custodia=%s', clinica.nombre, obtener_usuario_actual(request), n)
    return JsonResponse({'mensaje': f'La {clinica.nombre} quedó cerrada (solo lectura).', 'clinica': _resumen_clinica(clinica)})


@api_permiso('clinicas:M')
def api_reabrir_clinica(request, clinica_id):
    """POST: vuelve a abrir una edición cerrada (solo si no hay otra abierta)."""
    if request.method != 'POST':
        return JsonResponse({'error': 'Use POST'}, status=405)
    clinica = Clinica.objects.filter(pk=clinica_id).first()
    if clinica is None:
        return JsonResponse({'error': 'La edición no existe.'}, status=404)
    if clinica.abierta:
        return JsonResponse({'error': f'La {clinica.nombre} ya está abierta.'}, status=409)
    otra = Clinica.activa()
    if otra is not None:
        return JsonResponse({'error': f'Primero cierra la {otra.nombre}: solo puede haber una edición abierta.'}, status=409)
    clinica.estado = 'Activa'
    clinica.cerrada_en = None
    clinica.save()
    registro.warning('Edición reabierta: %s por=%s', clinica.nombre, obtener_usuario_actual(request))
    return JsonResponse({'mensaje': f'La {clinica.nombre} volvió a abrirse.', 'clinica': _resumen_clinica(clinica)})


@api_permiso('exportacion:C')
def api_exportar_clinica(request, clinica_id):
    """
    GET: descarga el Excel de la edición. Por defecto sale anonimizado; con ?datosPersonales=1
    incluye RUT, nombres, teléfonos, correos y comentarios (queda registrado en la bitácora de seguridad).
    """
    clinica = Clinica.objects.filter(pk=clinica_id).first()
    if clinica is None:
        return JsonResponse({'error': 'La edición no existe.'}, status=404)
    personales = request.GET.get('datosPersonales') == '1'
    if personales and not obtener_usuario_actual(request).puede('datos_personales', 'C'):
        return JsonResponse({'error': 'Tu perfil no permite exportar datos personales.'}, status=403)
    contenido = generar_excel(clinica, incluir_personales=personales)
    registro.warning('Exportación Excel: %s por=%s datos_personales=%s', clinica.nombre, obtener_usuario_actual(request), personales)
    respuesta = HttpResponse(contenido, content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    sufijo = '' if personales else '_anonimizado'
    respuesta['Content-Disposition'] = f'attachment; filename="clinica_del_pc_{clinica.anio}{sufijo}.xlsx"'
    return respuesta


# ==============================================================================
# USUARIOS: cambiar su perfil o activarlos/desactivarlos
# ==============================================================================

@api_permiso('usuarios:M')
def api_actualizar_usuario(request, usuario_id):
    """
    POST {"perfil": id, "activo": bool}: cambia el perfil de un usuario o lo activa/desactiva.
    Nadie puede cambiar su propia cuenta (para no quedar sin acceso) y solo el Administrador General
    asigna o quita el perfil de Administrador.
    """
    if request.method != 'POST':
        return JsonResponse({'error': 'Use POST'}, status=405)
    actual = obtener_usuario_actual(request)
    usuario = Usuario.objects.select_related('perfil').filter(pk=usuario_id).first()
    if usuario is None:
        return JsonResponse({'error': 'El usuario no existe.'}, status=404)
    if usuario.pk == actual.pk:
        return JsonResponse({'error': 'No puedes cambiar tu propia cuenta: pídeselo a otro administrador.'}, status=409)
    datos = leer_json(request)

    if 'perfil' in datos:
        perfil = Perfil.objects.filter(pk=datos.get('perfil')).first() if str(datos.get('perfil', '')).isdigit() else None
        if perfil is None:
            return JsonResponse({'error': 'El perfil indicado no existe.'}, status=400)
        if (perfil.es_admin or usuario.es_administrador) and not actual.es_administrador:
            return JsonResponse({'error': 'Solo el Administrador General puede asignar o quitar el perfil de Administrador.'}, status=403)
        usuario.perfil = perfil
    if 'activo' in datos:
        if usuario.es_administrador and not actual.es_administrador:
            return JsonResponse({'error': 'Solo el Administrador General puede desactivar a un administrador.'}, status=403)
        usuario.activo = datos['activo'] is True

    usuario.save()
    registro.warning('Usuario actualizado: %s perfil=%s activo=%s por=%s', usuario.nombre_usuario, usuario.nombre_perfil, usuario.activo, actual)
    return JsonResponse({'mensaje': f'{usuario.nombre_completo}: perfil "{usuario.nombre_perfil}", cuenta {"activa" if usuario.activo else "inactiva"}.'})


# ==============================================================================
# PERFILES DE ACCESO Y SUS PERMISOS
# ==============================================================================

def _dic_perfil(perfil):
    return {
        'id': perfil.id,
        'nombre': perfil.nombre,
        'descripcion': perfil.descripcion,
        'tipo': perfil.tipo,
        'codigo': perfil.codigo,
        'vigente': perfil.vigente,
        'editable': not perfil.es_admin,
        'usuarios': perfil.usuarios.count(),
        'usuariosActivos': perfil.usuarios.filter(activo=True).count(),
        'permisos': perfil.permisos_efectivos(),
    }


def _validar_perfil(datos, perfil=None):
    """Valida nombre y descripción. Devuelve (nombre, descripcion, error)."""
    nombre = ' '.join(str(datos.get('nombre') or '').split())[:60]
    descripcion = ' '.join(str(datos.get('descripcion') or '').split())[:250]
    if len(nombre) < 3:
        return nombre, descripcion, 'El nombre del perfil debe tener al menos 3 caracteres.'
    repetido = Perfil.objects.filter(nombre__iexact=nombre)
    if perfil is not None:
        repetido = repetido.exclude(pk=perfil.pk)
    if repetido.exists():
        return nombre, descripcion, f'Ya existe un perfil llamado "{nombre}".'
    return nombre, descripcion, None


def _perfiles_ordenados():
    """Primero los del sistema (Administrador, Docente, Recepción, Técnico) y luego los personalizados por nombre."""
    orden = ['admin', 'docente', 'recepcion', 'tecnico']
    return sorted(Perfil.objects.all(), key=lambda p: (p.codigo not in orden, orden.index(p.codigo) if p.codigo in orden else 0, p.nombre.lower()))


@api_permiso('perfiles:C')
def api_perfiles(request):
    """
    GET: catálogo de aplicaciones y acciones, y todos los perfiles con sus permisos.
    POST: crea un perfil personalizado {nombre, descripcion, vigente, permisos}.
    """
    actual = obtener_usuario_actual(request)
    if request.method == 'GET':
        return JsonResponse({
            'acciones': [{'codigo': c, 'nombre': n} for c, n in ACCIONES],
            'aplicaciones': [{'codigo': c, 'nombre': n, 'area': a, 'acciones': ayuda} for c, n, a, ayuda in APLICACIONES],
            'perfiles': [_dic_perfil(p) for p in _perfiles_ordenados()],
            'miPerfil': actual.perfil_id,
            'puede': {acc: actual.puede('perfiles', acc) for acc in 'CIME'},
        })
    if request.method != 'POST':
        return JsonResponse({'error': 'Método no soportado'}, status=405)
    if not actual.puede('perfiles', 'I'):
        return JsonResponse({'error': 'Tu perfil no permite crear perfiles.'}, status=403)

    datos = leer_json(request)
    nombre, descripcion, error = _validar_perfil(datos)
    if error:
        return JsonResponse({'error': error}, status=400)
    perfil = Perfil.objects.create(nombre=nombre, descripcion=descripcion, vigente=datos.get('vigente', True) is not False,
                                   permisos=normalizar_permisos(datos.get('permisos')))
    registro.warning('Perfil creado: %s permisos=%s por=%s', perfil.nombre, perfil.permisos, actual)
    return JsonResponse({'mensaje': f'Se creó el perfil "{perfil.nombre}".', 'perfil': _dic_perfil(perfil)}, status=201)


@api_permiso('perfiles:C')
def api_perfil(request, perfil_id):
    """
    POST: edita nombre, descripción, vigencia y permisos (requiere Modificar).
    DELETE: elimina un perfil personalizado sin usuarios (requiere Eliminar).
    El perfil Administrador General no se edita, y nadie edita el perfil que él mismo tiene.
    """
    actual = obtener_usuario_actual(request)
    perfil = Perfil.objects.filter(pk=perfil_id).first()
    if perfil is None:
        return JsonResponse({'error': 'El perfil no existe.'}, status=404)
    if request.method == 'GET':
        return JsonResponse({'perfil': _dic_perfil(perfil)})
    if perfil.es_admin:
        return JsonResponse({'error': 'El perfil Administrador General tiene acceso total y no se puede modificar.'}, status=409)
    if perfil.pk == actual.perfil_id:
        return JsonResponse({'error': 'No puedes modificar el perfil que tú mismo tienes.'}, status=409)

    if request.method == 'DELETE':
        if not actual.puede('perfiles', 'E'):
            return JsonResponse({'error': 'Tu perfil no permite eliminar perfiles.'}, status=403)
        if perfil.es_sistema:
            return JsonResponse({'error': 'Los perfiles del sistema no se eliminan: puedes darlos de baja.'}, status=409)
        if perfil.usuarios.exists():
            return JsonResponse({'error': f'El perfil tiene {perfil.usuarios.count()} usuario(s): cámbiales el perfil o dalo de baja.'}, status=409)
        nombre = perfil.nombre
        perfil.delete()
        registro.warning('Perfil eliminado: %s por=%s', nombre, actual)
        return JsonResponse({'mensaje': f'Se eliminó el perfil "{nombre}".'})

    if request.method != 'POST':
        return JsonResponse({'error': 'Método no soportado'}, status=405)
    if not actual.puede('perfiles', 'M'):
        return JsonResponse({'error': 'Tu perfil no permite modificar perfiles.'}, status=403)
    datos = leer_json(request)
    nombre, descripcion, error = _validar_perfil({'nombre': datos.get('nombre', perfil.nombre),
                                                  'descripcion': datos.get('descripcion', perfil.descripcion)}, perfil)
    if error:
        return JsonResponse({'error': error}, status=400)
    with transaction.atomic():
        perfil.nombre, perfil.descripcion = nombre, descripcion
        if 'vigente' in datos:
            perfil.vigente = datos['vigente'] is not False
        if 'permisos' in datos:
            perfil.permisos = normalizar_permisos(datos['permisos'])
        perfil.save()
    registro.warning('Perfil modificado: %s vigente=%s permisos=%s por=%s', perfil.nombre, perfil.vigente, perfil.permisos, actual)
    return JsonResponse({'mensaje': f'Se guardó el perfil "{perfil.nombre}".', 'perfil': _dic_perfil(perfil)})

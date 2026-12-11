"""
Endpoints de Administración (solo rol admin): carga masiva por CSV de usuarios y checklists.
"""

import csv
import logging
from django.http import JsonResponse, HttpResponse
from django.utils import timezone

from autenticacion.decoradores import api_roles_permitidos
from autenticacion.models import Usuario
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


@api_roles_permitidos(['admin'])
def api_plantilla_usuarios(request):
    """GET: CSV de ejemplo para cargar usuarios."""
    return _respuesta_csv('plantilla_usuarios.csv', [
        CABECERA_USUARIOS,
        ['mgonzalez', 'Marta González Rojas', 'mgonzalez@inacap.cl', 'docente', '+56 9 1111 2222', ''],
        ['jperez', 'Juan Pérez Soto', 'jperez@alumnos.inacap.cl', 'tecnico', '', ''],
    ])


@api_roles_permitidos(['admin'])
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


@api_roles_permitidos(['admin'])
def api_importar_usuarios(request):
    """POST (multipart): archivo CSV y confirmar=0|1."""
    return _importar(request, procesar_usuarios)


@api_roles_permitidos(['admin'])
def api_importar_checklists(request):
    """POST (multipart): archivo CSV y confirmar=0|1. Los checklists se cargan en la edición activa."""
    clinica = Clinica.activa()
    if clinica is None:
        return JsonResponse({'error': 'No hay una Clínica del PC abierta: crea o reabre la edición del año para cargar sus checklists.'}, status=409)
    return _importar(request, procesar_checklists, clinica=clinica)


@api_roles_permitidos(['admin'])
def api_listar_usuarios(request):
    """GET: usuarios del sistema (sin contraseñas)."""
    usuarios = Usuario.objects.all()
    return JsonResponse({'usuarios': [
        {
            'id': u.id,
            'nombre_usuario': u.nombre_usuario,
            'nombre_completo': u.nombre_completo,
            'correo': u.correo,
            'rol': u.rol,
            'rol_legible': u.get_rol_display(),
            'activo': u.activo,
        } for u in usuarios
    ]})


@api_roles_permitidos(['admin'])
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


@api_roles_permitidos(['admin'])
def api_admin_clinicas(request):
    """
    GET: todas las ediciones con sus cifras.
    POST: crea la edición de un año nueva (queda Activa). Antes hay que cerrar la que esté abierta.
    """
    if request.method == 'GET':
        return JsonResponse({'clinicas': [_resumen_clinica(c) for c in Clinica.objects.all()]})
    if request.method != 'POST':
        return JsonResponse({'error': 'Método no soportado'}, status=405)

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


@api_roles_permitidos(['admin'])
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


@api_roles_permitidos(['admin'])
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


@api_roles_permitidos(['admin'])
def api_exportar_clinica(request, clinica_id):
    """
    GET: descarga el Excel de la edición. Por defecto sale anonimizado; con ?datosPersonales=1
    incluye RUT, nombres, teléfonos, correos y comentarios (queda registrado en la bitácora de seguridad).
    """
    clinica = Clinica.objects.filter(pk=clinica_id).first()
    if clinica is None:
        return JsonResponse({'error': 'La edición no existe.'}, status=404)
    personales = request.GET.get('datosPersonales') == '1'
    contenido = generar_excel(clinica, incluir_personales=personales)
    registro.warning('Exportación Excel: %s por=%s datos_personales=%s', clinica.nombre, obtener_usuario_actual(request), personales)
    respuesta = HttpResponse(contenido, content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    sufijo = '' if personales else '_anonimizado'
    respuesta['Content-Disposition'] = f'attachment; filename="clinica_del_pc_{clinica.anio}{sufijo}.xlsx"'
    return respuesta

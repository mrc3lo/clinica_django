"""
Exportación a Excel de una edición anual de la Clínica del PC.

El libro trae una hoja de resumen y el detalle de equipos, checklists, bitácora y encuestas.
Por defecto sale ANONIMIZADO (Ley 19.628): sin RUT, teléfono, correo ni nombres de clientes o de terceros,
y sin los comentarios libres de las encuestas. Con `incluir_personales=True` se agregan esos datos.
"""

from io import BytesIO

from django.utils import timezone
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

ROJO = 'D3122A'


def _seguro(valor):
    """Evita que Excel interprete un texto como fórmula (inyección de fórmulas) y deja listas como texto."""
    if isinstance(valor, bool):
        return 'Sí' if valor else 'No'
    if isinstance(valor, (list, tuple)):
        valor = ', '.join(str(v) for v in valor)
    if isinstance(valor, str) and valor[:1] in ('=', '+', '-', '@', '\t', '\r'):
        return "'" + valor
    return valor


def _hoja(libro, titulo, cabecera, filas, primera=False):
    hoja = libro.active if primera else libro.create_sheet()
    hoja.title = titulo
    hoja.append(cabecera)
    for fila in filas:
        hoja.append([_seguro(v) for v in fila])
    for celda in hoja[1]:
        celda.font = Font(bold=True, color='FFFFFF')
        celda.fill = PatternFill('solid', fgColor=ROJO)
        celda.alignment = Alignment(vertical='center', wrap_text=True)
    hoja.freeze_panes = 'A2'
    if filas:
        hoja.auto_filter.ref = hoja.dimensions
    for i, _ in enumerate(cabecera, start=1):
        mayor = max([len(str(cabecera[i - 1]))] + [len(str(f[i - 1])) for f in filas if i - 1 < len(f)] or [10])
        hoja.column_dimensions[get_column_letter(i)].width = min(max(mayor + 2, 10), 60)
    return hoja


def generar_excel(clinica, incluir_personales=False):
    """Devuelve los bytes de un libro .xlsx con todos los datos de la edición."""
    from gestion.models import ESTADOS_ORDEN, TIPOS_SERVICIO  # import tardío: evita ciclos al cargar la app

    ordenes = list(clinica.ordenes.select_related('dispositivo', 'dispositivo__propietario').order_by('id'))
    datos = [(o, o.a_diccionario_completo()) for o in ordenes]

    # Identificador anónimo y estable por cliente dentro de la exportación
    anonimos = {}
    def cliente_id(o):
        return anonimos.setdefault(o.dispositivo.propietario_id, f'Cliente {len(anonimos) + 1:03d}')

    libro = Workbook()
    libro.remove(libro.active)   # se parte sin la hoja vacía que crea Excel por defecto

    # ---------------- Equipos ----------------
    cab = ['Etiqueta', 'Estado', 'Ingreso', 'Cierre', 'Cliente']
    if incluir_personales:
        cab += ['RUT', 'Nombre del cliente', 'Teléfono', 'Correo']
    cab += ['Comuna', 'Tipo', 'Marca', 'Modelo', 'N° de serie', 'Servicios', 'Servicios confirmados', 'Falla reportada',
            'Inspección previa', 'Encendido', 'Síntomas', 'Detalle de síntomas', 'Técnico', 'Checklist OK', 'Checklist con falla',
            'Checklist N/A', 'Checklist pendiente', 'Sugerencias', 'Llamada al cliente', 'Prueba conjunta (V°B° final)',
            'Retiró un tercero']
    if incluir_personales:
        cab += ['Nombre del tercero', 'RUT del tercero']
    cab += ['Encuesta', 'Nota (1 a 5)']
    filas = []
    for o, d in datos:
        p = o.dispositivo.propietario
        items = list(d['checklists'].values())
        cuenta = lambda r: sum(1 for i in items if i['res'] == r)
        fila = [o.etiqueta_taller, o.estado, d['fechaIngreso'], d['fechaCierre'] or '', cliente_id(o)]
        if incluir_personales:
            fila += [p.rut, p.nombre_completo, p.telefono, p.correo]
        fila += [p.comuna, o.dispositivo.tipo, o.dispositivo.marca, o.dispositivo.modelo, o.dispositivo.numero_serie,
                 ', '.join(d['servicios']), o.servicios_confirmados, o.falla_reportada, o.detalle_inspeccion_previa or '',
                 {None: 'Sin verificar', True: 'Sí enciende', False: 'No enciende'}[o.encendido_inicial],
                 o.sintomas or [], o.sintomas_detalle, o.tecnico_asignado or '', cuenta('OK'), cuenta('FALLA'),
                 cuenta('NO_APLICA'), cuenta('PENDIENTE'), o.sugerencias, o.llamada_realizada, d['pruebaConjunta'] or '',
                 o.retirado_por_tercero]
        if incluir_personales:
            fila += [o.nombre_tercero, o.rut_tercero]
        fila += [d['encuestaEstado'] or '', d['encuesta']['nota'] if d['encuesta'] else '']
        filas.append(fila)
    _hoja(libro, 'Equipos', cab, filas)

    # ---------------- Checklists ----------------
    filas = []
    for o, d in datos:
        for codigo, i in d['checklists'].items():
            filas.append([o.etiqueta_taller, codigo, i['desc'], {'NO_APLICA': 'N/A'}.get(i['res'], i['res']), i['motivo']])
    _hoja(libro, 'Checklists', ['Etiqueta', 'Código', 'Descripción', 'Resultado', 'Motivo de la falla'], filas)

    # ---------------- Bitácora ----------------
    filas = []
    for o, d in datos:
        for obs in d['observaciones']:
            filas.append([o.etiqueta_taller, obs['fecha'], obs['autor'], obs['criticidad'], obs['texto']])
    _hoja(libro, 'Bitácora', ['Etiqueta', 'Fecha', 'Autor', 'Criticidad', 'Registro'], filas)

    # ---------------- Encuestas ----------------
    cab = ['Cliente', 'Estado del envío', 'Enviada', 'Respondida', 'Nota (1 a 5)']
    if incluir_personales:
        cab += ['Comentario del cliente']
    filas = []
    for e in clinica.encuestas.select_related('propietario').order_by('id'):
        fila = [anonimos.get(e.propietario_id, f'Cliente {len(anonimos) + 1:03d}'), e.estado_envio,
                timezone.localtime(e.enviada_en).strftime('%Y-%m-%d %H:%M') if e.enviada_en else '',
                timezone.localtime(e.respondida_en).strftime('%Y-%m-%d %H:%M') if e.respondida_en else '',
                e.nota if e.nota else '']
        if incluir_personales:
            fila += [e.comentario]
        filas.append(fila)
    _hoja(libro, 'Encuestas', cab, filas)

    # ---------------- Resumen (queda primera) ----------------
    notas = [e.nota for e in clinica.encuestas.filter(respondida_en__isnull=False)] + \
            [d['encuesta']['nota'] for o, d in datos if d['encuesta'] and not clinica.encuestas.filter(propietario=o.dispositivo.propietario).exists()]
    estados = [(est, sum(1 for o in ordenes if o.estado == est)) for est, _ in ESTADOS_ORDEN]
    servicios = [(s, sum(1 for o in ordenes if s in o.servicios)) for s, _ in TIPOS_SERVICIO]
    por_tecnico = {}
    for o in ordenes:
        t = por_tecnico.setdefault(o.tecnico_asignado or 'Sin asignar', [0, 0])
        t[0] += 1
        t[1] += o.estado == 'Entregado Conforme'
    resumen = [
        ['Edición', clinica.nombre], ['Año', clinica.anio], ['Estado de la edición', clinica.estado],
        ['Exportado el', timezone.localtime().strftime('%Y-%m-%d %H:%M')],
        ['Incluye datos personales', 'Sí' if incluir_personales else 'No (anonimizado)'], ['', ''],
        ['Equipos atendidos (total)', len(ordenes)],
    ] + [[f'   {est}', n] for est, n in estados] + [['', ''], ['Servicios (un equipo cuenta en cada uno que solicitó)', '']] + \
        [[f'   {s}', n] for s, n in servicios] + [['', ''], ['Encuestas enviadas', clinica.encuestas.count()],
        ['Encuestas respondidas', len(notas)], ['Satisfacción promedio (de 5)', round(sum(notas) / len(notas), 1) if notas else '—'],
        ['', ''], ['Equipos por técnico', 'Atendidos / Entregados']] + \
        [[f'   {t}', f'{n[0]} / {n[1]}'] for t, n in sorted(por_tecnico.items())]
    hoja = _hoja(libro, 'Resumen', ['Concepto', 'Valor'], resumen)
    hoja.auto_filter.ref = None
    libro.move_sheet('Resumen', offset=-(len(libro.sheetnames) - 1))
    libro.active = 0

    salida = BytesIO()
    libro.save(salida)
    return salida.getvalue()

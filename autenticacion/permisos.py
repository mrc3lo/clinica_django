"""
Catálogo de permisos de la Clínica del PC.

Cada perfil tiene, por aplicación (sección del sistema), un subconjunto de las acciones
Consultar (C), Ingresar (I), Modificar (M) y Eliminar (E). Solo se usan las acciones que tienen
sentido en cada aplicación (por ejemplo, las métricas solo se consultan).
"""

ACCIONES = [('C', 'Consultar'), ('I', 'Ingresar'), ('M', 'Modificar'), ('E', 'Eliminar')]
ORDEN_ACCIONES = 'CIME'

# codigo, nombre, área del menú, {acción: qué permite}
APLICACIONES = [
    ('panel', 'Panel de control', 'Supervisión', {
        'C': 'Ver el panel con el resumen de todos los equipos'}),
    ('estudiantes', 'Equipos por estudiante', 'Supervisión', {
        'C': 'Ver qué equipos atendió cada estudiante y su bitácora'}),
    ('metricas', 'Métricas', 'Supervisión', {
        'C': 'Ver las estadísticas de la edición'}),
    ('preinscripcion', 'Registro express', 'Atención', {
        'I': 'Registrar equipos en nombre del cliente (sin QR)'}),
    ('recepcion', 'Recepción', 'Atención', {
        'C': 'Ver la pantalla de recepción y buscar clientes',
        'I': 'Recepcionar equipos y asignarles técnico',
        'M': 'Asignar o cambiar el técnico antes de que el equipo entre a taller'}),
    ('taller', 'Taller', 'Taller', {
        'C': 'Ver la mesa de taller',
        'M': 'Trabajar los equipos: inspección visual previa, síntomas, servicios, checklist y marcar listo'}),
    ('entrega', 'Retiro y cierre', 'Taller', {
        'C': 'Ver los equipos listos para entregar',
        'M': 'Llamar al cliente, hacer la prueba conjunta y cerrar la ficha'}),
    ('bitacora', 'Bitácora de los equipos', 'Taller', {
        'C': 'Leer la bitácora',
        'I': 'Agregar anotaciones (incluye reportar hallazgos legales)'}),
    ('equipos_todos', 'Equipos de todos los técnicos', 'Taller', {
        'C': 'Ver los equipos de todos (sin esto, solo ve los que tiene asignados)',
        'M': 'Trabajar o reasignar equipos de cualquier técnico, y pasarlos a custodia'}),
    ('datos_personales', 'Datos personales de los clientes', 'Privacidad', {
        'C': 'Ver el RUT completo (sin esto, se muestra enmascarado)'}),
    ('clinicas', 'Clínicas por año', 'Administración', {
        'C': 'Ver las ediciones anuales y consultar los años anteriores (sin esto, solo se ve la edición vigente)',
        'I': 'Crear la edición de un año nuevo',
        'M': 'Cerrar y reabrir ediciones'}),
    ('exportacion', 'Exportar a Excel', 'Administración', {
        'C': 'Descargar el Excel de una edición (con datos personales solo si también tiene ese permiso)'}),
    ('usuarios', 'Usuarios', 'Administración', {
        'C': 'Ver los usuarios',
        'I': 'Crear usuarios por CSV',
        'M': 'Cambiar el perfil de un usuario y activarlo o desactivarlo'}),
    ('perfiles', 'Perfiles y permisos', 'Administración', {
        'C': 'Ver los perfiles y sus permisos',
        'I': 'Crear perfiles',
        'M': 'Editar los permisos de los perfiles y darlos de baja',
        'E': 'Eliminar perfiles personalizados sin usuarios'}),
    ('checklists', 'Checklists', 'Administración', {
        'C': 'Ver los checklists de cada servicio',
        'I': 'Cargar checklists por CSV'}),
]

ACCIONES_POR_APLICACION = {codigo: list(acciones) for codigo, _, _, acciones in APLICACIONES}

# Permisos con que nacen los perfiles del sistema (equivalentes a los roles fijos que había antes)
PERFILES_SISTEMA = {
    'admin': {
        'nombre': 'Administrador General',
        'descripcion': 'Acceso total a todo el sistema. No se puede editar ni dar de baja.',
        'permisos': {},   # el administrador siempre puede todo
    },
    'docente': {
        'nombre': 'Docente Supervisor',
        'descripcion': 'Supervisa a los estudiantes: panel, equipos por estudiante y métricas.',
        'permisos': {'panel': ['C'], 'estudiantes': ['C'], 'metricas': ['C'], 'bitacora': ['C', 'I'],
                     'equipos_todos': ['C'], 'datos_personales': ['C']},
    },
    'recepcion': {
        'nombre': 'Recepción y Atención',
        'descripcion': 'Recibe los equipos y asigna el técnico (la inspección visual la hace el técnico).',
        'permisos': {'preinscripcion': ['I'], 'recepcion': ['C', 'I', 'M'], 'equipos_todos': ['C'],
                     'datos_personales': ['C']},
    },
    'tecnico': {
        'nombre': 'Estudiante Técnico de Taller',
        'descripcion': 'Atiende los equipos que tiene asignados: inspección visual, trabajo en taller y entrega al cliente.',
        'permisos': {'taller': ['C', 'M'], 'entrega': ['C', 'M'], 'bitacora': ['C', 'I']},
    },
}


def todos_los_permisos():
    """Todas las acciones de todas las aplicaciones (lo que tiene el administrador)."""
    return {codigo: list(acciones) for codigo, acciones in ACCIONES_POR_APLICACION.items()}


def normalizar_permisos(datos):
    """
    Deja solo aplicaciones y acciones válidas, en orden C-I-M-E.
    Quien puede ingresar, modificar o eliminar en una aplicación también puede consultarla.
    """
    limpios = {}
    if not isinstance(datos, dict):
        return limpios
    for app, acciones in datos.items():
        validas = ACCIONES_POR_APLICACION.get(app)
        if not validas or not isinstance(acciones, (list, tuple)):
            continue
        elegidas = {a for a in acciones if a in validas}
        if elegidas and 'C' in validas:
            elegidas.add('C')
        if elegidas:
            limpios[app] = [a for a in ORDEN_ACCIONES if a in elegidas]
    return limpios


# Páginas del sistema en el orden en que se elige la "página de inicio" de cada perfil
PAGINAS = [
    (('panel:C',), '/'),
    (('recepcion:C',), '/recepcion/'),
    (('taller:C',), '/taller/'),
    (('entrega:C',), '/entrega/'),
    (('estudiantes:C',), '/estudiantes/'),
    (('metricas:C',), '/metricas/'),
    (('clinicas:C', 'usuarios:C', 'perfiles:C', 'checklists:C'), '/administracion/'),
    (('preinscripcion:I',), '/preinscripcion/'),
]

# Requisitos para entrar a la pantalla de Administración (basta con uno)
PERMISOS_ADMINISTRACION = PAGINAS[6][0]

# Quien puede escribir en una ficha (cambiar su estado o sus datos)
PERMISOS_ESCRITURA_ORDEN = ('taller:M', 'recepcion:I', 'recepcion:M', 'entrega:M', 'equipos_todos:M')

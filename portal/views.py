"""
Módulo Portal - Vistas HTML del Prototipo con Autenticación Propia y RBAC
El Panel principal (Dashboard) es de acceso exclusivo para el Docente Supervisor y Administrador.
Los demás roles son dirigidos directamente a su lugar de trabajo:
- Recepción: /recepcion/
- Técnico: /taller/
"""

from django.conf import settings
from django.shortcuts import render, redirect
from autenticacion.decoradores import permiso_pagina, obtener_usuario_actual, pagina_de_inicio
from autenticacion.permisos import PERMISOS_ADMINISTRACION

def vista_login(request):
    """Muestra el formulario de inicio de sesión"""
    usuario = obtener_usuario_actual(request)
    if usuario:
        # Se lleva al usuario a la primera sección que permite su perfil
        destino = pagina_de_inicio(usuario)
        if destino:
            return redirect(destino)

    # Los accesos de demostración solo se muestran en modo desarrollo (nunca en producción)
    return render(request, 'login.html', {'mostrar_demo': settings.DEBUG})


def vista_preinscripcion(request):
    """
    Página pública de pre-inscripción vía código QR para los propietarios.
    No requiere login para que cualquier usuario de la comunidad pueda registrarse.
    Si entra un técnico o docente logueado, lo envía a su área de trabajo.
    Recepción y el Administrador pueden usarla como "Registro Express" (sin QR).
    """
    usuario = obtener_usuario_actual(request)
    modo_express = False
    if usuario:
        # El personal con permiso de "Registro express" la usa para registrar en nombre del cliente;
        # el resto del personal vuelve a su sección de trabajo
        modo_express = usuario.puede('preinscripcion', 'I')
        destino = pagina_de_inicio(usuario)
        if not modo_express and destino:
            return redirect(destino)

    return render(request, 'preinscripcion.html', {
        'modulo_activo': 'preinscripcion',
        'modo_express': modo_express,
    })


def vista_dashboard(request):
    """
    Panel de Control principal con métricas en tiempo real.
    ACCESO EXCLUSIVO: Reservado únicamente para el Docente Supervisor y el Administrador.
    Si no hay sesión iniciada, se envía a iniciar sesión.
    Si un técnico o recepcionista intenta acceder, es enviado directamente a su módulo de trabajo.
    """
    usuario = obtener_usuario_actual(request)
    if not usuario:
        return redirect('portal_login')

    # Sin permiso para el Panel: se le lleva a su sección de trabajo
    if not usuario.puede('panel', 'C'):
        destino = pagina_de_inicio(usuario)
        if not destino:
            request.session.flush()
            return redirect('portal_login')
        return redirect(destino)

    return render(request, 'index.html', {
        'modulo_activo': 'dashboard',
        'rol_usuario': usuario.rol,
        'usuario': usuario
    })


@permiso_pagina('recepcion:C')
def vista_recepcion(request):
    """
    Módulo 2: Recepción del equipo y asignación del técnico.
    Reservado para: Recepción y Administrador.
    """
    return render(request, 'recepcion.html', {'modulo_activo': 'recepcion'})


@permiso_pagina('taller:C')
def vista_taller(request):
    """
    Módulo 3-5: Taller Técnico (Tablero Kanban y Checklists).
    Reservado para: Alumno Técnico y Administrador.
    """
    return render(request, 'taller.html', {'modulo_activo': 'taller'})


@permiso_pagina('entrega:C')
def vista_entrega(request):
    """
    Módulo 7-9: Retiro, prueba con el cliente y cierre de la ficha (la encuesta se envía al correo del cliente).
    Reservado para: el técnico dueño del equipo y el Administrador.
    """
    return render(request, 'entrega.html', {'modulo_activo': 'entrega'})


def vista_encuesta(request, token):
    """
    Encuesta de satisfacción del cliente. Es pública: se entra desde el enlace único que llega a su correo.
    """
    return render(request, 'encuesta.html', {'token': token})


@permiso_pagina('estudiantes:C')
def vista_estudiantes(request):
    """
    Supervisión docente: equipos atendidos por cada estudiante técnico y su bitácora.
    Reservado para: Docente Supervisor y Administrador.
    """
    return render(request, 'estudiantes.html', {'modulo_activo': 'estudiantes'})


@permiso_pagina(*PERMISOS_ADMINISTRACION)
def vista_administracion(request):
    """
    Administración: carga masiva de usuarios (docentes y técnicos) y de checklists por CSV.
    Reservado exclusivamente para el Administrador.
    """
    return render(request, 'administracion.html', {'modulo_activo': 'administracion'})


@permiso_pagina('metricas:C')
def vista_metricas(request):
    """
    Módulo de Estadísticas y Reportes Docentes.
    Reservado exclusivamente para: Docente Supervisor y Administrador.
    """
    return render(request, 'metricas.html', {'modulo_activo': 'metricas'})

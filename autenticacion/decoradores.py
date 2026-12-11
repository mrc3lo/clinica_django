"""
Módulo de Autenticación - Control de acceso por PERFILES y PERMISOS.

Cada usuario tiene un perfil (ver autenticacion/permisos.py) con permisos por aplicación:
Consultar (C), Ingresar (I), Modificar (M) y Eliminar (E). Las vistas declaran qué necesitan
con requisitos del tipo 'aplicacion:accion'; basta con cumplir uno de ellos.
Funciona con la sesión de Django (request.session) y nuestra tabla propia 'Usuario'.
"""

from functools import wraps
from django.shortcuts import redirect
from django.http import JsonResponse
from .models import Usuario
from .permisos import PAGINAS


def obtener_usuario_actual(request):
    """
    Obtiene el Usuario logueado a partir de su ID en la sesión.
    Si no hay sesión, la cuenta está inactiva o su perfil fue dado de baja, retorna None.
    """
    usuario_id = request.session.get('usuario_id')
    if not usuario_id:
        return None
    usuario = Usuario.objects.select_related('perfil').filter(id=usuario_id, activo=True).first()
    if usuario is None or (usuario.perfil_id and not usuario.perfil.vigente):
        return None
    return usuario


def obtener_rol_usuario(request):
    """Retorna el rol base guardado en la sesión (se mantiene por compatibilidad)."""
    return request.session.get('usuario_rol')


def pagina_de_inicio(usuario):
    """La primera sección a la que el perfil del usuario tiene acceso (None si no tiene ninguna)."""
    for requisitos, ruta in PAGINAS:
        if usuario.cumple(*requisitos):
            return ruta
    return None


def permiso_pagina(*requisitos):
    """
    Protege una página HTML del portal.
    Sin sesión: va al login. Sin permiso: vuelve a su página de inicio con un aviso breve.
    """
    def decorador(vista_func):
        @wraps(vista_func)
        def envoltorio(request, *args, **kwargs):
            usuario = obtener_usuario_actual(request)
            if not usuario:
                return redirect('portal_login')
            if not requisitos or usuario.cumple(*requisitos):
                return vista_func(request, *args, **kwargs)
            destino = pagina_de_inicio(usuario)
            if not destino:
                request.session.flush()
                return redirect('portal_login')
            return redirect(f'{destino}?aviso=sin-acceso')
        return envoltorio
    return decorador


def api_permiso(*requisitos):
    """
    Protege un endpoint de la API REST JSON.
    401 si no hay sesión; 403 si su perfil no cumple ninguno de los requisitos.
    Sin requisitos, basta con haber iniciado sesión.
    """
    def decorador(vista_func):
        @wraps(vista_func)
        def envoltorio(request, *args, **kwargs):
            usuario = obtener_usuario_actual(request)
            if not usuario:
                return JsonResponse({'error': 'No autenticado. Por favor inicie sesión.'}, status=401)
            if not requisitos or usuario.cumple(*requisitos):
                return vista_func(request, *args, **kwargs)
            return JsonResponse({
                'error': f'Acceso denegado: tu perfil ({usuario.nombre_perfil}) no tiene permiso para esta operación.'
            }, status=403)
        return envoltorio
    return decorador


def api_solo_administrador(vista_func):
    """Protege un endpoint que solo puede usar el perfil Administrador General."""
    @wraps(vista_func)
    def envoltorio(request, *args, **kwargs):
        usuario = obtener_usuario_actual(request)
        if not usuario:
            return JsonResponse({'error': 'No autenticado. Por favor inicie sesión.'}, status=401)
        if usuario.es_administrador:
            return vista_func(request, *args, **kwargs)
        return JsonResponse({'error': 'Acceso denegado: solo el Administrador General puede hacer esto.'}, status=403)
    return envoltorio

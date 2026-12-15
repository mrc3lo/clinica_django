"""
Cabeceras de seguridad adicionales (OWASP A05; ISO/IEC 27001:2022 A.8.26 y A.8.28).

Content-Security-Policy: el navegador solo carga recursos del propio sitio. Así, aunque un texto
malicioso llegara a mostrarse sin escapar, no podría cargar scripts, imágenes ni formularios de
otros orígenes ni enviar datos hacia fuera. Las páginas aún usan JavaScript y estilos embebidos,
por eso se mantiene 'unsafe-inline' en script-src y style-src (riesgo residual documentado).
"""

POLITICA_CSP = '; '.join([
    "default-src 'self'",
    "script-src 'self' 'unsafe-inline'",
    "style-src 'self' 'unsafe-inline'",
    "img-src 'self' data:",
    "font-src 'self'",
    "connect-src 'self'",
    "object-src 'none'",
    "base-uri 'self'",
    "form-action 'self'",
    "frame-ancestors 'none'",
])


class CabecerasSeguridadMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        respuesta = self.get_response(request)
        respuesta.setdefault('Content-Security-Policy', POLITICA_CSP)
        respuesta.setdefault('Permissions-Policy', 'camera=(), microphone=(), geolocation=()')
        return respuesta

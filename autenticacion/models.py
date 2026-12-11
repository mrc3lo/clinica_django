"""
Módulo de Autenticación - Modelo de Usuario Propio
Implementación local sin depender del modelo estándar auth_user de Django.
Permite gestionar cuentas, roles, nombres y contraseñas directamente en nuestra BD SQLite.
"""

from django.db import models
from django.contrib.auth.hashers import make_password, check_password

from .permisos import PERFILES_SISTEMA, normalizar_permisos, todos_los_permisos

# Roles definidos para la Clínica del PC
ROLES_USUARIO = [
    ('admin', 'Administrador General'),
    ('docente', 'Docente Supervisor'),
    ('recepcion', 'Recepción y Atención'),
    ('tecnico', 'Estudiante Técnico de Taller'),
]

class Perfil(models.Model):
    """
    Perfil de acceso: define qué puede hacer cada usuario, por aplicación, con las acciones
    Consultar / Ingresar / Modificar / Eliminar. Los perfiles "del sistema" (Administrador, Docente,
    Recepción y Técnico) vienen creados; el administrador puede editar sus permisos (salvo el suyo)
    y crear perfiles personalizados. Si un perfil se da de baja, sus usuarios pierden el acceso.
    """
    nombre = models.CharField(max_length=60, unique=True, verbose_name="Nombre del perfil")
    descripcion = models.CharField(max_length=250, blank=True, default='', verbose_name="Descripción")
    codigo = models.CharField(max_length=20, unique=True, null=True, blank=True,
                              verbose_name="Código (solo perfiles del sistema)")
    vigente = models.BooleanField(default=True, verbose_name="¿Vigente?")
    permisos = models.JSONField(default=dict, blank=True, verbose_name="Permisos por aplicación")
    creado_en = models.DateTimeField(auto_now_add=True, verbose_name="Creado el")

    class Meta:
        verbose_name = "Perfil de acceso"
        verbose_name_plural = "Perfiles de acceso"
        ordering = ['codigo', 'nombre']

    @property
    def es_sistema(self):
        return bool(self.codigo)

    @property
    def es_admin(self):
        return self.codigo == 'admin'

    @property
    def tipo(self):
        return 'Sistema' if self.es_sistema else 'Personalizado'

    def permisos_efectivos(self):
        return todos_los_permisos() if self.es_admin else normalizar_permisos(self.permisos)

    def puede(self, aplicacion, accion):
        if not self.vigente:
            return False
        return self.es_admin or accion in (self.permisos or {}).get(aplicacion, [])

    @classmethod
    def del_sistema(cls, codigo):
        """El perfil del sistema que corresponde a un rol (lo crea si aún no existe)."""
        base = PERFILES_SISTEMA.get(codigo) or PERFILES_SISTEMA['tecnico']
        codigo = codigo if codigo in PERFILES_SISTEMA else 'tecnico'
        perfil, _ = cls.objects.get_or_create(codigo=codigo, defaults={
            'nombre': base['nombre'], 'descripcion': base['descripcion'], 'permisos': base['permisos']})
        return perfil

    def __str__(self):
        return self.nombre


class Usuario(models.Model):
    """
    Tabla propia de usuarios en SQLite para el control de acceso del sistema.
    """
    nombre_usuario = models.CharField(
        max_length=50, 
        unique=True, 
        verbose_name="Nombre de Usuario"
    )
    contrasena = models.CharField(
        max_length=128, 
        verbose_name="Contraseña (Hash de seguridad)"
    )
    nombre_completo = models.CharField(
        max_length=150, 
        verbose_name="Nombre Completo"
    )
    correo = models.EmailField(
        blank=True, 
        default='', 
        verbose_name="Correo Electrónico"
    )
    rol = models.CharField(
        max_length=20, 
        choices=ROLES_USUARIO, 
        default='tecnico', 
        verbose_name="Rol en la Clínica"
    )
    perfil = models.ForeignKey(
        Perfil,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name='usuarios',
        verbose_name="Perfil de acceso"
    )
    telefono = models.CharField(
        max_length=25, 
        blank=True, 
        default='', 
        verbose_name="Teléfono Celular"
    )
    activo = models.BooleanField(
        default=True, 
        verbose_name="¿Cuenta Activa?"
    )
    fecha_creacion = models.DateTimeField(
        auto_now_add=True, 
        verbose_name="Fecha de Registro"
    )

    class Meta:
        verbose_name = "Usuario de la Clínica"
        verbose_name_plural = "Usuarios de la Clínica"
        ordering = ['nombre_completo']

    def save(self, *args, **kwargs):
        # Todo usuario tiene un perfil: si no se indica, se usa el del sistema que corresponde a su rol.
        # Con un perfil del sistema, el rol queda alineado con él (los personalizados conservan el rol base).
        if self.perfil_id is None:
            self.perfil = Perfil.del_sistema(self.rol)
        elif self.perfil.codigo:
            self.rol = self.perfil.codigo
        super().save(*args, **kwargs)

    def puede(self, aplicacion, accion):
        """True si el perfil del usuario permite esa acción en esa aplicación (ver autenticacion/permisos.py)."""
        perfil = self.perfil if self.perfil_id else None
        if perfil is None:
            if self.rol == 'admin':
                return True
            return accion in PERFILES_SISTEMA.get(self.rol, {}).get('permisos', {}).get(aplicacion, [])
        return perfil.puede(aplicacion, accion)

    def cumple(self, *requisitos):
        """True si cumple al menos uno de los requisitos 'aplicacion:accion'."""
        return any(self.puede(*r.split(':')) for r in requisitos)

    @property
    def es_administrador(self):
        return bool(self.perfil_id and self.perfil.es_admin) or (not self.perfil_id and self.rol == 'admin')

    @property
    def nombre_perfil(self):
        return self.perfil.nombre if self.perfil_id else self.get_rol_display()

    def fijar_contrasena(self, clave_plana):
        """Encripta la contraseña con hash seguro para guardarla en la BD"""
        self.contrasena = make_password(clave_plana)

    def verificar_contrasena(self, clave_plana):
        """Valida si la contraseña ingresada coincide con la almacenada"""
        # Las contraseñas SIEMPRE se comparan contra su hash (OWASP A02 / A07): no existe comparación en texto plano
        return check_password(clave_plana, self.contrasena)

    @property
    def username(self):
        """Compatibilidad con templates"""
        return self.nombre_usuario

    def get_full_name(self):
        """Retorna el nombre completo del usuario"""
        return self.nombre_completo

    def a_diccionario(self):
        """Convierte los datos del usuario en un diccionario para la API REST JSON"""
        return {
            'id': self.id,
            'nombre_usuario': self.nombre_usuario,
            'nombre_completo': self.nombre_completo,
            'correo': self.correo,
            'rol': self.rol,
            'rol_legible': self.nombre_perfil,
            'perfil': {'id': self.perfil_id, 'nombre': self.nombre_perfil,
                       'descripcion': self.perfil.descripcion if self.perfil_id else ''},
            'permisos': self.perfil.permisos_efectivos() if self.perfil_id else {},
            'es_admin': self.es_administrador,
            'es_docente': self.rol in ['docente', 'admin'],
            'es_recepcion': self.rol in ['recepcion', 'admin'],
            'es_tecnico': self.rol in ['tecnico', 'admin'],
        }

    def __str__(self):
        return f"{self.nombre_completo} ({self.nombre_usuario}) — {self.nombre_perfil}"

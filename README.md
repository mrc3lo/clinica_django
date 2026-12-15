# 🖥️ Sistema de Gestión — Clínica del PC INACAP (Django + API REST + RBAC)

> **Asignatura:** Fundamentos de Hardware y Software / Ingeniería de Software (TI3043)  
> **Sede:** INACAP San Pedro de la Paz  
> **Profesor:** Pablo Pesce Sánchez  
> **Tecnologías:** Python 3.13, Django 6.1, SQLite, HTML5, CSS3, JavaScript (Fetch API REST)

---

## 🔐 1. Control de Acceso por Roles (RBAC)

El sistema implementa una **matriz de permisos estricta** según el documento de levantamiento y diseño del proyecto:

| Módulo / Ruta | Paso Operativo | Administrador (`admin`) | Docente Supervisor (`docente`) | Recepción (`recepcion`) | Alumno Técnico (`tecnico1`) | Público General |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: |
| **Pre-inscripción** (`/preinscripcion/`) | Paso 1 (QR) | ✅ | 🔄 *(Va a Panel)* | 🔄 *(Va a Recepción)* | ❌ *(Redirige a Taller)* | ✅ *(Sin Login)* |
| **Recepción** (`/recepcion/`) | Paso 2 (asigna al técnico) | ✅ | ❌ | ✅ | ❌ | ❌ |
| **Mesa de Taller** (`/taller/`) | Pasos 3 a 5 | ✅ | ❌ | ❌ | ✅ | ❌ |
| **Equipos por Estudiante** (`/estudiantes/`) | Supervisión | ✅ | ✅ | ❌ | ❌ | ❌ |
| **Retiro y Cierre** (`/entrega/`) | Pasos 6 a 9 | ✅ | ❌ | ❌ | ✅ | ❌ |
| **Métricas y Reportes** (`/metricas/`) | Transversal | ✅ | ✅ | ❌ | ❌ | ❌ |
| **Panel de Control** (`/`) | General | ✅ | ✅ *(Exclusivo)* | 🔄 *(Va a Recepción)* | 🔄 *(Va a Taller)* | ❌ |

### ¿Cómo funciona la seguridad?
1. **Autenticación Local Propia:** No depende de `django.contrib.admin` ni de `auth.User`. Se utiliza la tabla propia `Usuario` en SQLite y el almacenamiento directo en `request.session`.
2. **Decoradores en Backend:** Las vistas en `portal/views.py` utilizan el decorador `@roles_permitidos([...])` definido en `autenticacion/decoradores.py`. Si un usuario intenta forzar la URL a una sección no autorizada, el sistema lo **devuelve automáticamente a su área de trabajo** con un aviso breve (ya no se muestra una pantalla de módulo restringido).
3. **Seguridad en la API REST:** Los endpoints críticos (`/api/ordenes/<id>/listo/`, `/api/ordenes/<id>/entrega/`) verifican el rol del usuario autenticado en la sesión y retornan código `403 Forbidden` si no tiene los privilegios requeridos.
4. **Barra de Navegación Dinámica:** `AppUtils.renderHeader()` en `static/js/app.js` solo muestra los botones y enlaces correspondientes al rol de la sesión activa, junto al nombre del usuario y su insignia de rol.
5. **Redirección Inteligente tras el Login:** Al iniciar sesión, el usuario es dirigido directamente a su lugar de trabajo:
   - Técnico ➔ `/taller/`
   - Recepción ➔ `/recepcion/`
   - Docente ➔ `/` (Panel Principal con Supervisión y Calidad)
   - Administrador ➔ `/` (Panel Principal con acceso universal)

---

## 🏗️ 2. Estructura Modular del Proyecto

```text
clinica_django/
├── manage.py                          # Gestor de comandos de Django
├── db.sqlite3                         # Base de datos relacional local
├── RESUMEN_SESION.md                  # Bitácora y guía rápida para retomar el trabajo
├── config/                            # Configuración global del proyecto
│   ├── settings.py                    # Ajustes principales (sin django.contrib.admin)
│   ├── urls.py                        # Enrutador general de rutas
│   └── wsgi.py
│
├── autenticacion/                     # MÓDULO 1: Gestión de usuarios y roles propios
│   ├── models.py                      # Modelo propio Usuario (admin, docente, recepcion, tecnico)
│   └── decoradores.py                 # Decorador @roles_permitidos y helpers de sesión
│
├── gestion/                           # MÓDULO 2: Entidades del negocio (Base de Datos)
│   ├── models.py                      # Propietario, Dispositivo, OrdenServicio, ItemChecklist, Observacion...
│   ├── tests.py                       # Pruebas automatizadas de RBAC, Login y ciclo de vida (6 tests OK)
│   └── management/commands/
│       └── poblar_datos.py            # Comando para sembrar datos iniciales de prueba
│
├── api/                               # MÓDULO 3: Endpoints REST (Controladores JSON)
│   ├── views.py                       # Vistas de autenticación local, CRUD de órdenes, checklists y métricas
│   └── urls.py                        # Rutas bajo el prefijo /api/...
│
├── portal/                            # MÓDULO 4: Vistas Web (Frontend)
│   ├── views.py                       # Vistas protegidas con decoradores de rol
│   └── urls.py                        # Rutas web (/ , /preinscripcion/ , /taller/ , etc.)
│
├── static/                            # Archivos Estáticos Independientes
│   ├── css/
│   │   ├── main.css                   # Variables de color, tipografía y layout general
│   │   ├── components.css             # Botones, tarjetas, modales, badges y tablas
│   │   └── login.css                  # Estilo exclusivo de la pantalla de acceso
│   └── js/
│       ├── api_cliente.js             # Cliente JavaScript que consume la API REST (Fetch)
│       └── app.js                     # Validaciones de RUT chileno, toasts y barra superior RBAC
│
└── templates/                         # Plantillas HTML
    ├── login.html                     # Pantalla de inicio de sesión con chips de roles
    ├── acceso_denegado.html           # Pantalla 403 amigable para roles no autorizados
    ├── index.html                     # Panel de control con tarjetas habilitadas según rol
    ├── preinscripcion.html            # Portal público móvil para escanear QR (Paso 1)
    ├── recepcion.html                 # Recepción de entrada (Pasos 2-3) [Recepción y Admin]
    ├── taller.html                    # Tablero Kanban (Pasos 4-5) [Técnico, Docente y Admin]
    ├── entrega.html                   # Retiro y Encuesta (Pasos 7-9) [Recepción y Admin]
    └── metricas.html                  # Consola estadística [Docente y Admin]
```

---

## 🚀 3. Instrucciones de Puesta en Marcha

```bash
# 1. Entrar a la carpeta del proyecto
cd /Users/marcelodiazflores/Desktop/ingenieria_de_software/clinica_del_pc/clinica_django

# 2. Iniciar el servidor local
python3 manage.py runserver
```

Abre en tu navegador:
- [http://127.0.0.1:8000/](http://127.0.0.1:8000/)

---

## 🔑 4. Cuentas para Probar los Roles

| Perfil | Usuario | Contraseña | Módulos a los que puede entrar |
| :--- | :--- | :--- | :--- |
| **Administrador** | `admin` | `admin123` | **Acceso total a todo el sistema y al panel `/admin/`** |
| **Docente Supervisor** | `docente` | `docente123` | **Dashboard, Equipos por Estudiante y Métricas** |
| **Recepción** | `recepcion` | `recepcion123` | **Recepción, Retiro/Entrega y Dashboard** |
| **Alumno Técnico** | `tecnico1` | `tecnico123` | **Mesa de Trabajo en Taller y Checklists únicamente** |

---

## 🧪 5. Pruebas Automatizadas

Para validar que la matriz de roles y permisos opera al 100%:
```bash
python3 manage.py test
```
Salida esperada:
```text
Ran 57 tests - OK
```

---

## 🗂️ 6. Administración y Carga Masiva por CSV

Ruta: `/administracion/` (menú **Administración**).

- **Usuarios:** sube un CSV con `nombre_usuario;nombre_completo;correo;rol;telefono;contrasena`. Roles permitidos: `docente` y `tecnico`. Los usuarios que ya existen se omiten; si no hay contraseña se genera una clave inicial y se puede descargar un CSV con las claves.
- **Checklists:** sube un CSV con `tipo_servicio;codigo;descripcion`. La lista de cada servicio incluido **reemplaza** a la anterior y se aplica a las **órdenes nuevas** (las existentes no cambian). Sin plantilla cargada se usa el catálogo por defecto.
- Ambas cargas muestran una **vista previa** antes de guardar. Cada pantalla ofrece una plantilla CSV descargable (la de checklists trae la lista vigente).

Instalación rápida: `pip install -r requirements.txt`, luego `python manage.py migrate` y `python manage.py poblar_datos`.

## 🔧 7. Flujo de trabajo vigente (Recepción → Técnico → Docente → Técnico)

1. **Pre-inscripción (cliente o Recepción en Registro Express):** datos del titular y del equipo, los **servicios que solicita** y la falla que observa. No se piden accesorios.
2. **Recepción:** recepciona el equipo y **asigna al técnico** (obligatorio; se puede cambiar hasta que el técnico inicie). Una orden se recepciona una sola vez. Recepción ya no hace la inspección visual.
3. **Técnico (solo ve los equipos que Recepción le asignó):**
   - ve la **observación del cliente** (falla reportada),
   - hace la **inspección visual previa** (marcas físicas que el equipo ya trae; obligatoria para marcarlo listo),
   - verifica **si el equipo enciende** y registra el **número de serie**,
   - hace la **toma de síntomas** (lista de síntomas frecuentes + texto libre),
   - **confirma los servicios con el cliente** (puede ajustarlos): recién ahí se habilita el checklist,
   - completa el **checklist** (si un punto falla debe indicar por qué),
   - deja **sugerencias** para el cliente y la **bitácora** se arma sola como resumen,
   - al terminar, **marca el equipo como listo para entrega**: solo se permite con los servicios confirmados y el **checklist completo** (los ítems con falla cuentan como revisados).
4. **Docente:** ya **no firma ningún V°B°**. Supervisa: revisa los equipos de cada estudiante, su bitácora y la alerta de hallazgo legal.
5. **Retiro y cierre (técnico):** llamada al cliente, **prueba junto a él (ese es el visto bueno final, queda con fecha)**, retiro por terceros y **cierre de la ficha** (estado "Entregado Conforme"). El cierre solo se registra aquí.
6. **Encuesta de satisfacción:** al cerrar la ficha se envía **al correo del cliente** (una sola por cliente, cuando cierra su último equipo en proceso). El cliente responde desde un enlace personal (`/encuesta/<código>/`), sin iniciar sesión, y solo una vez.

**Correo:** en desarrollo el correo se imprime en la consola del servidor (y el modal de cierre muestra el enlace de la encuesta para la demostración). Para enviar correos reales configurar las variables `CLINICA_EMAIL_*` (ver `.env.example`).

**Menú:** barra lateral izquierda fija; en pantallas angostas se pliega a un botón de menú.

## 🎓 8. Perfil Docente

El docente solo ve **Panel**, **Estudiantes** y **Métricas**. No firma visto bueno: el visto bueno es la prueba conjunta del técnico con el cliente al entregar. En **Estudiantes** (`/estudiantes/`) revisa los equipos que atendió cada estudiante técnico, con su estado, fallas y bitácora. No accede a Pre-inscripción, Recepción, Taller ni Retiro y Cierre (este último es drecepción de recepción: llamada al titular, prueba de entrega y encuesta). Su panel muestra únicamente los módulos que le corresponden.


## 🛡️ 9. Seguridad (OWASP Top 10)

- **Variables de entorno** (ver `.env.example`): `CLINICA_DEBUG` (1 = desarrollo, valor por defecto), `CLINICA_SECRET_KEY` (obligatoria con `CLINICA_DEBUG=0`) y `CLINICA_ALLOWED_HOSTS`. Los accesos de demostración del login solo aparecen en modo desarrollo; las cuentas de este README son solo de prueba.
- **API:** todos los endpoints exigen sesión y rol (el público solo puede crear una pre-inscripción, siempre en estado `Preinscrito`). El técnico recibe el RUT enmascarado desde el servidor.
- **CSRF:** toda petición que modifica datos envía el token en la cabecera `X-CSRFToken` (lo agrega `ClinicaAPI.cabeceras()`).
- **Validación en servidor:** RUT (módulo 11), teléfono, correo, estados, nota 1-5 y largos máximos (`gestion/validadores.py`).
- **Login:** bloqueo temporal tras 5 intentos fallidos, sesión regenerada al entrar, cookies HttpOnly y SameSite, contraseñas solo con hash.
- **Bitácora de seguridad:** logger `clinica` (logins fallidos, bloqueos, cambios de estado, V°B°, entregas).
- **Cabeceras (informe N°4):** `Content-Security-Policy` y `Permissions-Policy` en todas las respuestas (`config/seguridad.py`). Los contadores de intentos de login y de la encuesta pública usan una caché en base de datos compartida entre procesos (la tabla se crea con `python manage.py migrate`); la encuesta limita 60 solicitudes por IP cada 10 minutos. HSTS incluye subdominios (`CLINICA_HSTS_SUBDOMINIOS`); el preload queda apagado (`CLINICA_HSTS_PRELOAD`).
- Pruebas: `gestion/tests_seguridad.py` y `gestion/tests_correcciones_n4.py`. Revisión de despliegue: `CLINICA_DEBUG=0 CLINICA_SECRET_KEY=... python manage.py check --deploy`.

## 📅 10. Ediciones anuales de la Clínica del PC

La Clínica es una actividad anual, así que los datos se separan por **edición** (un año = una "Clínica del PC 2026", "Clínica del PC 2027"...).

- Cada edición guarda sus **equipos, checklists, bitácoras y encuestas**. Los clientes y los usuarios se conservan entre años.
- Solo hay **una edición abierta (activa)** a la vez: recibe los equipos nuevos y su numeración (`CLI-PC-<año>-0001`). Las ediciones **cerradas** son de **solo lectura**.
- Todo el personal tiene un **selector de año** en el menú lateral para consultar ediciones anteriores. Las métricas, el taller, Estudiantes, etc. muestran el año elegido.
- Los **checklists son de cada año** (varían un poco): se cargan por CSV en la edición activa, y al crear un año nuevo se pueden copiar los del anterior.
- La **encuesta de satisfacción es una por cliente y por año**.
- **Administración → Clínicas por año** (solo `admin`): crear la edición del nuevo año, cerrarla (si quedan equipos en proceso se pueden pasar a "En Custodia"), reabrirla y **exportar a Excel**.
- **Exportación a Excel (`.xlsx`):** hojas Resumen, Equipos, Checklists, Bitácora y Encuestas. Por defecto sale **anonimizado** (sin RUT, nombres, teléfonos, correos ni comentarios de encuestas); se pueden incluir los datos personales marcando una casilla, y queda registrado en la bitácora de seguridad. Requiere la librería `openpyxl` (`pip install -r requirements.txt`).
- Los datos que ya existían quedan repartidos automáticamente en una edición por año de ingreso.


---

## 🔐 11. Perfiles y permisos (Administración → Perfiles y permisos)

- El acceso ya no depende de roles fijos: cada usuario tiene un **perfil**, y cada perfil tiene permisos por aplicación con las acciones **Consultar / Ingresar / Modificar / Eliminar** (solo las que tienen sentido en cada una).
- Vienen creados los perfiles del sistema **Administrador General, Docente Supervisor, Recepción y Atención y Estudiante Técnico de Taller**, con los mismos permisos que tenían los roles. El Administrador General tiene acceso total y no se puede editar; los demás se pueden editar o dar de baja, pero no eliminar.
- Se pueden crear **perfiles personalizados** (por ejemplo, "Ayudante de taller"), partiendo de los permisos de otro perfil.
- **Dar de baja** un perfil deja a sus usuarios sin acceso (también las sesiones abiertas). Un perfil personalizado solo se elimina si no tiene usuarios.
- En **Usuarios** se cambia el perfil de cada persona y se activa o desactiva su cuenta.
- Protecciones: nadie modifica su propio perfil ni su propia cuenta, y solo el Administrador General asigna o quita el perfil de Administrador.
- El menú, la página de inicio y cada endpoint de la API se calculan con los permisos (`autenticacion/permisos.py`). Permisos destacados: **"Equipos de todos los técnicos"** (sin él, la persona solo ve los equipos que tiene asignados) y **"Datos personales"** (sin él, el RUT se ve enmascarado y no se puede exportar con datos personales).
- La carga de usuarios por CSV sigue usando `rol` (`docente` o `tecnico`): reciben ese perfil del sistema.

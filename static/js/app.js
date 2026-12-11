/* ==============================================================================
   APP UTILS — ESTILO INSTITUCIONAL INACAP (ROJO, BLANCO Y NEGRO)
   Formateo de RUT, badges de estado sobrios, barra superior limpia y alertas.
   ============================================================================== */

window.AppUtils = {
  // Limpia el RUT dejando solo números y dígito verificador
  cleanRut(rut) {
    return typeof rut === 'string' ? rut.replace(/[^0-9kK]/g, '').toUpperCase() : '';
  },

  // Formatea un RUT chileno con puntos y guion (ej: 18.452.910-6)
  formatRut(rut) {
    let clean = this.cleanRut(rut);
    if (clean.length < 2) return clean;
    let cuerpo = clean.slice(0, -1);
    let dv = clean.slice(-1);
    let formatted = "";
    while (cuerpo.length > 3) {
      formatted = "." + cuerpo.slice(-3) + formatted;
      cuerpo = cuerpo.slice(0, -3);
    }
    return cuerpo + formatted + "-" + dv;
  },

  // Validador matemático de RUT Chileno usando el algoritmo Módulo 11
  validateRut(rut) {
    let clean = this.cleanRut(rut);
    if (clean.length < 8 || clean.length > 9) return false;
    let cuerpo = clean.slice(0, -1);
    let dv = clean.slice(-1);
    
    let suma = 0;
    let multiplo = 2;
    for (let i = 1; i <= cuerpo.length; i++) {
      let index = multiplo * parseInt(clean.charAt(cuerpo.length - i), 10);
      suma += index;
      multiplo = multiplo < 7 ? multiplo + 1 : 2;
    }
    let dvEsperado = 11 - (suma % 11);
    dvEsperado = dvEsperado === 11 ? "0" : dvEsperado === 10 ? "K" : dvEsperado.toString();
    return dvEsperado === dv;
  },

  // Generador de etiquetas con diseño sobrio y punto indicador sutil
  getStatusBadge(estado) {
    const mapaEstados = {
      'Preinscrito': { clase: 'badge-preinscrito', texto: 'Pre-inscrito (QR)' },
      'Recepcionado': { clase: 'badge-recepcionado', texto: 'Recepcionado' },
      'En Taller': { clase: 'badge-taller', texto: 'En Taller Técnico' },
      'Pausado': { clase: 'badge-pausado', texto: 'Pausado / Traspaso' },
      'Listo para Entrega': { clase: 'badge-listo', texto: 'Listo para Entrega' },
      'Entregado Conforme': { clase: 'badge-entregado', texto: 'Entregado Conforme' },
      'En Custodia': { clase: 'badge-custodia', texto: 'En Custodia / Pañol' }
    };
    const item = mapaEstados[estado] || { clase: 'badge-custodia', texto: estado };
    return `<span class="badge ${item.clase}"><span style="width:6px; height:6px; border-radius:50%; background-color:currentColor; display:inline-block; opacity:0.85;"></span>${item.texto}</span>`;
  },

  // Notificaciones Toast sobrias
  showToast(mensaje, tipo = 'success') {
    let contenedor = document.getElementById('toast-container');
    if (!contenedor) {
      contenedor = document.createElement('div');
      contenedor.id = 'toast-container';
      contenedor.style.cssText = 'position:fixed;top:20px;right:24px;z-index:9999;display:flex;flex-direction:column;gap:10px;pointer-events:none;';
      document.body.appendChild(contenedor);
    }

    const toast = document.createElement('div');
    const colorBorde = tipo === 'danger' ? '#D3122A' : tipo === 'warning' ? '#F59E0B' : '#111827';

    toast.style.cssText = `
      background: #121214;
      color: #FFFFFF;
      padding: 12px 18px;
      border-radius: 6px;
      font-size: 0.85rem;
      font-weight: 600;
      letter-spacing: -0.01em;
      border-left: 4px solid ${colorBorde};
      box-shadow: 0 10px 25px rgba(0, 0, 0, 0.25);
      opacity: 0;
      transform: translateY(-10px);
      transition: all 0.22s ease;
      display: flex;
      align-items: center;
      gap: 10px;
      pointer-events: auto;
    `;
    toast.innerHTML = `<span>${mensaje}</span>`;
    contenedor.appendChild(toast);

    setTimeout(() => {
      toast.style.opacity = '1';
      toast.style.transform = 'translateY(0)';
    }, 10);

    setTimeout(() => {
      toast.style.opacity = '0';
      toast.style.transform = 'translateY(-8px)';
      setTimeout(() => toast.remove(), 250);
    }, 3200);
  },

  // Barra de progreso de la orden: 6 fases que resumen los 9 pasos del proceso
  renderProgreso(estado, faseForzada) {
    const fases = ['Pre-inscripción', 'Recepción', 'Taller', 'Prueba con el cliente', 'Cierre'];
    // Fase actual según el estado de la orden (5 = todo terminado); faseForzada permite fijarla a mano
    const faseActual = faseForzada ?? {
      'Preinscrito': 0,
      'Recepcionado': 1,
      'En Taller': 2,
      'Pausado': 2,
      'Listo para Entrega': 3,
      'En Custodia': 3,
      'Entregado Conforme': 5
    }[estado] ?? 0;

    return `<div class="progreso-orden" title="Estado: ${estado}">` + fases.map((nombre, i) => {
      const clase = i < faseActual ? 'hecho' : (i === faseActual ? 'actual' : '');
      return `<div class="progreso-paso ${clase}"><div class="progreso-punto">${i < faseActual ? '&#10003;' : i + 1}</div>${nombre}</div>`;
    }).join('') + '</div>';
  },

  // Ventana de confirmación (reemplaza al confirm() del navegador). Retorna una promesa true/false.
  confirmar(mensaje, opciones = {}) {
    const { titulo = 'Confirmar acción', textoOk = 'Confirmar', textoCancelar = 'Cancelar' } = opciones;
    return new Promise(resolver => {
      const fondo = document.createElement('div');
      fondo.className = 'modal-overlay active';
      fondo.style.zIndex = '2000';
      fondo.innerHTML = `
        <div class="modal-content" style="max-width:440px;" role="dialog" aria-modal="true">
          <div class="modal-header"><h3 class="modal-title"></h3></div>
          <p class="confirmar-mensaje" style="font-size:0.92rem; line-height:1.5; color:var(--text-secondary);"></p>
          <div class="modal-footer" style="display:flex; justify-content:flex-end; gap:0.5rem;">
            <button class="btn btn-outline btn-sm" data-r="0"></button>
            <button class="btn btn-primary btn-sm" data-r="1"></button>
          </div>
        </div>`;
      // textContent evita inyectar HTML con datos de la base de datos
      fondo.querySelector('.modal-title').textContent = titulo;
      fondo.querySelector('.confirmar-mensaje').textContent = mensaje;
      fondo.querySelector('[data-r="0"]').textContent = textoCancelar;
      fondo.querySelector('[data-r="1"]').textContent = textoOk;

      const alTeclear = e => { if (e.key === 'Escape') cerrar(false); };
      const cerrar = respuesta => {
        document.removeEventListener('keydown', alTeclear);
        fondo.remove();
        resolver(respuesta);
      };
      fondo.addEventListener('click', e => {
        if (e.target === fondo) return cerrar(false);
        const boton = e.target.closest('[data-r]');
        if (boton) cerrar(boton.dataset.r === '1');
      });
      document.addEventListener('keydown', alTeclear);
      document.body.appendChild(fondo);
      fondo.querySelector('[data-r="1"]').focus();
    });
  },

  // Selector de servicios (varias opciones con casillas). Se usa en pre-inscripción y recepción.
  SERVICIOS: [
    { nombre: 'Mantención Física', detalle: 'Limpieza de ventiladores, cambio de pasta térmica' },
    { nombre: 'Mantención Lógica', detalle: 'Optimización, limpieza de malware y temporales' },
    { nombre: 'Formateo', detalle: 'Formateo e instalación de sistema operativo' }
  ],

  renderSelectorServicios(contenedorId, seleccionados = []) {
    const cont = document.getElementById(contenedorId);
    cont.innerHTML = '';
    cont.classList.add('selector-servicios');
    this.SERVICIOS.forEach(serv => {
      const etiqueta = document.createElement('label');
      etiqueta.className = 'servicio-opcion';
      const casilla = document.createElement('input');
      casilla.type = 'checkbox';
      casilla.value = serv.nombre;
      casilla.checked = seleccionados.includes(serv.nombre);
      casilla.addEventListener('change', () => etiqueta.classList.toggle('marcado', casilla.checked));
      etiqueta.classList.toggle('marcado', casilla.checked);
      const texto = document.createElement('span');
      const titulo = document.createElement('strong');
      titulo.textContent = serv.nombre;
      const detalle = document.createElement('small');
      detalle.textContent = serv.detalle;
      texto.append(titulo, detalle);
      etiqueta.append(casilla, texto);
      cont.appendChild(etiqueta);
    });
  },

  leerServicios(contenedorId) {
    return [...document.querySelectorAll(`#${contenedorId} input:checked`)].map(c => c.value);
  },

  // Texto "Mantención Física + Formateo" a partir de una orden
  textoServicios(orden) {
    return (orden.servicios && orden.servicios.length ? orden.servicios : [orden.tipoServicio]).join(' + ');
  },

  escapar(texto) {
    return String(texto ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  },

  // Síntomas frecuentes que el técnico marca al tomar los síntomas del equipo (misma lista que el servidor)
  SINTOMAS: [
    'No enciende',
    'Enciende pero no da imagen',
    'Muy lento',
    'Se calienta en exceso',
    'Ruidos o ventilador fuerte',
    'Se apaga o reinicia solo',
    'Pantalla con fallas',
    'Teclado o touchpad con fallas',
    'Batería no carga o dura poco',
    'Sin internet o WiFi',
    'Virus o publicidad emergente',
    'Pantallazo azul o errores del sistema',
    'Almacenamiento lleno',
    'Puertos USB no funcionan'
  ],

  // Cómo va la encuesta de satisfacción del cliente (una por cliente, se envía a su correo)
  textoEncuesta(orden) {
    const estado = orden.encuestaEstado;
    if (estado === 'Respondida') return `Respondida (${orden.encuesta ? orden.encuesta.nota : '-'}/5)`;
    return {
      'Enviada': 'Enviada al correo del cliente',
      'Sin correo': 'No se envió: el cliente no tiene correo registrado',
      'Error': 'No se pudo enviar el correo',
      'Pendiente': 'Se enviará al cerrar el último equipo del cliente'
    }[estado] || 'Aún no corresponde';
  },

  // Texto del estado de encendido (null = todavía no lo verifica el técnico)
  textoEncendido(valor) {
    if (valor === null || valor === undefined) return 'Sin verificar';
    return valor ? 'Sí enciende' : 'No enciende';
  },

  // Pide un texto en una ventana propia (reemplaza al prompt() del navegador).
  // Retorna el texto escrito, o null si la persona cancela.
  pedirTexto(titulo, mensaje, opciones = {}) {
    const { textoOk = 'Guardar', textoCancelar = 'Cancelar', valorInicial = '', obligatorio = true, placeholder = '' } = opciones;
    return new Promise(resolver => {
      const fondo = document.createElement('div');
      fondo.className = 'modal-overlay active';
      fondo.style.zIndex = '2000';
      fondo.innerHTML = `
        <div class="modal-content" style="max-width:480px;" role="dialog" aria-modal="true">
          <div class="modal-header"><h3 class="modal-title"></h3></div>
          <p class="pedir-mensaje" style="font-size:0.88rem; color:var(--text-secondary); margin-bottom:0.75rem; line-height:1.45;"></p>
          <textarea class="form-control pedir-texto" rows="3"></textarea>
          <div class="pedir-error" style="display:none; color:var(--inacap-rojo); font-size:0.8rem; font-weight:600; margin-top:0.4rem;">Este dato es obligatorio.</div>
          <div class="modal-footer" style="display:flex; justify-content:flex-end; gap:0.5rem;">
            <button class="btn btn-outline btn-sm" data-r="0"></button>
            <button class="btn btn-primary btn-sm" data-r="1"></button>
          </div>
        </div>`;
      fondo.querySelector('.modal-title').textContent = titulo;
      fondo.querySelector('.pedir-mensaje').textContent = mensaje;
      const caja = fondo.querySelector('.pedir-texto');
      caja.placeholder = placeholder;
      caja.value = valorInicial;
      fondo.querySelector('[data-r="0"]').textContent = textoCancelar;
      fondo.querySelector('[data-r="1"]').textContent = textoOk;

      const alTeclear = e => { if (e.key === 'Escape') cerrar(null); };
      const cerrar = valor => {
        document.removeEventListener('keydown', alTeclear);
        fondo.remove();
        resolver(valor);
      };
      const aceptar = () => {
        const texto = caja.value.trim();
        if (obligatorio && !texto) {
          fondo.querySelector('.pedir-error').style.display = 'block';
          caja.style.borderColor = 'var(--inacap-rojo)';
          caja.focus();
          return;
        }
        cerrar(texto);
      };
      fondo.addEventListener('click', e => {
        if (e.target === fondo) return cerrar(null);
        const boton = e.target.closest('[data-r]');
        if (boton) boton.dataset.r === '1' ? aceptar() : cerrar(null);
      });
      document.addEventListener('keydown', alTeclear);
      document.body.appendChild(fondo);
      caja.focus();
      caja.select();
    });
  },

  // Bitácora: resumen automático de todo lo registrado en la orden (no son notas manuales)
  renderResumenBitacora(orden) {
    const e = t => this.escapar(t);
    const items = Object.entries(orden.checklists || {}).map(([codigo, v]) => ({ codigo, ...v }));
    const cuenta = r => items.filter(i => i.res === r).length;
    const revisados = items.filter(i => i.res !== 'PENDIENTE').length;
    const fallas = items.filter(i => i.res === 'FALLA');
    const observaciones = orden.observaciones || [];
    const esEvento = o => o.texto.startsWith('[PAUSA') || o.texto.startsWith('[ENVÍO') || o.texto.startsWith('[LISTO') || o.texto.startsWith('[HALLAZGO');
    const traspasos = observaciones.filter(esEvento);
    const notas = observaciones.filter(o => !esEvento(o));
    const d = orden.dispositivo || {};

    const filas = [
      ['Equipo', `${e(d.tipo)} ${e(d.marca)} ${e(d.modelo)}`],
      ['Observación del cliente', e(orden.fallaReportada || 'Sin descripción')],
      ['Servicios', e(this.textoServicios(orden)) + (orden.serviciosConfirmados
        ? ' <span style="color:var(--gris-medio);">(confirmados con el cliente)</span>'
        : ' <span style="color:var(--inacap-rojo);">(por confirmar)</span>')],
      ['Técnico', e(orden.tecnicoAsignado || 'Sin asignar')],
      ['N° de serie', e(d.numeroSerie || 'Sin registrar')],
      ['Encendido', e(this.textoEncendido(orden.encendidoInicial))],
      ['Síntomas', ((orden.sintomas && orden.sintomas.length) || orden.sintomasDetalle)
        ? e([...(orden.sintomas || []), orden.sintomasDetalle].filter(Boolean).join(' · ')) : 'Sin registrar'],
      ['Checklist', items.length
        ? `${revisados} de ${items.length} revisados — OK: ${cuenta('OK')} · Falla: ${cuenta('FALLA')} · N/A: ${cuenta('NO_APLICA')} · Pendientes: ${cuenta('PENDIENTE')}`
        : 'Sin checklist'],
      ['Estado', this.getStatusBadge(orden.estado)]
    ];

    let html = `<div style="display:grid; grid-template-columns:minmax(90px,130px) 1fr; gap:0.35rem 0.85rem; font-size:0.84rem; align-items:start;">
      ${filas.map(([k, v]) => `<div style="color:var(--gris-medio); font-weight:700;">${k}</div><div>${v}</div>`).join('')}
    </div>`;

    if (fallas.length) {
      html += `<div style="margin-top:0.85rem; font-size:0.84rem;"><strong style="color:var(--inacap-rojo);">Fallas detectadas (${fallas.length})</strong>
        <ul style="margin:0.35rem 0 0; padding-left:1.1rem; line-height:1.55;">
          ${fallas.map(f => `<li><strong>${e(f.codigo)}</strong> ${e(f.desc)}<br><span style="color:var(--text-secondary);">Motivo: ${e(f.motivo || 'Sin motivo registrado')}</span></li>`).join('')}
        </ul></div>`;
    }
    if (orden.sugerencias) {
      html += `<div style="margin-top:0.85rem; font-size:0.84rem;"><strong>Sugerencias para el cliente</strong>
        <div style="margin-top:0.25rem; line-height:1.5; color:var(--text-secondary);">${e(orden.sugerencias)}</div></div>`;
    }
    if (orden.estado === 'Entregado Conforme') {
      const retiro = orden.retiro || {};
      html += `<div style="margin-top:0.85rem; font-size:0.84rem;"><strong>Cierre</strong>
        <div style="margin-top:0.25rem; line-height:1.5; color:var(--text-secondary);">
          Visto bueno: prueba conjunta del técnico y el cliente${orden.pruebaConjunta ? ` (${e(orden.pruebaConjunta)})` : ''}<br>
          ${orden.vistoBuenoDocente ? `V°B° docente (proceso anterior): ${e(orden.vistoBuenoDocente.docente)}<br>` : ''}
          ${retiro.terceroRetira ? `Retiró un tercero: ${e(retiro.nombreTercero)}` : 'Retiró el titular'} · Encuesta: ${e(this.textoEncuesta(orden))}
        </div></div>`;
    }
    if (traspasos.length) {
      html += `<div style="margin-top:0.85rem; font-size:0.84rem;"><strong>Eventos del proceso (${traspasos.length})</strong>
        <ul style="margin:0.35rem 0 0; padding-left:1.1rem; line-height:1.55;">
          ${traspasos.map(t => `<li>${e(t.fecha)} — ${e(t.autor)}: ${e(t.texto)}</li>`).join('')}
        </ul></div>`;
    }
    if (notas.length) {
      html += `<div style="margin-top:0.85rem; font-size:0.84rem;"><strong>Notas anteriores</strong>
        <ul style="margin:0.35rem 0 0; padding-left:1.1rem; line-height:1.55;">
          ${notas.map(n => `<li>${e(n.fecha)} — ${e(n.autor)} [${e(n.criticidad)}]: ${e(n.texto)}</li>`).join('')}
        </ul></div>`;
    }
    return html;
  },

  // Manejo de Modales
  openModal(modalId) {
    const modal = document.getElementById(modalId);
    if (modal) modal.classList.add('active');
  },

  closeModal(modalId) {
    const modal = document.getElementById(modalId);
    if (modal) modal.classList.remove('active');
  },

  // Sesión en navegador
  getUsuarioEnSesion() {
    try {
      const raw = sessionStorage.getItem('clinica_usuario_activo');
      return raw ? JSON.parse(raw) : null;
    } catch (e) {
      return null;
    }
  },

  guardarUsuarioEnSesion(usuario) {
    try {
      sessionStorage.setItem('clinica_usuario_activo', JSON.stringify(usuario));
    } catch (e) {}
  },

  // Permisos del perfil del usuario: puede('taller', 'M') -> true/false (C=Consultar, I=Ingresar, M=Modificar, E=Eliminar)
  puede(aplicacion, accion = 'C', usuario = null) {
    const u = usuario || this.getUsuarioEnSesion();
    if (!u) return false;
    if (u.es_admin) return true;
    return !!(u.permisos && (u.permisos[aplicacion] || []).includes(accion));
  },

  // Menú lateral fijo: queda a la izquierda de la ventana y no se mueve al bajar por la página
  renderHeader(claveActiva) {
    this._claveActiva = claveActiva;
    const usuario = this.getUsuarioEnSesion();
    const nombre = usuario ? (usuario.nombre_completo || usuario.nombre_usuario) : '';
    const rolLegible = usuario ? (usuario.rol_legible || usuario.rol) : '';
    const enlace = (clave, href, texto) =>
      `<li class="nav-item"><a href="${href}" class="${claveActiva === clave ? 'active' : ''}">${texto}</a></li>`;

    // El menú se arma con los permisos del perfil: cada sección aparece solo si el perfil la puede consultar
    let enlacesNav = '';
    if (usuario) {
      const p = (app, acc = 'C') => this.puede(app, acc, usuario);
      const soloSuyos = !p('equipos_todos');
      enlacesNav = [
        p('panel') && enlace('dashboard', '/', 'Panel'),
        p('preinscripcion', 'I') && enlace('pre', '/preinscripcion/', soloSuyos ? 'Pre-inscripción' : '1. Pre-inscripción'),
        p('recepcion') && enlace('rec', '/recepcion/', soloSuyos ? 'Recepción' : '2. Recepción'),
        p('taller') && enlace('tal', '/taller/', soloSuyos ? 'Mi Mesa de Taller' : '3-5. Taller'),
        p('entrega') && enlace('ent', '/entrega/', soloSuyos ? 'Retiro y Cierre' : '6-9. Retiro y Cierre'),
        p('estudiantes') && enlace('est', '/estudiantes/', 'Estudiantes'),
        p('metricas') && enlace('met', '/metricas/', 'Métricas'),
        (p('clinicas') || p('usuarios') || p('perfiles') || p('checklists')) && enlace('adm', '/administracion/', 'Administración')
      ].filter(Boolean).join('');
    } else {
      enlacesNav = enlace('pre', '/preinscripcion/', 'Pre-inscripción QR') + enlace('login', '/login/', 'Ingresar al Sistema');
    }

    const bloqueUsuario = usuario ? `
      <div class="sidebar-usuario">
        <div class="sidebar-usuario-nombre">${this.escapar(nombre)}</div>
        <div class="sidebar-usuario-rol">${this.escapar(rolLegible)}</div>
        <button onclick="ClinicaAPI.logout()" class="btn btn-outline btn-sm btn-block">Salir</button>
      </div>
    ` : `
      <div class="sidebar-usuario">
        <a href="/login/" class="btn btn-primary btn-sm btn-block">Ingresar</a>
      </div>
    `;

    // La página reserva el espacio del menú a la izquierda
    document.body.classList.add('con-sidebar');
    // El selector de año se llena apenas la página inserte el menú
    if (usuario) setTimeout(() => this.cargarSelectorClinica(), 0);

    return `
    <button class="sidebar-toggle" id="sidebar-toggle" aria-label="Abrir menú" aria-controls="sidebar" aria-expanded="false" onclick="AppUtils.alternarMenu()">&#9776;</button>
    <div class="sidebar-fondo" id="sidebar-fondo" onclick="AppUtils.alternarMenu(false)"></div>
    <aside class="sidebar" id="sidebar" aria-label="Menú principal">
      <a href="/" class="brand sidebar-brand">
        <span class="brand-badge">INACAP</span>
        <div>
          <span class="brand-title">Clínica del PC</span>
          <span class="brand-subtitle">San Pedro de la Paz • TI3043</span>
        </div>
      </a>
      ${usuario ? '<div class="sidebar-clinica" id="sidebar-clinica"></div>' : ''}
      <nav>
        <ul class="nav-links">
          ${enlacesNav}
        </ul>
      </nav>
      ${bloqueUsuario}
    </aside>
    `;
  },

  // Selector del año (edición de la Clínica del PC) que el usuario está viendo
  async cargarSelectorClinica() {
    const caja = document.getElementById('sidebar-clinica');
    if (!caja) return;
    document.querySelectorAll('.aviso-clinica').forEach(a => a.remove());   // evita avisos repetidos al refrescar
    try {
      const r = await fetch('/api/clinicas/');
      if (!r.ok) return;
      const { clinicas } = await r.json();
      if (!clinicas.length) return;
      const vista = clinicas.find(c => c.seleccionada) || clinicas[0];
      caja.innerHTML = `<label for="selector-clinica">Edición que estás viendo</label>
        <select id="selector-clinica" class="form-control">${clinicas.map(c =>
          `<option value="${c.id}" ${c.seleccionada ? 'selected' : ''}>${this.escapar(c.nombre)} — ${c.estado === 'Activa' ? 'activa' : 'cerrada'}</option>`).join('')}</select>`;
      document.getElementById('selector-clinica').addEventListener('change', async e => {
        await fetch('/api/clinicas/seleccionar/', { method: 'POST', headers: ClinicaAPI.cabeceras(), body: JSON.stringify({ id: Number(e.target.value) }) });
        window.location.reload();
      });

      // Avisos arriba de la página: edición cerrada (solo lectura) o sin edición abierta
      const principal = document.querySelector('.main-content');
      const avisos = [];
      if (vista.estado === 'Cerrada') avisos.push(`Estás viendo la <strong>${this.escapar(vista.nombre)}</strong>, que está cerrada: solo puedes consultarla.`);
      if (!clinicas.some(c => c.estado === 'Activa')) avisos.push('No hay una Clínica del PC abierta: no se pueden registrar equipos nuevos hasta que el administrador abra la edición del año.');
      if (principal && avisos.length) {
        const aviso = document.createElement('div');
        aviso.className = 'aviso-clinica';
        aviso.innerHTML = avisos.join('<br>');
        principal.prepend(aviso);
      }
    } catch (e) { /* sin selector: la página sigue funcionando */ }
  },

  // En pantallas angostas el menú se abre y cierra con el botón de arriba a la izquierda
  alternarMenu(abrir) {
    const menu = document.getElementById('sidebar');
    if (!menu) return;
    const mostrar = typeof abrir === 'boolean' ? abrir : !menu.classList.contains('abierto');
    menu.classList.toggle('abierto', mostrar);
    document.getElementById('sidebar-fondo').classList.toggle('visible', mostrar);
    document.getElementById('sidebar-toggle').setAttribute('aria-expanded', String(mostrar));
  },

  renderFooter() {
    return `
    <footer class="footer">
      <div style="max-width: 1240px; margin: 0 auto; display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 0.75rem;">
        <div style="font-weight: 700; letter-spacing: -0.01em;">Clínica del PC — Universidad Tecnológica de Chile INACAP</div>
        <div style="font-size: 0.76rem; color: #9CA3AF;">Sede San Pedro de la Paz • Asignatura TI3043 • Plataforma Local Django</div>
      </div>
    </footer>
    `;
  }
};

// Sincronización automática de sesión
(async function inicializarSesionUsuario() {
  try {
    const res = await ClinicaAPI.getUsuarioActual();
    if (res.autenticado && res.usuario) {
      // Si el administrador cambió los permisos del perfil, el menú se vuelve a dibujar con los nuevos
      const antes = JSON.stringify((AppUtils.getUsuarioEnSesion() || {}).permisos || null);
      AppUtils.guardarUsuarioEnSesion(res.usuario);
      const lugar = document.getElementById('nav-placeholder');
      if (lugar && AppUtils._claveActiva !== undefined && antes !== JSON.stringify(res.usuario.permisos || null)) {
        lugar.innerHTML = AppUtils.renderHeader(AppUtils._claveActiva);
      }
    } else {
      sessionStorage.removeItem('clinica_usuario_activo');
    }
  } catch (e) {}
})();

// Aviso breve cuando el sistema devolvió al usuario a su área de trabajo (?aviso=sin-acceso)
document.addEventListener('DOMContentLoaded', () => {
  const params = new URLSearchParams(window.location.search);
  if (params.get('aviso') === 'sin-acceso') {
    AppUtils.showToast('Esa sección no corresponde a tu perfil. Te devolvimos a tu área de trabajo.', 'warning');
    params.delete('aviso');
    const resto = params.toString();
    history.replaceState(null, '', window.location.pathname + (resto ? '?' + resto : ''));
  }
});

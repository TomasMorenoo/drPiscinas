// Solo el 31/12/2026: recuerda activar las notificaciones a quien no las tiene en este dispositivo
(function () {
    const hoy = new Date();
    if (hoy.getFullYear() !== 2026 || hoy.getMonth() !== 11 || hoy.getDate() !== 31) return;
    if (location.pathname.startsWith('/recorrido')) return;
    const hay = 'Notification' in window && 'PushManager' in window && 'serviceWorker' in navigator;
    const iphone = /iPhone|iPad|iPod/.test(navigator.userAgent);
    if (hay ? Notification.permission === 'granted' : !iphone) return;
    try {
        if (sessionStorage.getItem('recordar_avisos')) return;
        sessionStorage.setItem('recordar_avisos', '1');
    } catch (e) { return; }

    const BLOQUEADAS = 'Están bloqueadas en este dispositivo. Entrá a los ajustes del celular o del navegador, buscá esta app y permití las notificaciones.';
    const puede = hay && Notification.permission !== 'denied';
    const texto = !hay ? 'En iPhone, primero instalá la app: abrila en Safari, tocá Compartir y "Agregar a inicio". Después entrá desde ese ícono.'
        : puede ? 'Así te enterás de los avisos importantes aunque tengas la app cerrada.' : BLOQUEADAS;

    const capa = document.createElement('div');
    capa.id = 'recordarAvisos';
    capa.dataset.cartel = '';
    capa.setAttribute('role', 'dialog');
    capa.setAttribute('aria-label', 'Recordá activar las notificaciones');
    capa.style.cssText = 'position:fixed;inset:0;z-index:5000;background:rgba(8,10,30,.6);display:flex;align-items:center;justify-content:center;padding:20px;';
    capa.innerHTML = '<div class="bg-white text-dark rounded-4 shadow-lg text-center p-4" style="max-width:380px;width:100%;">' +
        '<div style="font-size:3rem;line-height:1;">🔔</div>' +
        '<h5 class="fw-bold mt-3 mb-2">Recordá activar las notificaciones</h5>' +
        '<p class="text-muted mb-4"></p>' +
        (puede ? '<button type="button" class="btn btn-primary fw-bold w-100 py-2 mb-2" data-activar>Activar</button>' : '') +
        `<button type="button" class="btn ${puede ? 'btn-link text-muted' : 'btn-primary fw-bold py-2'} w-100" data-cerrar>${puede ? 'Ahora no' : 'Entendido'}</button></div>`;
    const p = capa.querySelector('p');
    p.textContent = texto;
    capa.querySelector('[data-cerrar]').addEventListener('click', () => {
        capa.remove();
        document.dispatchEvent(new Event('cartel:cerrado'));
    });
    capa.querySelector('[data-activar]')?.addEventListener('click', async ev => {
        const b = ev.currentTarget, permiso = await Notification.requestPermission();
        // El inicio termina de registrar el dispositivo
        if (permiso === 'granted') { location.href = '/'; return; }
        if (permiso === 'denied') { p.textContent = BLOQUEADAS; b.remove(); }
    });
    document.body.appendChild(capa);
})();

// Saludo de año nuevo: del 1 al 15 de enero, hasta que el usuario lo cierra
(function () {
    const datos = document.currentScript.dataset, anio = datos.anio, clave = 'feliz_anio_' + datos.usuario;
    const hoy = new Date();
    // Sin conexión puede abrirse una página guardada de otro momento
    if (hoy.getMonth() !== 0 || hoy.getDate() > 15 || String(hoy.getFullYear()) !== anio) return;
    if (location.pathname.startsWith('/recorrido')) return;
    const avisar = () => fetch(datos.url, { method: 'POST', headers: { 'X-CSRFToken': datos.csrf } }).catch(() => {});
    try { if (localStorage.getItem(clave) === anio) { avisar(); return; } } catch (e) {}

    const capa = document.createElement('div');
    capa.id = 'felizAnio';
    capa.dataset.cartel = '';
    capa.setAttribute('role', 'dialog');
    capa.setAttribute('aria-label', 'Feliz año nuevo');
    capa.style.cssText = 'position:fixed;inset:0;z-index:5000;background:rgba(8,10,30,.78);transition:opacity .5s;overflow:hidden;';
    capa.innerHTML = '<canvas style="position:absolute;inset:0;width:100%;height:100%;"></canvas>' +
        '<div style="position:absolute;inset:0;display:flex;flex-direction:column;align-items:center;justify-content:center;text-align:center;padding:24px;color:#fff;text-shadow:0 2px 18px rgba(0,0,0,.7);">' +
        '<div style="font-size:clamp(2.2rem,9vw,4.5rem);font-weight:800;line-height:1.1;">¡Feliz año nuevo!</div>' +
        '<div style="font-size:clamp(3rem,14vw,7rem);font-weight:800;color:#ffd75e;line-height:1.1;"></div>' +
        '<div style="margin-top:14px;font-size:1.05rem;">Te deseamos un muy feliz año 🥂</div>' +
        '<button type="button" class="btn btn-light fw-bold px-5 py-2 mt-4 shadow">Cerrar</button></div>';
    capa.children[1].children[1].textContent = anio;
    const boton = capa.querySelector('button');

    let vivo = true;
    boton.addEventListener('click', () => {
        if (!vivo) return;
        vivo = false;
        try { localStorage.setItem(clave, anio); } catch (e) {}
        avisar();
        capa.style.opacity = '0';
        capa.style.pointerEvents = 'none';
        setTimeout(() => { capa.remove(); document.dispatchEvent(new Event('cartel:cerrado')); }, 500);
    });
    document.body.appendChild(capa);

    if (matchMedia('(prefers-reduced-motion: reduce)').matches) return;
    const cv = capa.firstChild, cx = cv.getContext('2d');
    const COLORES = ['#ffd75e', '#ff6b6b', '#4dd0ff', '#7dff9b', '#d59bff', '#ffffff'];
    let chispas = [], proximo = 0, antes = performance.now();
    const fin = antes + 30000;
    const medir = () => { cv.width = innerWidth; cv.height = innerHeight; };
    medir();
    addEventListener('resize', medir);

    function explotar() {
        const x = cv.width * (.12 + Math.random() * .76), y = cv.height * (.1 + Math.random() * .45);
        const color = COLORES[Math.floor(Math.random() * COLORES.length)], fuerza = 90 + Math.random() * 130;
        for (let i = 0; i < 90; i++) {
            const a = Math.random() * Math.PI * 2, v = fuerza * (.3 + Math.random() * .7);
            chispas.push({ x, y, vx: Math.cos(a) * v, vy: Math.sin(a) * v, vida: 1, color });
        }
    }
    function cuadro(t) {
        const dt = Math.min((t - antes) / 1000, .05);
        antes = t;
        if (t > proximo && t < fin) { explotar(); proximo = t + 250 + Math.random() * 350; }
        cx.clearRect(0, 0, cv.width, cv.height);
        chispas = chispas.filter(c => (c.vida -= dt * .7) > 0);
        for (const c of chispas) {
            c.vx *= 1 - dt; c.vy = c.vy * (1 - dt) + 70 * dt;
            c.x += c.vx * dt; c.y += c.vy * dt;
            cx.globalAlpha = c.vida;
            cx.fillStyle = c.color;
            cx.beginPath(); cx.arc(c.x, c.y, 3, 0, 7); cx.fill();
        }
        if (!vivo || (t > fin && !chispas.length)) { removeEventListener('resize', medir); return; }
        requestAnimationFrame(cuadro);
    }
    requestAnimationFrame(cuadro);
})();

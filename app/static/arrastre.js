// Ordenar una lista arrastrando cada fila desde .mover. Las filas llevan data-id.
window.arrastrarFilas = (lista, { alEmpezar, alTerminar }) => {
    if (!lista) return;
    let activo = false;
    lista.addEventListener('pointerdown', ev => {
        const h = ev.target.closest('.mover');
        if (!h || activo || ev.button) return;
        ev.preventDefault();
        const filas = [...lista.children], fila = filas.find(x => x.contains(h)), de = filas.indexOf(fila);
        if (filas.length < 2) return;
        const cajas = filas.map(x => ({ top: x.offsetTop, alto: x.offsetHeight }));
        const paso = cajas[de].alto + cajas[1].top - cajas[0].top - cajas[0].alto;
        const ult = cajas[cajas.length - 1], y0 = ev.clientY + scrollY;
        let y = ev.clientY, a = de, cuadro;
        activo = true;
        alEmpezar();
        h.setPointerCapture(ev.pointerId);
        lista.classList.add('moviendo');
        fila.classList.add('volando');
        if (navigator.vibrate) navigator.vibrate(15);

        const mover = () => {
            const dy = Math.max(cajas[0].top - cajas[de].top, Math.min(y + scrollY - y0, ult.top + ult.alto - cajas[de].top - cajas[de].alto));
            const arriba = cajas[de].top + dy, abajo = arriba + cajas[de].alto;
            const pasa = (b, n) => n < de ? arriba < b.top + b.alto / 2 : n > de && abajo > b.top + b.alto / 2;
            a = de + cajas.reduce((t, b, n) => t + (pasa(b, n) ? Math.sign(n - de) : 0), 0);
            filas.forEach((x, n) => {
                const corre = n === de ? dy : n >= a && n < de ? paso : n <= a && n > de ? -paso : 0;
                x.style.transform = corre ? `translateY(${corre}px)` : '';
            });
        };
        const seguir = () => {
            if (!fila.isConnected) { fin(false); return; }
            const v = y < 100 ? -8 : y > innerHeight - 110 ? 8 : 0;
            if (v) { scrollBy({ top: v, behavior: 'instant' }); mover(); }
            cuadro = requestAnimationFrame(seguir);
        };
        const fin = vale => {
            if (!activo) return;
            activo = false;
            h.onpointermove = h.onpointerup = h.onpointercancel = h.onlostpointercapture = null;
            cancelAnimationFrame(cuadro);
            lista.classList.remove('moviendo');
            fila.classList.remove('volando');
            filas.forEach(x => { x.style.transform = ''; });
            const cambio = vale && a !== de && fila.isConnected;
            if (cambio) {
                filas.splice(a, 0, filas.splice(de, 1)[0]);
                lista.append(...filas);
            }
            alTerminar(cambio ? filas.map(x => +x.dataset.id) : null);
        };
        h.onpointermove = e => { y = e.clientY; mover(); };
        h.onpointerup = e => { y = e.clientY; mover(); fin(true); };
        h.onpointercancel = h.onlostpointercapture = () => fin(false);
        cuadro = requestAnimationFrame(seguir);
    });
};

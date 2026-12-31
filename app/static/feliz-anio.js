// Saludo de año nuevo: del 1 al 15 de enero, hasta que el usuario lo cierra
(function () {
    const datos = document.currentScript.dataset, anio = datos.anio, clave = 'feliz_anio_' + datos.usuario;
    const hoy = new Date();
    // Sin conexión puede abrirse una página guardada de otro momento
    if (hoy.getMonth() !== 0 || hoy.getDate() > 15 || String(hoy.getFullYear()) !== anio) return;
    if (location.pathname.startsWith('/recorrido')) return;
    const avisar = () => fetch(datos.url, { method: 'POST', headers: { 'X-CSRFToken': datos.csrf } }).catch(() => {});
    try { if (localStorage.getItem(clave) === anio) { avisar(); return; } } catch (e) {}

    const quieto = matchMedia('(prefers-reduced-motion: reduce)').matches;
    const CENTRO = 'position:absolute;inset:0;display:flex;flex-direction:column;align-items:center;justify-content:center;text-align:center;padding:24px;color:#fff;text-shadow:0 2px 18px rgba(0,0,0,.8);';
    const capa = document.createElement('div');
    capa.id = 'felizAnio';
    capa.dataset.cartel = '';
    capa.setAttribute('role', 'dialog');
    capa.setAttribute('aria-label', 'Feliz año nuevo');
    capa.style.cssText = 'position:fixed;inset:0;z-index:5000;background:rgba(6,8,24,.88);transition:opacity .5s;overflow:hidden;';
    capa.innerHTML = '<canvas style="position:absolute;inset:0;width:100%;height:100%;"></canvas>' +
        `<div data-saludo style="${CENTRO}visibility:hidden;">` +
        '<div style="font-size:clamp(2.2rem,9vw,4.5rem);font-weight:800;line-height:1.1;">¡Feliz año nuevo!</div>' +
        '<div data-anio style="font-size:clamp(3rem,14vw,7rem);font-weight:800;color:#ffd75e;line-height:1.1;"></div>' +
        '<div style="margin-top:14px;font-size:1.05rem;">Te deseamos un muy feliz año 🥂</div>' +
        '<button type="button" data-cerrar class="btn btn-light fw-bold px-5 py-2 mt-4 shadow">Cerrar</button></div>' +
        `<div data-regalo style="${CENTRO}cursor:pointer;">` +
        '<button type="button" aria-label="Abrir la sorpresa" style="background:none;border:0;padding:0;font-size:6rem;line-height:1;">🎁</button>' +
        '<div style="font-size:1.6rem;font-weight:800;margin-top:18px;">Tenés una sorpresa</div>' +
        '<div style="margin-top:6px;font-size:1.05rem;opacity:.85;">Tocá para abrirla</div></div>';
    const ver = n => capa.querySelector(`[data-${n}]`);
    const saludo = ver('saludo'), regalo = ver('regalo'), cerrar = ver('cerrar');
    ver('anio').textContent = anio;

    let vivo = true, callar = () => {};
    cerrar.addEventListener('click', () => {
        if (!vivo) return;
        vivo = false;
        try { localStorage.setItem(clave, anio); } catch (e) {}
        avisar();
        capa.style.opacity = '0';
        capa.style.pointerEvents = 'none';
        callar();
        setTimeout(() => { capa.remove(); document.dispatchEvent(new Event('cartel:cerrado')); }, 500);
    });
    document.body.appendChild(capa);

    if (quieto) { regalo.remove(); saludo.style.visibility = ''; return; }

    regalo.firstChild.animate([{ transform: 'rotate(-6deg) scale(1)' }, { transform: 'rotate(6deg) scale(1.08)' }],
        { duration: 550, direction: 'alternate', iterations: Infinity, easing: 'ease-in-out' });
    // El navegador solo deja sonar después de un toque: el show empieza con ese toque
    regalo.addEventListener('click', async () => {
        const c = regalo.firstChild.getBoundingClientRect();
        const sonido = crearSonido();
        callar = sonido.callar;
        await Promise.race([sonido.listo, new Promise(ok => setTimeout(ok, 200))]);
        if (!vivo) return;
        regalo.remove();
        saludo.style.visibility = '';
        saludo.animate([{ opacity: 0, transform: 'scale(.6)' }, { opacity: 1, transform: 'scale(1.06)', offset: .7 }, { opacity: 1, transform: 'none' }],
            { duration: 700, easing: 'ease-out' });
        // Un doble toque no tiene que cerrarlo sin querer
        cerrar.style.pointerEvents = 'none';
        setTimeout(() => { cerrar.style.pointerEvents = ''; }, 900);
        show(sonido, c.left + c.width / 2, c.top + c.height / 2);
    }, { once: true });

    function crearSonido() {
        const nada = () => {};
        let a;
        try { a = new AudioContext(); } catch (e) { return { listo: null, callar: nada, subir: nada, explotar: nada, chispa: nada }; }
        const tasa = a.sampleRate, VOLUMEN = .7;
        const buffer = (canales, dura, f) => {
            const b = a.createBuffer(canales, Math.round(tasa * dura), tasa);
            for (let c = 0; c < canales; c++) {
                const d = b.getChannelData(c);
                for (let i = 0; i < d.length; i++) d[i] = f(i / tasa);
            }
            return b;
        };
        const azar = () => Math.random() * 2 - 1;
        const ruido = buffer(1, 3, azar);

        const mezcla = a.createGain(), limite = a.createWaveShaper();
        const eco = a.createConvolver(), ecoTono = a.createBiquadFilter(), ecoVol = a.createGain();
        // Tope suave en vez de un compresor: el compresor del navegador apaga el primer estallido
        mezcla.gain.value = VOLUMEN / 3;
        limite.curve = Float32Array.from({ length: 2049 }, (_, i) => .92 * Math.tanh(3 * (i / 1024 - 1)));
        // Eco de cielo abierto: el retumbe que queda después de cada explosión
        eco.buffer = buffer(2, 2.4, t => azar() * Math.exp(-t * 2.6) * (t < .03 ? t / .03 : 1));
        ecoTono.type = 'lowpass';
        ecoTono.frequency.value = 900;
        ecoVol.gain.value = .55;
        mezcla.connect(limite).connect(a.destination);
        mezcla.connect(eco).connect(ecoTono).connect(ecoVol).connect(limite);

        const forma = (g, t, dura, volumen, ataque) => {
            g.gain.setValueAtTime(.0001, t);
            g.gain.exponentialRampToValueAtTime(volumen, t + ataque);
            g.gain.exponentialRampToValueAtTime(.0001, t + dura);
        };
        const lugar = lado => { const p = a.createStereoPanner(); p.pan.value = lado; p.connect(mezcla); return p; };
        function soplo(fin, t, dura, volumen, ataque, tipo, desde, hasta, q) {
            const n = a.createBufferSource(), f = a.createBiquadFilter(), g = a.createGain();
            n.buffer = ruido;
            f.type = tipo;
            f.Q.value = q || .7;
            f.frequency.setValueAtTime(desde, t);
            f.frequency.exponentialRampToValueAtTime(hasta, t + dura);
            forma(g, t, dura, volumen, ataque);
            n.connect(f).connect(g).connect(fin);
            n.start(t, Math.random() * 1.5, dura);
        }
        function tono(fin, t, dura, volumen, ataque, tipo, desde, hasta) {
            const o = a.createOscillator(), g = a.createGain();
            o.type = tipo;
            o.frequency.setValueAtTime(desde, t);
            o.frequency.exponentialRampToValueAtTime(hasta, t + dura);
            forma(g, t, dura, volumen, ataque);
            o.connect(g).connect(fin);
            o.start(t);
            o.stop(t + dura);
            return o;
        }
        const suena = () => a.state === 'running';
        // Un margen mínimo para que el golpe inicial no se pierda
        const ya = () => a.currentTime + .012;
        return {
            listo: a.resume().catch(nada),
            subir(lado, dura) {
                if (!suena()) return;
                const t = ya(), p = lugar(lado);
                tono(p, t, .16, .5, .004, 'sine', 170, 55);
                soplo(p, t, .12, .3, .003, 'lowpass', 1500, 300);
                soplo(p, t, dura, .16, dura * .25, 'bandpass', 700, 2400, 1.5);
                if (Math.random() < .55) {
                    const o = tono(p, t + .05, dura - .05, .05, dura * .3, 'sine', 1000, 2500);
                    const v = a.createOscillator(), vg = a.createGain();
                    v.frequency.value = 24;
                    vg.gain.value = 45;
                    v.connect(vg).connect(o.frequency);
                    v.start(t);
                    v.stop(t + dura);
                }
            },
            explotar(lado, tam) {
                if (!suena()) return;
                const t = ya(), p = lugar(lado);
                soplo(p, t, .07, .8 * tam, .001, 'highpass', 1400, 700);
                soplo(p, t, .9 + tam * .4, 1.3 * tam, .003, 'lowpass', 1900, 80);
                tono(p, t, .22, .8 * tam, .002, 'triangle', 330, 70);
                tono(p, t, .6, 1.1 * tam, .004, 'sine', 105, 36);
            },
            chispa(lado) {
                if (suena()) soplo(lugar(lado), ya(), .02 + Math.random() * .03, .15 + Math.random() * .25, .001, 'highpass', 2600, 2000);
            },
            callar() {
                mezcla.gain.setTargetAtTime(0, a.currentTime, .06);
                limite.disconnect();
                const g = a.createGain();
                limite.connect(g).connect(a.destination);
                g.gain.setTargetAtTime(0, a.currentTime, .1);
                setTimeout(() => a.close().catch(nada), 600);
            },
        };
    }

    function show(sonido, x0, y0) {
        const cv = capa.firstChild, cx = cv.getContext('2d');
        const COLORES = [[255, 84, 84], [255, 196, 60], [86, 235, 130], [70, 180, 255], [190, 110, 255], [255, 120, 200], [235, 240, 255]];
        const ORO = [255, 190, 90], BLANCO = [255, 250, 235];
        const DURA = 30, FINAL = 26;
        let ancho, alto, escala;
        const medir = () => {
            const dpr = Math.min(devicePixelRatio || 1, 2);
            ancho = innerWidth;
            alto = innerHeight;
            escala = Math.min(Math.max(Math.min(ancho, alto) / 375, 1), 2);
            cv.width = ancho * dpr;
            cv.height = alto * dpr;
            cx.setTransform(dpr, 0, 0, dpr, 0, 0);
        };
        medir();
        addEventListener('resize', medir);

        const luces = new Map();
        function luz(c) {
            const k = c.join();
            if (!luces.has(k)) {
                const s = document.createElement('canvas'), q = s.getContext('2d'), g = q.createRadialGradient(32, 32, 0, 32, 32, 32);
                s.width = s.height = 64;
                g.addColorStop(0, `rgba(${k},1)`);
                g.addColorStop(.25, `rgba(${k},.45)`);
                g.addColorStop(1, `rgba(${k},0)`);
                q.fillStyle = g;
                q.fillRect(0, 0, 64, 64);
                luces.set(k, s);
            }
            return luces.get(k);
        }
        const uno = l => l[Math.floor(Math.random() * l.length)];
        const entre = (a, b) => a + Math.random() * (b - a);
        const lado = x => Math.max(-1, Math.min(1, (x / ancho - .5) * 1.6));

        let chispas = [], cohetes = [], destellos = [], reloj = 0, proximo = .5, antes = null;
        const chispa = (x, y, vx, vy, color, dura, o) => chispas.push(Object.assign(
            { x, y, vx, vy, color, dura, edad: 0, roce: 1.9, peso: 55, cola: .07, ancho: 1.7, titila: false, cruje: false }, o));

        // Reparte las chispas como una esfera vista de frente
        function esfera(x, y, cuantas, fuerza, color, dura, o) {
            for (let i = 0; i < cuantas; i++) {
                const a = Math.random() * Math.PI * 2, z = Math.random() * 2 - 1, v = fuerza * Math.sqrt(1 - z * z) * entre(.93, 1.05) * escala;
                chispa(x, y, Math.cos(a) * v, Math.sin(a) * v, color, dura * entre(.8, 1.15), o);
            }
        }
        const FORMAS = {
            flor(x, y, c, f) { esfera(x, y, 110, f, c, 1.5); esfera(x, y, 40, f * .45, uno(COLORES), 1.2); },
            sauce(x, y, c, f) { esfera(x, y, 90, f * .95, ORO, 2.6, { roce: 1.7, peso: 75, cola: .2, ancho: 1.4, titila: true }); },
            anillo(x, y, c, f) {
                const giro = Math.random() * Math.PI, chato = entre(.35, .8);
                for (let i = 0; i < 60; i++) {
                    const a = i / 60 * Math.PI * 2, u = Math.cos(a) * f * escala, w = Math.sin(a) * f * chato * escala;
                    chispa(x, y, u * Math.cos(giro) - w * Math.sin(giro), u * Math.sin(giro) + w * Math.cos(giro), c, 1.5);
                }
                esfera(x, y, 50, f * .4, BLANCO, 1.1, { titila: true });
            },
            crujiente(x, y, c, f) { esfera(x, y, 60, f, c, 1.3); esfera(x, y, 60, f * .85, ORO, 1.5, { cruje: true, cola: .04 }); },
        };
        function explotar(x, y, tam) {
            const c = uno(COLORES);
            FORMAS[uno(['flor', 'flor', 'sauce', 'anillo', 'crujiente'])](x, y, c, 290 * tam);
            destellos.push({ x, y, color: c, edad: 0, radio: 190 * tam * escala });
            sonido.explotar(lado(x), tam);
        }
        function lanzar() {
            const x1 = ancho * entre(.14, .86), dura = entre(.6, .95);
            cohetes.push({ x0: x1 + entre(-40, 40), x1, y1: alto * entre(.1, .42), dura, edad: 0, tam: entre(.65, 1) });
            sonido.subir(lado(x1), dura);
        }

        function cuadro(t) {
            if (antes === null) antes = t;
            const dt = Math.min((t - antes) / 1000, .05);
            antes = t;
            reloj += dt;
            if (reloj < DURA && reloj >= proximo) {
                lanzar();
                if (Math.random() < .25) lanzar();
                proximo = reloj + (reloj > FINAL ? entre(.12, .25) : entre(.45, .95));
            }
            cx.globalCompositeOperation = 'source-over';
            cx.clearRect(0, 0, ancho, alto);
            cx.globalCompositeOperation = 'lighter';
            cx.lineCap = 'round';

            destellos = destellos.filter(d => (d.edad += dt) < .35);
            for (const d of destellos) {
                cx.globalAlpha = .55 * (1 - d.edad / .35) ** 2;
                cx.drawImage(luz(d.color), d.x - d.radio, d.y - d.radio, d.radio * 2, d.radio * 2);
            }

            const listos = [];
            cohetes = cohetes.filter(c => {
                c.edad += dt;
                const p = Math.min(c.edad / c.dura, 1), s = 1 - (1 - p) ** 2;
                const x = c.x0 + (c.x1 - c.x0) * s, y = alto + (c.y1 - alto) * s;
                if (p >= 1) { listos.push(c); return false; }
                const px = c.x ?? c.x0, py = c.y ?? alto, pasos = Math.max(2, Math.ceil((py - y) / 7));
                for (let i = 0; i < pasos; i++) {
                    const k = i / pasos;
                    chispa(x + (px - x) * k + entre(-1, 1), y + (py - y) * k, entre(-12, 12), entre(15, 55), ORO, entre(.2, .5), { ancho: .9, cola: .05, titila: true });
                }
                c.x = x;
                c.y = y;
                cx.globalAlpha = .9;
                cx.drawImage(luz(BLANCO), x - 9, y - 9, 18, 18);
                return true;
            });
            for (const c of listos) explotar(c.x1, c.y1, c.tam);

            const crujidos = [];
            chispas = chispas.filter(c => {
                c.edad += dt;
                if (c.edad >= c.dura) { if (c.cruje) crujidos.push(c); return false; }
                const roce = Math.exp(-c.roce * dt), vida = 1 - c.edad / c.dura;
                c.vx *= roce;
                c.vy = c.vy * roce + c.peso * dt;
                c.x += c.vx * dt;
                c.y += c.vy * dt;
                const brillo = Math.min(1, vida * 1.8) * (c.titila && vida < .6 ? entre(.25, 1) : 1), cola = Math.min(c.cola, c.edad);
                cx.globalAlpha = brillo;
                cx.strokeStyle = `rgb(${c.edad < .12 ? BLANCO : c.color})`;
                cx.lineWidth = c.ancho * escala * (.5 + vida * .5);
                cx.beginPath();
                cx.moveTo(c.x - c.vx * cola, c.y - c.vy * cola);
                cx.lineTo(c.x, c.y);
                cx.stroke();
                const r = 5 * c.ancho * escala * (.4 + vida * .6);
                cx.globalAlpha = brillo * .55;
                cx.drawImage(luz(c.color), c.x - r, c.y - r, r * 2, r * 2);
                return true;
            });
            for (const c of crujidos) {
                destellos.push({ x: c.x, y: c.y, color: BLANCO, edad: .15, radio: 11 * escala });
                if (Math.random() < .5) sonido.chispa(lado(c.x));
            }

            if (!vivo || (reloj > DURA && !chispas.length && !cohetes.length && !destellos.length)) {
                removeEventListener('resize', medir);
                return;
            }
            requestAnimationFrame(cuadro);
        }
        explotar(x0, y0, 1);
        lanzar();
        requestAnimationFrame(cuadro);
    }
})();

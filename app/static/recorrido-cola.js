// Cola del recorrido: guarda en el celular las visitas y fotos, y las sube cuando hay señal.
window.RecorridoCola = (() => {
    let userId = null, subiendo = false, base = null;

    function abrir() {
        if (!base) {
            base = new Promise((ok, mal) => {
                const r = indexedDB.open('drp-recorrido', 1);
                r.onupgradeneeded = () => {
                    r.result.createObjectStore('cola', { keyPath: 'uuid' });
                    r.result.createObjectStore('actual', { keyPath: 'user_id' });
                };
                r.onsuccess = () => ok(r.result);
                r.onerror = () => mal(r.error);
            });
            base.catch(() => { base = null; });
        }
        return base;
    }

    async function op(store, modo, f) {
        const db = await abrir();
        return new Promise((ok, mal) => {
            const t = db.transaction(store, modo);
            const r = f(t.objectStore(store));
            t.oncomplete = () => ok(r && r.result);
            t.onerror = t.onabort = () => mal(t.error);
        });
    }

    const avisar = () => window.dispatchEvent(new CustomEvent('recorrido-cola'));
    const lista = async () => (await op('cola', 'readonly', s => s.getAll()))
        .filter(p => p.user_id === userId).sort((a, b) => a.cierre - b.cierre);

    async function agregar(p) {
        await op('cola', 'readwrite', s => s.put(p));
        avisar();
        subir();
    }

    async function descartar(uuid) {
        await op('cola', 'readwrite', s => s.delete(uuid));
        avisar();
    }

    async function _subir() {
        const items = await lista();
        if (!items.length) return;
        const e = await fetch('/recorrido/estado', { headers: { Accept: 'application/json' }, cache: 'no-store' });
        if (e.redirected || !e.ok) return;
        const { csrf, user_id } = await e.json();
        if (user_id !== userId) return;
        for (const p of items) {
            const { fotos, error, ...datos } = p;
            const f = new FormData();
            f.append('datos', JSON.stringify(datos));
            for (const m of ['antes', 'despues', 'motor'])
                if (fotos && fotos[m]) f.append(m, new Blob([fotos[m]], { type: 'image/jpeg' }), m + '.jpg');
            const r = await fetch('/recorrido/parada', { method: 'POST', headers: { 'X-CSRFToken': csrf, Accept: 'application/json' }, body: f });
            const j = await r.json().catch(() => null);
            if (r.ok && j && j.ok) {
                await op('cola', 'readwrite', s => s.delete(p.uuid));
            } else if (j && j.mensaje && (r.status === 409 || r.status === 400) && j.error !== 'sesion_vencida') {
                await op('cola', 'readwrite', s => s.put({ ...p, error: j.mensaje }));
            } else {
                break;
            }
            avisar();
        }
        avisar();
    }

    async function subir() {
        if (subiendo || userId === null || !navigator.onLine) return;
        subiendo = true;
        try {
            if (navigator.locks) await navigator.locks.request('drp-recorrido', { ifAvailable: true }, l => l ? _subir() : null);
            else await _subir();
        } catch (e) {
        } finally {
            subiendo = false;
        }
    }

    function iniciar(id) {
        userId = id;
        if (id === null || !window.indexedDB) return;
        subir();
        window.addEventListener('online', subir);
        document.addEventListener('visibilitychange', () => { if (!document.hidden) subir(); });
        setInterval(subir, 60000);
    }

    return {
        iniciar, lista, agregar, descartar, subir,
        actual: () => op('actual', 'readonly', s => s.get(userId)),
        guardarActual: a => op('actual', 'readwrite', s => s.put({ ...a, user_id: userId })),
        borrarActual: () => op('actual', 'readwrite', s => s.delete(userId)),
    };
})();

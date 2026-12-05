"""Tareas automáticas: cierre del mes anterior (día 1) y recargo por mora (día configurado).

Corren en un hilo que revisa cada minuto y, como respaldo, al abrir el dashboard.
Ambas son idempotentes: anotan el mes ya procesado en Configuracion.
"""
import threading
import time
from datetime import datetime

_lock = threading.Lock()
_iniciado = False


def correr_pendientes():
    from app import db
    from app.routers.dashboard_router import _auto_cerrar_mes_anterior
    from app.services import mora
    with _lock:
        _auto_cerrar_mes_anterior()
        try:
            mora.aplicar()
        except Exception:
            db.session.rollback()


def iniciar(app):
    global _iniciado
    if _iniciado:
        return
    _iniciado = True

    def loop():
        from app import db
        while True:
            try:
                with app.app_context():
                    correr_pendientes()
                    db.session.remove()
            except Exception as e:
                print(f"[tareas] error: {e}")
            time.sleep(max(5, 60 - datetime.now().second))

    threading.Thread(target=loop, daemon=True, name='tareas').start()

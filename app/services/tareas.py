"""Tareas automáticas: cierre del mes anterior (día 1), recargo por mora (día configurado)
aviso de las casas sin hacer (cada noche) de las piletas que quedaron llenando o vaciando
borrado de las fotos viejas y saludo de año nuevo.

Corren en un hilo que revisa cada minuto y, como respaldo, al abrir el dashboard.
Son idempotentes: anotan el mes o el día ya procesado en Configuracion.
"""
import threading
import time
from datetime import datetime

_lock = threading.Lock()
_iniciado = False


def correr_pendientes():
    from app import db
    from app.routers.dashboard_router import _auto_cerrar_mes_anterior
    from app.services import dias_libres, feliz_anio, mora, pendientes, precios, recorrido, rotacion, sin_hacer
    with _lock:
        try:
            precios.actualizar_vigentes()
        except Exception as e:
            db.session.rollback()
            print(f"[tareas] precios programados: {e}")
        _auto_cerrar_mes_anterior()
        try:
            mora.aplicar()
        except Exception as e:
            db.session.rollback()
            print(f"[tareas] recargos: {e}")
        try:
            rotacion.aplicar()
        except Exception as e:
            db.session.rollback()
            print(f"[tareas] rotación de casas: {e}")
        try:
            sin_hacer.cerrar_dia()
        except Exception as e:
            db.session.rollback()
            print(f"[tareas] casas sin hacer: {e}")
        try:
            pendientes.avisar_zonas()
            pendientes.avisar()
        except Exception as e:
            db.session.rollback()
            print(f"[tareas] piletas andando: {e}")
        try:
            recorrido.purgar_fotos()
        except Exception as e:
            db.session.rollback()
            print(f"[tareas] fotos viejas: {e}")
        try:
            dias_libres.avisar()
        except Exception as e:
            db.session.rollback()
            print(f"[tareas] aviso de feriados: {e}")
        try:
            feliz_anio.avisar()
        except Exception as e:
            db.session.rollback()
            print(f"[tareas] feliz año: {e}")


def iniciar(app):
    global _iniciado
    if _iniciado:
        return
    _iniciado = True

    def loop():
        from app import db
        from app.routers.root_router import restaurando
        while True:
            try:
                if not restaurando():
                    with app.app_context():
                        correr_pendientes()
                        try:
                            from app.services import dias_libres
                            dias_libres.actualizar()
                        except Exception as e:
                            db.session.rollback()
                            print(f"[tareas] feriados: {e}")
                        db.session.remove()
            except Exception as e:
                print(f"[tareas] error: {e}")
            time.sleep(max(5, 60 - datetime.now().second))

    threading.Thread(target=loop, daemon=True, name='tareas').start()

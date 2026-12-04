"""Novedades por versión. La primera entrada es la versión actual.
Al subir de versión, agregar una entrada arriba con un resumen breve.
admin=True: el ítem solo lo ven quienes ven montos (no empleados)."""
import re

CHANGELOG = [
    {
        "version": "V2.6.1",
        "fecha": "04/12/2026",
        "items": [
            {"texto": "Las actualizaciones de la base de datos se aplican solas en cada actualización del sistema.", "admin": True},
        ],
    },
    {
        "version": "V2.6.0",
        "fecha": "04/12/2026",
        "items": [
            {"texto": "Promos repetidas: si cargás 10 kg de pastillas se aplican 2 promos (15 kg, 3 promos, etc.)."},
            {"texto": "En el detalle de la visita, los kg que entran en la promo ya no se repiten como productos sueltos."},
            {"texto": "Menú de Configuración más corto: Catálogo (productos, promociones y servicios), Ubicaciones (countries y barrios), Empleados y Cobros y mensajes.", "admin": True},
            {"texto": "Grupos ahora es una pestaña dentro de Clientes.", "admin": True},
            {"texto": "Productos Extra ahora es el botón \"Extras\" del Panel de Control.", "admin": True},
        ],
    },
    {
        "version": "V2.5.1",
        "fecha": "04/12/2026",
        "items": [
            {"texto": "Promos repetidas: si cargás 10 kg de pastillas se aplican 2 promos (15 kg, 3 promos, etc.)."},
        ],
    },
    {
        "version": "V2.5.0",
        "fecha": "04/12/2026",
        "items": [
            {"texto": "Cartel de novedades: al entrar a una versión nueva vas a ver un resumen de lo que cambió."},
        ],
    },
]


def _v(s):
    return tuple(int(x) for x in re.findall(r'\d+', s or ''))


def version_actual():
    return CHANGELOG[0]["version"]


def _clave(user):
    return f"novedades_vista_{user.id}"


def pendientes(user):
    from app.models.configuracion import Configuracion
    visto = Configuracion.get(_clave(user))
    if visto and _v(visto) >= _v(version_actual()):
        return []
    e = CHANGELOG[0]
    ve = user.ve_montos()
    items = [i["texto"] for i in e["items"] if ve or not i.get("admin")]
    return [{"version": e["version"], "fecha": e.get("fecha", ""), "items": items}] if items else []


def marcar_visto(user):
    from app import db
    from app.models.configuracion import Configuracion
    Configuracion.set(_clave(user), version_actual())
    db.session.commit()

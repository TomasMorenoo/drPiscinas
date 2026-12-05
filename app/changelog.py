"""Novedades por versión. La primera entrada es la versión actual.
Al subir de versión, agregar una entrada arriba con un resumen breve.
admin=True: el ítem solo lo ven quienes ven montos (no empleados)."""
import re

CHANGELOG = [
    {
        "version": "V2.10.1",
        "fecha": "05/12/2026",
        "items": [
            {"texto": "Editar visita: vuelven a funcionar el buscador de casas, el selector de productos y los botones para agregar o quitar productos."},
        ],
    },
    {
        "version": "V2.10.0",
        "fecha": "05/12/2026",
        "items": [
            {"texto": "Intereses por mora: el día 11 a las 00:00 se suma un 15% a lo que quedó impago del mes anterior. El % y el día se cambian en Cobros y mensajes > Intereses por mora.", "admin": True},
            {"texto": "Al cobrar a un cliente con recargo te pregunta si pagó el 100% (se perdona el recargo) o con recargo.", "admin": True},
            {"texto": "El dashboard muestra el recargo en cada cliente y los mensajes de WhatsApp lo incluyen.", "admin": True},
            {"texto": "El cierre de mes se hace solo el día 1 a las 00:00.", "admin": True},
        ],
    },
    {
        "version": "V2.9.1",
        "fecha": "04/12/2026",
        "items": [
            {"texto": "Mensajes de WhatsApp: vuelven al formato anterior, con el recordatorio de vencimiento y el total con recargo agregados.", "admin": True},
            {"texto": "El mensaje de grupo también incluye el recordatorio y el total con recargo.", "admin": True},
        ],
    },
    {
        "version": "V2.9.0",
        "fecha": "04/12/2026",
        "items": [
            {"texto": "Mensaje de WhatsApp por casa con nuevo formato: total a pagar, detalle, extras y recordatorio de vencimiento.", "admin": True},
            {"texto": "El mensaje muestra el total con recargo si se paga tarde. El % y el día del recargo se configuran en la plantilla.", "admin": True},
        ],
    },
    {
        "version": "V2.8.1",
        "fecha": "04/12/2026",
        "items": [
            {"texto": "Clientes: \"Eliminados\" pasa a llamarse \"Dados de baja\".", "admin": True},
            {"texto": "Arreglado el menú ⋮ de los clientes dados de baja, que quedaba tapado y no se podía tocar.", "admin": True},
        ],
    },
    {
        "version": "V2.8.0",
        "fecha": "04/12/2026",
        "items": [
            {"texto": "Clientes: menú ⋮ en cada fila con Editar, Pausar y Borrar.", "admin": True},
            {"texto": "Borrar un cliente es lo mismo que darlo de baja: deja de cobrarse y conserva todo su historial. Se ve en \"Dados de baja\" y se puede restaurar.", "admin": True},
            {"texto": "Si volvés a cargar una casa eliminada, podés restaurarla con su historial o empezar de cero.", "admin": True},
            {"texto": "Countries y barrios: menú ⋮ con Editar y Borrar. Si tienen historial se ocultan y se pueden restaurar.", "admin": True},
            {"texto": "El cobro proporcional aplica siempre, sin configurarlo.", "admin": True},
            {"texto": "Stock sin el cartel \"En prueba\" y menú de Configuración con separadores.", "admin": True},
        ],
    },
    {
        "version": "V2.7.0",
        "fecha": "04/12/2026",
        "items": [
            {"texto": "Auditoría → pestaña Versiones: historial de novedades de cada versión.", "admin": True},
        ],
    },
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
    {
        "version": "V2.4.1",
        "fecha": "04/12/2026",
        "items": [
            {"texto": "Los servicios sin precio en el catálogo piden cargar un precio en la visita."},
            {"texto": "Promos automáticas: al cargar 5 kg de pastillas se aplica sola la promo, y al elegir la promo se agregan los productos."},
            {"texto": "Doble visita: solo avisa si las dos visitas comparten productos."},
        ],
    },
    {
        "version": "V2.4.0",
        "fecha": "03/12/2026",
        "items": [
            {"texto": "Servicios: carga de trabajos extra en la visita, desde el catálogo o escribiéndolos (también sin conexión)."},
            {"texto": "Catálogo de servicios con precio sugerido opcional.", "admin": True},
            {"texto": "WhatsApp: sección \"Extras\" con cada servicio y su monto.", "admin": True},
            {"texto": "Dashboard: ícono ⓘ en Productos con el detalle de productos y servicios.", "admin": True},
        ],
    },
    {
        "version": "V2.3.0",
        "fecha": "03/12/2026",
        "items": [
            {"texto": "Cálculo unificado de proporcionales, productos y saldos: dashboard, perfil, WhatsApp y planilla muestran los mismos números.", "admin": True},
        ],
    },
    {
        "version": "V2.2.1",
        "fecha": "02/12/2026",
        "items": [
            {"texto": "Cierre automático del mes anterior al entrar al Panel de Control.", "admin": True},
        ],
    },
    {
        "version": "V2.2.0",
        "fecha": "02/12/2026",
        "items": [
            {"texto": "Botón \"Cobrar este mes\" en altas con proporcional diferido: con proporcional o abono completo.", "admin": True},
            {"texto": "Arreglos en saldos a favor y en meses con pausa.", "admin": True},
        ],
    },
    {
        "version": "V2.1.1",
        "fecha": "12/11/2026",
        "items": [
            {"texto": "Carga de visitas sin conexión, con detección de visitas duplicadas."},
            {"texto": "Orden natural de lotes en casas, dashboard y grupos."},
            {"texto": "Versión del sistema visible en el login."},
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

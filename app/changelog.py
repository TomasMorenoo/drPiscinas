"""Novedades por versión. La primera entrada es la versión actual.
Al subir de versión, agregar una entrada arriba con un resumen breve.
admin=True: el ítem solo lo ven quienes ven montos (no empleados)."""
import re

CHANGELOG = [
    {
        "version": "V2.10.2",
        "fecha": "05/12/2026",
        "items": [
            {"texto": "Pausas más seguras: no se puede reanudar antes de que empiece la pausa ni pausar dos veces el mismo cliente.", "admin": True},
            {"texto": "No se puede pausar un mes que ya tiene pagos, ni empezar una pausa en el mes en que el cliente se reanudó.", "admin": True},
            {"texto": "Deshacer una pausa ya reanudada devuelve todo como estaba, y los meses que dejan de estar pausados se vuelven a cobrar.", "admin": True},
            {"texto": "Reanudar es siempre un día exacto: si reanuda el día 1, ese mes se cobra completo; si es otro día, se cobra proporcional.", "admin": True},
            {"texto": "Pausar y reanudar se ven igual en todos lados: \"Pausado desde octubre 2026 · reanuda el 02/11/2026\". Al pausar podés cargar ya el día en que reanuda.", "admin": True},
            {"texto": "Reanudar desde la lista de clientes ahora deja elegir la fecha.", "admin": True},
            {"texto": "El calendario de reanudar solo deja elegir fechas posteriores al inicio de la pausa.", "admin": True},
        ],
    },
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


# Cartel único para quien nunca vio un cartel de novedades (existen desde V2.5.0; producción venía de V2.1.1).
# Resume todo hasta RESUMEN_HASTA; las versiones posteriores se muestran aparte.
RESUMEN_HASTA = "V2.10.2"
CARTEL_DESDE = "V2.5.0"
RESUMEN = {
    "version": "Novedades",
    "fecha": "desde la V2.1.1",
    "secciones": [
        {"titulo": "Visitas", "items": [
            "Servicios: se pueden cargar trabajos extra en la visita, eligiéndolos del catálogo o escribiéndolos. Funciona también sin conexión.",
            "Si el servicio no tiene precio en el catálogo, la visita pide cargarlo.",
            "Promos automáticas: al cargar los productos de una promo se aplica sola, y al elegir la promo se agregan sus productos.",
            "Promos repetidas: 10 kg de pastillas son 2 promos, 15 kg son 3.",
            "En el detalle de la visita, los kg que entran en la promo ya no se repiten como productos sueltos.",
            "Doble visita: solo avisa si las dos visitas del día comparten productos.",
            "Editar visita: vuelven a funcionar el buscador de casas y los botones de productos.",
        ]},
        {"titulo": "Cobros", "admin": True, "items": [
            "Intereses por mora: el día 11 a las 00:00 se suma un 15% a lo que quedó impago del mes anterior. El % y el día se cambian en Cobros y mensajes → Intereses por mora.",
            "Al cobrar a un cliente con recargo te pregunta si pagó el 100% (se perdona el recargo) o con recargo.",
            "El mes anterior se cierra solo el día 1 a las 00:00.",
            "Botón \"Cobrar este mes\" en las altas con proporcional diferido: con proporcional o abono completo.",
            "El proporcional aplica siempre, sin configurarlo.",
            "Dashboard, perfil, WhatsApp y planilla muestran los mismos números.",
            "Arreglos en saldos a favor y en meses con pausa.",
        ]},
        {"titulo": "WhatsApp", "admin": True, "items": [
            "Recordatorio de vencimiento y total con recargo, en el mensaje por casa y en el de grupo.",
            "Sección \"Extras\" con cada servicio y su monto, y línea de recargo si se aplicó.",
        ]},
        {"titulo": "Clientes", "admin": True, "items": [
            "Menú ⋮ en cada cliente con Editar, Pausar y Borrar.",
            "Borrar es dar de baja: deja de cobrarse y conserva el historial. Se ve en \"Dados de baja\" y se puede restaurar.",
            "Si volvés a cargar una casa borrada, podés restaurarla con su historial o empezar de cero.",
            "Countries y barrios con historial se ocultan al borrarlos y se pueden restaurar.",
            "Pausas más claras y seguras: se pausa desde un mes y se reanuda un día exacto (día 1 = mes completo, otro día = proporcional). No deja reanudar antes del inicio, pausar dos veces ni pausar meses ya pagados.",
        ]},
        {"titulo": "Menú y sistema", "admin": True, "items": [
            "Configuración agrupada en pestañas: Catálogo, Ubicaciones, Empleados y Cobros y mensajes. Grupos ahora es una pestaña dentro de Clientes.",
            "Productos Extra ahora es el botón \"Extras\" del Panel de Control, con el ícono ⓘ que muestra el detalle.",
            "Auditoría → pestaña Versiones con el historial de cambios.",
            "Cartel de novedades como este en cada versión nueva.",
        ]},
    ],
}


def _v(s):
    return tuple(int(x) for x in re.findall(r'\d+', s or ''))


def version_actual():
    return CHANGELOG[0]["version"]


def _clave(user):
    return f"novedades_vista_{user.id}"


def _resumen(ve):
    secs = [{"titulo": s["titulo"], "items": s["items"]} for s in RESUMEN["secciones"] if ve or not s.get("admin")]
    return {"version": RESUMEN["version"], "fecha": RESUMEN["fecha"], "secciones": secs} if secs else None


def pendientes(user):
    from app.models.configuracion import Configuracion
    visto = Configuracion.get(_clave(user))
    if visto and _v(visto) >= _v(version_actual()):
        return []
    ve = user.ve_montos()
    if not visto or _v(visto) < _v(CARTEL_DESDE):
        r = _resumen(ve)
        entradas = [e for e in CHANGELOG if _v(e["version"]) > _v(RESUMEN_HASTA)]
    else:
        r = None
        entradas = CHANGELOG[:1]
    out = []
    for e in entradas:
        items = [i["texto"] for i in e["items"] if ve or not i.get("admin")]
        if items:
            out.append({"version": e["version"], "fecha": e.get("fecha", ""), "items": items})
    if r:
        out.append(r)
    return out


def marcar_visto(user):
    from app import db
    from app.models.configuracion import Configuracion
    Configuracion.set(_clave(user), version_actual())
    db.session.commit()

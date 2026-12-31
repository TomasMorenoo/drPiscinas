"""Cierre del día: guarda qué casas quedaron sin hacer, avisa al administrador y espera su decisión."""
from datetime import date, datetime, time, timedelta
from app import db
from app.models.configuracion import Configuracion
from app.services import dias_libres, pendientes, semana

CLAVE = 'sin_hacer'
CLAVE_AVISO = 'sin_hacer_aviso'


def cerrar_dia():
    """Una vez por día, desde la hora de cierre del recorrido: casas sin hacer y piletas sin frenar. Las casas sin empleado no cuentan."""
    ahora = pendientes.ahora()
    hoy = ahora.date()
    hora = semana.hora_cierre()
    if ahora.hour < hora or Configuracion.get(CLAVE_AVISO) == hoy.isoformat():
        return 0
    casas = {str(i['casa'].id): i['user_id'] for i in semana.del_dia(hoy)['items']
             if not i['hecha'] and i['user_id'] is not None and not i['adelantada']}
    Configuracion.set(CLAVE_AVISO, hoy.isoformat())
    if casas:
        Configuracion.set(CLAVE, {'fecha': hoy.isoformat(), 'casas': casas})
    sin_frenar = pendientes.fin_del_dia(datetime.combine(hoy, time(hora)))
    db.session.commit()
    from app.push_utils import enviar_push_novedades
    n = len(casas)
    titulo = f"Quedaron {n} casas sin hacer" if n > 1 else "Quedó 1 casa sin hacer"
    if sin_frenar:
        t, c = pendientes.resumen(sin_frenar)
        enviar_push_novedades(t, f"{c}\n{titulo}." if casas else c)
        pendientes.avisar_empleados(sin_frenar)
    elif casas:
        enviar_push_novedades(titulo, "Entrá para pasarlas a otro día o dejarlas así.")
    return len(casas)


def pendiente():
    """{fecha, casas, dias, sugerido} si falta decidir; None si no. Lo que se sube tarde sale solo de la lista."""
    g = Configuracion.get(CLAVE)
    if not g:
        return None
    fecha = date.fromisoformat(g['fecha'])
    nombres = {p.id: p.visible for p in semana.personas()}
    casas = [{'id': i['casa'].id, 'nombre': i['casa'].nombre_formateado(), 'motivo': i['motivo'],
              'quien': nombres.get(g['casas'][str(i['casa'].id)], '')}
             for i in semana.del_dia(fecha)['items'] if str(i['casa'].id) in g['casas'] and not i['hecha']]
    if not casas:
        return None
    casas.sort(key=lambda c: c['quien'])
    con_visitas = {d for c in semana.casas_vigentes() for d in semana.dias_de(c)}
    desde = max(date.today(), fecha + timedelta(days=1))
    ultimo = fecha + timedelta(days=14)
    libres = dias_libres.entre(desde, ultimo) if desde <= ultimo else {}
    dias = [d for d in (desde + timedelta(days=n) for n in range((ultimo - desde).days + 1)) if d not in libres][:7]
    return {'fecha': fecha, 'casas': casas, 'dias': dias, 'nombres_dias': semana.DIAS,
            'sugerido': next((d for d in dias if d.weekday() in con_visitas), dias[0] if dias else None)}


def resolver(fecha, casa_ids, a_fecha):
    """a_fecha None: quedan sin hacer hasta su próxima visita."""
    p = pendiente()
    if not p or p['fecha'] != fecha:
        raise semana.ErrorSemana("Eso ya se resolvió. Recargá la página.")
    casas = []
    if a_fecha:
        validas = {c['id'] for c in p['casas']}
        casas = semana.pasar([i for i in casa_ids if i in validas], fecha, a_fecha)
    Configuracion.set(CLAVE, None)
    return casas, len(p['casas'])

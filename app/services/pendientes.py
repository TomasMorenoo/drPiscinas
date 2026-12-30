"""Lo que queda andando en una pileta (llenado, vaciado...): avisos y corte."""
from datetime import date, datetime, time, timedelta
from app import db
from app.models.configuracion import Configuracion
from app.models.pendiente import Pendiente, TipoPendiente
from app.services import semana
from app.utils import registrar_auditoria

HORA_REPASO = 17
MARGEN = timedelta(hours=1)
CLAVE_REPASO = 'pendientes_repaso'


def ahora():
    return datetime.now().replace(microsecond=0)


def tipos():
    return TipoPendiente.query.filter_by(activo=True).order_by(TipoPendiente.id).all()


def guardar_tipo(nombre, corte, tipo=None):
    nombre, corte = (' '.join((x or '').split())[:60] for x in (nombre, corte))
    if not nombre or not corte:
        raise semana.ErrorSemana("Completá los dos textos.")
    if any(t.nombre.lower() == nombre.lower() and t is not tipo for t in tipos()):
        raise semana.ErrorSemana("Esa opción ya existe.")
    if tipo is None:
        tipo = TipoPendiente()
        db.session.add(tipo)
    tipo.nombre, tipo.corte = nombre, corte
    return tipo


def cuando(d):
    dias = (d.date() - date.today()).days
    dia = {0: '', 1: 'mañana ', -1: 'ayer '}.get(dias, d.strftime('el %d/%m '))
    return f"{dia}a la{'' if d.hour == 1 else 's'} {d.strftime('%H:%M')}"


def _hasta(p):
    return f"al terminar {p.casa.country.nombre}" if p.por_zona else cuando(p.hasta)


def _abiertos():
    return Pendiente.query.filter(Pendiente.cerrado_en.is_(None)).order_by(Pendiente.hasta, Pendiente.id)


def dejar(casa, user, visit, lista, desde):
    """lista: [(tipo_id, hasta, por_zona, por_casa)]. Con por_zona se frena al terminar el barrio y hasta es el cierre del día, por si no lo termina.
    Con por_casa lo apaga el dueño o la empleada: queda anotado en la visita, ya cerrado y sin avisos.
    Si eso ya estaba abierto en la casa, se actualiza. No hace commit."""
    out = []
    for tipo_id, hasta, por_zona, por_casa in lista:
        if por_casa:
            hasta = desde
        elif por_zona:
            hora = semana.hora_cierre()
            hasta = datetime.combine(desde.date(), time(hora) if hora < 24 else time(23, 59))
        tipo = db.session.get(TipoPendiente, tipo_id)
        if not tipo:
            raise ValueError("tipo")
        hasta = min(max(hasta, desde), desde + timedelta(days=3))
        p = _abiertos().filter_by(casa_id=casa.id, tipo_id=tipo.id).first()
        if not p:
            p = Pendiente(casa_id=casa.id, tipo_id=tipo.id)
            db.session.add(p)
        p.user_id, p.visit_id, p.desde, p.hasta, p.por_zona, p.por_casa = user.id, visit.id, desde, hasta, por_zona, por_casa
        if por_casa:
            p.avisado, p.cerrado_en = True, desde
            registrar_auditoria(user.username, 'QUEDO_ANDANDO', f"{casa.nombre_formateado()} — {tipo.nombre}, lo apaga el dueño/empleada")
            continue
        p.avisado = hasta <= ahora()
        registrar_auditoria(user.username, 'QUEDO_ANDANDO',
                            f"{casa.nombre_formateado()} — {tipo.nombre}, {'hasta terminar ' + casa.country.nombre if por_zona else 'hasta el ' + hasta.strftime('%d/%m/%Y %H:%M')}")
        out.append(p)
    db.session.flush()
    return out


def frenar(pid, user):
    p = Pendiente.query.filter_by(id=pid).with_for_update().first()
    if not p:
        raise semana.ErrorSemana("Eso ya no está en la lista.")
    if p.cerrado_en:
        quien = p.cerrado_por.visible if p.cerrado_por else 'otro'
        raise semana.ErrorSemana(f"Ya lo marcó {quien} {cuando(p.cerrado_en)}.")
    p.cerrado_en, p.cerrado_por_id = ahora(), user.id
    registrar_auditoria(user.username, 'SE_FRENO', f"{p.casa.nombre_formateado()} — {p.tipo.corte}")
    db.session.commit()
    _push(f"{p.casa.nombre_formateado()}: {p.tipo.corte}", f"Lo marcó {user.visible} {cuando(p.cerrado_en)}.")
    return p


def lista():
    hora = ahora()
    return [{'id': p.id, 'casa_id': p.casa_id, 'casa': p.casa.nombre_formateado(), 'nombre': p.tipo.nombre, 'corte': p.tipo.corte,
             'quien': p.user.visible if p.user else 'otro', 'desde': cuando(p.desde), 'hasta': _hasta(p),
             'vencido': p.hasta <= hora} for p in _abiertos()]


def _push(titulo, cuerpo, user_ids=(), admins=True):
    from app.push_utils import enviar_push_novedades
    enviar_push_novedades(titulo, cuerpo, tuple(user_ids), admins)


def _texto(p):
    quien = p.user.visible if p.user else 'otro'
    falta = 'Había' if p.hasta <= ahora() else 'Hay'
    return f"Lo dejó {quien} {cuando(p.desde)}. {falta} que frenarlo {_hasta(p)}."


def avisar_nuevos(nuevos):
    """Al dejarlo, avisa al administrador. Si subió tarde y ya pasó la hora, también al empleado."""
    for p in nuevos:
        _push(f"{p.casa.nombre_formateado()}: {p.tipo.nombre}", _texto(p), [p.user_id] if p.avisado and p.user_id else ())


def avisar_zonas():
    """Lo que se frena al terminar el barrio: avisa cuando al empleado no le queda ninguna casa ahí ese día."""
    ps = _abiertos().filter(Pendiente.por_zona, ~Pendiente.avisado).with_for_update(skip_locked=True).all()
    if not ps:
        return 0
    hora = ahora()
    faltan = {(i['user_id'], i['casa'].country_id) for i in semana.del_dia(hora.date())['items']
              if i['user_id'] and not (i['hecha'] or i['motivo'] or i['libre'])}
    listos = [p for p in ps if p.desde.date() < hora.date() or (p.user_id, p.casa.country_id) not in faltan]
    for p in listos:
        p.avisado, p.hasta = True, min(p.hasta, hora)
    avisos = [(f"{p.casa.nombre_formateado()}: hay que frenarlo",
               f"Se terminó {p.casa.country.nombre}. {p.tipo.nombre}, lo dejó {p.user.visible if p.user else 'otro'} {cuando(p.desde)}.",
               (p.user_id,) if p.user_id else ()) for p in listos]
    db.session.commit()
    for a in avisos:
        _push(*a)
    return len(avisos)


def _sin_frenar(abiertos, corte):
    """Lo que entra en una alerta general: todo menos lo que se frena en la hora siguiente, que ya suena solo."""
    return [p for p in abiertos if not corte < p.hasta <= corte + MARGEN]


def fin_del_dia(corte):
    """Tercera alerta, junto con el cierre del día. Marca lo vencido como avisado. No hace commit."""
    ps = _sin_frenar(_abiertos().all(), corte)
    for p in ps:
        if p.hasta <= ahora():
            p.avisado = True
    return ps


def avisar_empleados(ps):
    for uid in sorted({p.user_id for p in ps if p.user_id}):
        _push(*resumen([p for p in ps if p.user_id == uid]), (uid,), False)


def avisar():
    """Cada minuto: a la hora que puso el empleado y, a las 17, una alerta con todo lo que sigue andando.
    La tercera, la del fin del día, sale de sin_hacer.cerrar_dia. Si el recorrido cierra a las 17 o antes, esa reemplaza a la de las 17."""
    hora = ahora()
    abiertos = _abiertos().with_for_update(skip_locked=True).all()
    repaso = datetime.combine(hora.date(), time(HORA_REPASO))
    ultima = []
    if semana.hora_cierre() > HORA_REPASO and repaso <= hora < repaso + 2 * MARGEN and Configuracion.get(CLAVE_REPASO) != hora.date().isoformat():
        Configuracion.set(CLAVE_REPASO, hora.date().isoformat())
        ultima = _sin_frenar(abiertos, repaso)
    sueltos = [p for p in abiertos if p.hasta <= hora and not p.avisado and p not in ultima]
    avisos = [(f"{p.casa.nombre_formateado()}: ¿ya se frenó?", f"{p.tipo.nombre}. {_texto(p)}", (p.user_id,) if p.user_id else ())
              for p in sueltos]
    if ultima:
        avisos.append((*resumen(ultima), ()))
    for p in abiertos:
        if p.hasta <= hora:
            p.avisado = True
    db.session.commit()
    for a in avisos:
        _push(*a)
    avisar_empleados(ultima)
    return len(avisos)


def resumen(ps):
    if len(ps) == 1:
        return f"Atención: {ps[0].casa.nombre_formateado()} sigue sin frenar", f"{ps[0].tipo.nombre}. {_texto(ps[0])}"
    return f"Atención: {len(ps)} sin frenar", '\n'.join(f"{p.casa.nombre_formateado()}: {p.tipo.nombre}" for p in ps)

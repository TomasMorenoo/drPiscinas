"""Semana de visitas: qué casas tocan cada día, quién va y cuáles ya se hicieron."""
from datetime import date, timedelta
from sqlalchemy.orm import joinedload
from app import db
from app.models.asignacion import Asignacion, Reemplazo
from app.models.casa import Casa
from app.models.parada import Parada
from app.models.user import User
from app.models.visit import Visit
from app.utils import natural_sort_key

DIAS = ['Lunes', 'Martes', 'Miércoles', 'Jueves', 'Viernes', 'Sábado', 'Domingo']


class ErrorSemana(Exception):
    pass


def dias_de(casa):
    return [int(d) for d in (casa.dia_visita or '').split(',') if d.strip().isdigit() and int(d) < 7]


def casas_vigentes():
    casas = Casa.query.filter(
        Casa.activo.is_(True), Casa.pausado.is_(False), Casa.eliminada.is_(False)
    ).options(joinedload(Casa.country), joinedload(Casa.barrio)).all()
    return sorted(casas, key=natural_sort_key)


def personas():
    return User.query.filter(User.username != 'root', User.rol != 'demo').order_by(User.username).all()


def lunes_de(fecha):
    return fecha - timedelta(days=fecha.weekday())


def semana(lunes, solo_user=None):
    """[{dia, nombre, fecha, items, total, hechas, sin_asignar, faltaron}] de lunes a domingo."""
    fin = lunes + timedelta(days=6)
    fijas, orden = {}, {}
    for a in Asignacion.query.all():
        fijas[a.casa_id, a.dia] = a.user_id
        orden[a.casa_id, a.dia] = a.orden
    paradas = {}
    for p in Parada.query.filter(Parada.fecha.between(lunes, fin)).order_by(Parada.cierre):
        if p.estado == 'no_se_pudo' or p.visit_id:
            paradas[p.casa_id, p.fecha] = p
    cambios = {(r.casa_id, r.fecha): r for r in Reemplazo.query.filter(Reemplazo.fecha.between(lunes, fin))}
    hechas = set(db.session.query(Visit.casa_id, Visit.fecha).filter(
        Visit.fecha.between(lunes, fin),
        db.or_(Visit.observaciones.is_(None), ~Visit.observaciones.in_(['[EXTRA_MANUAL]', '[DEUDA_ANTERIOR]'])),
    ))
    out = [{'dia': d, 'nombre': DIAS[d], 'fecha': lunes + timedelta(days=d), 'items': [], 'faltaron': set()}
           for d in range(7)]
    for casa in casas_vigentes():
        for d in dias_de(casa):
            dia = out[d]
            r = cambios.get((casa.id, dia['fecha']))
            uid = r.user_id if r else fijas.get((casa.id, d))
            if r:
                dia['faltaron'].add(r.de_user_id)
            if solo_user is not None and uid != solo_user:
                continue
            p = paradas.get((casa.id, dia['fecha']))
            hecha = (casa.id, dia['fecha']) in hechas
            dia['items'].append({'casa': casa, 'user_id': uid, 'de_user_id': r.de_user_id if r else None,
                                 'orden': None if r else orden.get((casa.id, d)), 'hecha': hecha,
                                 'minutos': p.minutos if p and hecha else None,
                                 'motivo': p.motivo if p and not hecha else None})
    for dia in out:
        dia['items'].sort(key=lambda i: (i['orden'] is None, i['orden'] or 0))
        dia['total'] = len(dia['items'])
        dia['hechas'] = sum(i['hecha'] for i in dia['items'])
        dia['sin_asignar'] = sum(i['user_id'] is None for i in dia['items'])
    return out


def del_dia(fecha, user_id):
    return semana(lunes_de(fecha), user_id)[fecha.weekday()]


def quien_va():
    """{(casa_id, dia): user_id} de las asignaciones fijas."""
    return {(a.casa_id, a.dia): a.user_id for a in Asignacion.query.all()}


def _persona(user_id):
    u = next((p for p in personas() if p.id == user_id), None)
    if not u:
        raise ErrorSemana("Elegí un empleado válido.")
    return u


def _casa(casa_id):
    c = db.session.get(Casa, casa_id)
    if not c or not c.activo or c.pausado or c.eliminada:
        raise ErrorSemana("Esa casa ya no está activa. Recargá la página.")
    return c


def asignar(casa_ids, dia, user_id):
    """user_id None saca la asignación. Pisa también los cambios por fecha pendientes de ese día."""
    if dia not in range(7):
        raise ErrorSemana("Día inválido.")
    if not casa_ids:
        raise ErrorSemana("Elegí al menos una casa.")
    persona = _persona(user_id) if user_id else None
    casas = [_casa(i) for i in sorted(set(casa_ids))]
    for casa in casas:
        if dia not in dias_de(casa):
            raise ErrorSemana(f"{casa.nombre_formateado()} no se visita los {DIAS[dia].lower()}. Recargá la página.")
    ids = [c.id for c in casas]
    q = Asignacion.query.filter(Asignacion.dia == dia, Asignacion.casa_id.in_(ids))
    ya = {a.casa_id for a in q if persona and a.user_id == persona.id}
    q.filter(Asignacion.casa_id.notin_(ya)).delete(synchronize_session=False)
    for r in Reemplazo.query.filter(Reemplazo.fecha >= date.today(), Reemplazo.casa_id.in_(ids)):
        if r.fecha.weekday() == dia:
            db.session.delete(r)
    if persona:
        db.session.add_all([Asignacion(casa_id=i, dia=dia, user_id=persona.id) for i in ids if i not in ya])
    return casas, persona


def ordenar(dia, user_id, casa_ids):
    """Orden del recorrido que ve el empleado, según casa_ids."""
    pos = {c: n for n, c in enumerate(casa_ids)}
    filas = Asignacion.query.filter(Asignacion.dia == dia, Asignacion.user_id == user_id,
                                    Asignacion.casa_id.in_(list(pos))).all()
    if not filas or len(filas) != len(pos):
        raise ErrorSemana("Las asignaciones cambiaron. Recargá la página.")
    for a in filas:
        a.orden = pos[a.casa_id]


def _poner(casa, quien):
    """Deja la casa con esos días. quien = {dia: user_id o None}. Conserva el orden donde no cambia la persona."""
    antes = {a.dia: a.user_id for a in Asignacion.query.filter_by(casa_id=casa.id)}
    cambian = [d for d in range(7) if antes.get(d) != quien.get(d)]
    casa.dia_visita = ','.join(map(str, sorted(quien))) or None
    if not cambian:
        return
    Asignacion.query.filter(Asignacion.casa_id == casa.id, Asignacion.dia.in_(cambian)).delete(synchronize_session=False)
    for r in Reemplazo.query.filter(Reemplazo.fecha >= date.today(), Reemplazo.casa_id == casa.id):
        if r.fecha.weekday() in cambian:
            db.session.delete(r)
    db.session.add_all([Asignacion(casa_id=casa.id, dia=d, user_id=quien[d]) for d in cambian if quien.get(d)])


def editar_casa(casa_id, quien):
    if any(d not in range(7) for d in quien):
        raise ErrorSemana("Día inválido.")
    casa = _casa(casa_id)
    for u in {u for u in quien.values() if u}:
        _persona(u)
    _poner(casa, quien)
    return casa


def editar_varias(casa_ids, dias, user_id):
    """dias vacío: cada casa mantiene los suyos. user_id 'igual': no cambia quién va; None: sin asignar."""
    dias = sorted(set(dias))
    if any(d not in range(7) for d in dias):
        raise ErrorSemana("Día inválido.")
    if not casa_ids:
        raise ErrorSemana("Elegí al menos una casa.")
    if not dias and user_id == 'igual':
        raise ErrorSemana("Elegí los días o quién va.")
    persona = _persona(user_id) if user_id and user_id != 'igual' else None
    casas = [_casa(i) for i in sorted(set(casa_ids))]
    sin = [c.nombre_formateado() for c in casas if not dias and not dias_de(c)]
    if sin:
        raise ErrorSemana(f"Elegí también los días: {', '.join(sin[:3])}{' y otras' if len(sin) > 3 else ''} no tiene{'n' if len(sin) > 1 else ''} día.")
    fijas = quien_va()
    for casa in casas:
        _poner(casa, {d: fijas.get((casa.id, d)) if user_id == 'igual' else (persona.id if persona else None)
                      for d in dias or dias_de(casa)})
    return casas, persona


def falto(fecha, user_id, van_ids):
    """Reparte las casas sin hacer de quien faltó, en tramos seguidos para que queden cerca."""
    if fecha < date.today():
        raise ErrorSemana("Ese día ya pasó.")
    ausente = _persona(user_id)
    van = [_persona(i) for i in dict.fromkeys(van_ids)]
    dia = semana(lunes_de(fecha))[fecha.weekday()]
    if not van:
        raise ErrorSemana("Elegí quién va.")
    if any(p.id == ausente.id or p.id in dia['faltaron'] for p in van):
        raise ErrorSemana("No podés pasarle casas a alguien que faltó.")
    items = [i for i in dia['items'] if i['user_id'] == ausente.id and not i['hecha']]
    if not items:
        raise ErrorSemana(f"{ausente.username} no tiene casas pendientes ese día.")
    for n, i in enumerate(items):
        destino = van[n * len(van) // len(items)]
        r = Reemplazo.query.filter_by(fecha=fecha, casa_id=i['casa'].id).first()
        if r:
            r.user_id = destino.id
        else:
            db.session.add(Reemplazo(fecha=fecha, casa_id=i['casa'].id, de_user_id=ausente.id, user_id=destino.id))
    return ausente, van, len(items)


def deshacer_falta(fecha, user_id):
    if fecha < date.today():
        raise ErrorSemana("Ese día ya pasó.")
    return Reemplazo.query.filter_by(fecha=fecha, de_user_id=user_id).delete(synchronize_session=False)

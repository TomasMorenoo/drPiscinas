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
    orden = {(a.casa_id, a.dia, a.user_id): a.orden for a in Asignacion.query.all()}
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
            uid = r.user_id if r else casa.empleado_id
            if r:
                dia['faltaron'].add(r.de_user_id)
            if solo_user is not None and uid != solo_user:
                continue
            p = paradas.get((casa.id, dia['fecha']))
            hecha = (casa.id, dia['fecha']) in hechas
            dia['items'].append({'casa': casa, 'user_id': uid, 'de_user_id': r.de_user_id if r else None,
                                 'orden': None if r else orden.get((casa.id, d, uid)), 'hecha': hecha,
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


def _olvidar(casa_ids, dias=range(7)):
    """Borra el orden guardado y los reemplazos pendientes de esas casas en esos días."""
    Asignacion.query.filter(Asignacion.casa_id.in_(casa_ids), Asignacion.dia.in_(list(dias))).delete(synchronize_session=False)
    for r in Reemplazo.query.filter(Reemplazo.fecha >= date.today(), Reemplazo.casa_id.in_(casa_ids)):
        if r.fecha.weekday() in dias:
            db.session.delete(r)


def asignar(user_id, agregar, quitar):
    """La casa tiene un solo empleado para todos sus días. quitar solo saca las que siguen siendo de user_id."""
    persona = _persona(user_id)
    nuevas = [c for c in map(_casa, sorted(set(agregar))) if c.empleado_id != persona.id]
    fuera = [c for c in map(_casa, sorted(set(quitar) - set(agregar))) if c.empleado_id == persona.id]
    if not agregar and not quitar:
        raise ErrorSemana("No hay cambios para guardar.")
    for c in nuevas:
        c.empleado_id = persona.id
    for c in fuera:
        c.empleado_id = None
    if nuevas or fuera:
        _olvidar([c.id for c in nuevas + fuera])
    return persona, nuevas, fuera


def poner_dias(casa_ids, dias):
    dias = sorted(set(dias))
    if any(d not in range(7) for d in dias):
        raise ErrorSemana("Día inválido.")
    if not casa_ids:
        raise ErrorSemana("Elegí al menos una casa.")
    casas = [_casa(i) for i in sorted(set(casa_ids))]
    if not dias and len(casas) > 1:
        raise ErrorSemana("Elegí al menos un día.")
    for c in casas:
        sacados = set(dias_de(c)) - set(dias)
        c.dia_visita = ','.join(map(str, dias)) or None
        if sacados:
            _olvidar([c.id], sacados)
    return casas, dias


def ordenar(dia, user_id, casa_ids):
    """Orden del recorrido que ve el empleado, según casa_ids."""
    casas = [_casa(i) for i in dict.fromkeys(casa_ids)]
    if dia not in range(7) or not casas or any(c.empleado_id != user_id or dia not in dias_de(c) for c in casas):
        raise ErrorSemana("Las asignaciones cambiaron. Recargá la página.")
    filas = {a.casa_id: a for a in Asignacion.query.filter(Asignacion.dia == dia, Asignacion.casa_id.in_([c.id for c in casas]))}
    for n, c in enumerate(casas):
        a = filas.get(c.id)
        if not a:
            a = Asignacion(casa_id=c.id, dia=dia)
            db.session.add(a)
        a.user_id, a.orden = user_id, n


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

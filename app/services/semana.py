"""Semana de visitas: qué casas tocan cada día, quién va y cuáles ya se hicieron."""
from datetime import date, datetime, timedelta
from sqlalchemy.orm import joinedload
from app import db
from app.models.asignacion import Asignacion, EnCurso, Falta, Pase, Reemplazo
from app.models.casa import Casa
from app.models.parada import Parada
from app.models.user import User
from app.models.visit import Visit
from app.utils import natural_sort_key

DIAS = ['Lunes', 'Martes', 'Miércoles', 'Jueves', 'Viernes', 'Sábado', 'Domingo']
HORAS_EN_CURSO = 3
DIAS_ADELANTO = 6
HORA_CIERRE = 19  # por defecto; root la cambia en su panel (Configuracion "hora_cierre")
SIN_CIERRE = 24
HORAS_CIERRE = range(12, SIN_CIERRE + 1)
COLORES = ['#2563eb', '#c2570c', '#7c3aed', '#0e7490', '#be185d', '#854d0e', '#475569']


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
    return sorted(User.activos().filter(User.username != 'root', User.rol.notin_(['demo', 'cm'])), key=lambda u: u.visible.lower())


def hora_cierre():
    from app.models.configuracion import Configuracion
    try:
        h = int(Configuracion.get('hora_cierre', HORA_CIERRE))
    except (TypeError, ValueError):
        return HORA_CIERRE
    return h if h in HORAS_CIERRE else HORA_CIERRE


def cerrado():
    """Desde hora_cierre() no se empiezan ni se agarran casas hasta el día siguiente."""
    return datetime.now().hour >= hora_cierre()


def colores():
    """{user_id: color} fijo por empleado, por orden de alta. Rojo y verde quedan para los estados."""
    return {u: COLORES[n % len(COLORES)] for n, u in enumerate(sorted(p.id for p in personas()))}


def iniciales(nombre):
    p = nombre.split()
    return (p[0][0] + (p[1][0] if len(p) > 1 else '')).upper() if p else '?'


def lunes_de(fecha):
    return fecha - timedelta(days=fecha.weekday())


def semana(lunes, solo_user=None):
    """[{dia, nombre, fecha, items, total, hechas, sin_asignar, faltaron, no_se_trabaja}] de lunes a domingo.
    El día que no se trabaja quedan solo las hechas y las que alguien pasó a propósito a esa fecha."""
    from app.services import dias_libres
    fin = lunes + timedelta(days=6)
    libres = dias_libres.entre(lunes, fin)
    orden = {(a.casa_id, a.dia, a.user_id): a.orden for a in Asignacion.query.all()}
    paradas = {}
    for p in Parada.query.filter(Parada.fecha.between(lunes, fin)).order_by(Parada.cierre):
        if p.estado == 'no_se_pudo' or p.visit_id:
            paradas[p.casa_id, p.fecha] = p
    cambios = {(r.casa_id, r.fecha): r for r in Reemplazo.query.filter(Reemplazo.fecha.between(lunes, fin))}
    faltas = {(f.user_id, f.fecha) for f in Falta.query.filter(Falta.fecha.between(lunes, fin))}
    pases = {}
    adelantos = {}
    for p in Pase.query.filter(db.or_(Pase.a_fecha.between(lunes, fin), Pase.de_fecha.between(lunes, fin))):
        if p.a_fecha < p.de_fecha:
            adelantos.setdefault(p.casa_id, []).append(p)
        elif p.a_fecha >= lunes and p.a_fecha <= fin:
            pases.setdefault(p.casa_id, []).append(p)
    desde = min([lunes] + [min(p.de_fecha, p.a_fecha) for g in (pases, adelantos) for ps in g.values() for p in ps])
    hechas = set(db.session.query(Visit.casa_id, Visit.fecha).filter(
        Visit.fecha.between(desde, fin),
        db.or_(Visit.observaciones.is_(None), ~Visit.observaciones.in_(['[EXTRA_MANUAL]', '[DEUDA_ANTERIOR]'])),
    ))
    out = [{'dia': d, 'nombre': DIAS[d], 'fecha': lunes + timedelta(days=d), 'items': [],
            'faltaron': {u for u, f in faltas if f == lunes + timedelta(days=d)},
            'no_se_trabaja': libres.get(lunes + timedelta(days=d))} for d in range(7)]
    for casa in casas_vigentes():
        dias, del_pase = dict.fromkeys(dias_de(casa)), {}
        for p in pases.get(casa.id, []):
            if (casa.id, p.de_fecha) not in hechas:
                d = (p.a_fecha - lunes).days
                if d not in dias:
                    dias[d], del_pase[d] = p.de_fecha, p.orden
        adelantada = {}
        for p in adelantos.get(casa.id, []):
            hecha_antes = (casa.id, p.a_fecha) in hechas
            if (casa.id, p.de_fecha) in hechas or not (hecha_antes or p.a_fecha >= date.today()):
                continue
            dias.pop((p.de_fecha - lunes).days, None)
            if lunes <= p.a_fecha <= fin:
                d = (p.a_fecha - lunes).days
                if d not in dias:
                    dias[d], del_pase[d] = None, p.orden
                    adelantada[d] = p
        for d, viene_de in dias.items():
            dia = out[d]
            r = cambios.get((casa.id, dia['fecha']))
            uid = r.user_id if r else casa.empleado_id
            if solo_user is not None and uid != solo_user:
                continue
            p = paradas.get((casa.id, dia['fecha']))
            hecha = (casa.id, dia['fecha']) in hechas
            if dia['no_se_trabaja'] and not hecha and not viene_de and d not in adelantada:
                continue
            dia['items'].append({'casa': casa, 'user_id': uid, 'de_user_id': r.de_user_id if r else None,
                                 'cambio': bool(r), 'tomada': bool(r and r.tomada), 'viene_de': viene_de,
                                 'adelantada': adelantada[d].de_fecha if d in adelantada else None,
                                 'adelanto_id': adelantada[d].user_id if d in adelantada else None,
                                 'libre': not hecha and (uid, dia['fecha']) in faltas,
                                 'orden': r.orden if r else del_pase[d] if d in del_pase else orden.get((casa.id, d, uid)), 'hecha': hecha,
                                 'minutos': p.minutos if p and hecha else None,
                                 'motivo': p.motivo if p and not hecha else None})
    for dia in out:
        dia['items'].sort(key=lambda i: (i['orden'] is None, i['orden'] or 0, bool(i['cambio'] or i['viene_de'] or i['adelantada'])))
        dia['total'] = len(dia['items'])
        dia['hechas'] = sum(i['hecha'] for i in dia['items'])
        dia['sin_asignar'] = sum(i['user_id'] is None for i in dia['items'])
    return out


def del_dia(fecha, user_id=None):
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


def olvidar(casa_ids, dias=range(7)):
    """Borra el orden guardado y los reemplazos pendientes de esas casas en esos días."""
    Asignacion.query.filter(Asignacion.casa_id.in_(casa_ids), Asignacion.dia.in_(list(dias))).delete(synchronize_session=False)
    for r in Reemplazo.query.filter(Reemplazo.fecha >= date.today(), Reemplazo.casa_id.in_(casa_ids)):
        if r.fecha.weekday() in dias:
            db.session.delete(r)


def asignar(user_id, agregar, quitar):
    """La casa tiene un solo empleado para todos sus días y va a la camioneta de él. quitar solo saca las que siguen siendo de user_id."""
    persona = _persona(user_id)
    nuevas = [c for c in map(_casa, sorted(set(agregar))) if c.empleado_id != persona.id]
    fuera = [c for c in map(_casa, sorted(set(quitar) - set(agregar))) if c.empleado_id == persona.id]
    if not agregar and not quitar:
        raise ErrorSemana("No hay cambios para guardar.")
    for c in nuevas:
        c.empleado_id, c.equipo_id = persona.id, persona.equipo_id
    for c in fuera:
        c.empleado_id = c.equipo_id = None
    if nuevas or fuera:
        olvidar([c.id for c in nuevas + fuera])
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
            olvidar([c.id], sacados)
    return casas, dias


def ordenar_dia(fecha, user_id, casa_ids, hasta=DIAS_ADELANTO):
    """Orden del recorrido de un empleado. Las suyas quedan así todas las semanas; las de ese día solamente, ese día."""
    if not date.today() <= fecha <= date.today() + timedelta(days=hasta):
        raise ErrorSemana("Ese día ya no se puede ordenar.")
    pos = {c: n for n, c in enumerate(dict.fromkeys(casa_ids))}
    items = [i for i in del_dia(fecha)['items'] if i['user_id'] == user_id]
    if not any(i['casa'].id in pos for i in items):
        raise ErrorSemana("Las casas de ese día cambiaron. Recargá la página.")
    items.sort(key=lambda i: pos.get(i['casa'].id, len(pos)))
    filas = {a.casa_id: a for a in Asignacion.query.filter_by(dia=fecha.weekday())}
    for n, i in enumerate(items):
        cid = i['casa'].id
        if i['cambio']:
            Reemplazo.query.filter_by(fecha=fecha, casa_id=cid).update({'orden': n})
        elif i['viene_de'] or i['adelantada']:
            Pase.query.filter_by(a_fecha=fecha, casa_id=cid).update({'orden': n})
        else:
            a = filas.get(cid)
            if not a:
                a = Asignacion(casa_id=cid, dia=fecha.weekday())
                db.session.add(a)
            a.user_id, a.orden = user_id, n


def _mover(item, fecha, user_id, tomada=False):
    """Esa casa la hace user_id solo ese día. Si es el dueño, se borra el cambio."""
    casa = item['casa']
    r = Reemplazo.query.filter_by(fecha=fecha, casa_id=casa.id).first()
    if user_id == casa.empleado_id:
        if r:
            db.session.delete(r)
        return
    if user_id is None:
        raise ErrorSemana("Elegí un empleado válido.")
    if not r:
        r = Reemplazo(fecha=fecha, casa_id=casa.id, de_user_id=casa.empleado_id)
        db.session.add(r)
    r.user_id, r.tomada, r.orden = user_id, tomada, None


def falto(fecha, user_id, van_ids=()):
    """Marca la falta. Con van_ids reparte sus casas sin hacer en tramos seguidos; si no, quedan libres."""
    if fecha < date.today():
        raise ErrorSemana("Ese día ya pasó.")
    ausente = _persona(user_id)
    van = [_persona(i) for i in dict.fromkeys(van_ids)]
    dia = semana(lunes_de(fecha))[fecha.weekday()]
    if any(p.id == ausente.id or p.id in dia['faltaron'] for p in van):
        raise ErrorSemana("No podés pasarle casas a alguien que faltó.")
    if not van and ausente.id in dia['faltaron']:
        raise ErrorSemana("Esa falta ya estaba marcada.")
    items = [i for i in dia['items'] if i['user_id'] == ausente.id and not i['hecha']]
    if not items:
        raise ErrorSemana(f"{ausente.visible} no tiene casas pendientes ese día.")
    for i in items:
        if i['adelantada']:
            _volver(i, fecha)
    items = [i for i in items if not i['adelantada']]
    if ausente.id not in dia['faltaron']:
        db.session.add(Falta(fecha=fecha, user_id=ausente.id))
    for n, i in enumerate(items):
        if van:
            _mover(i, fecha, van[n * len(van) // len(items)].id)
        elif i['cambio']:
            _mover(i, fecha, i['casa'].empleado_id)
    return ausente, van, len(items) if van else sum(i['casa'].empleado_id == ausente.id for i in items)


def deshacer_falta(fecha, user_id):
    """Le devuelve sus casas, salvo las que otro ya hizo o está haciendo."""
    if fecha < date.today():
        raise ErrorSemana("Ese día ya pasó.")
    if not Falta.query.filter_by(fecha=fecha, user_id=user_id).delete(synchronize_session=False):
        raise ErrorSemana("Esa falta ya no está marcada.")
    ocupadas = en_curso()
    vuelven = [i for i in del_dia(fecha)['items'] if not i['hecha'] and i['casa'].empleado_id == user_id
               and (i['user_id'] == user_id or i['casa'].id not in ocupadas)
               and not (i['adelantada'] and i['adelanto_id'] not in (None, user_id))]
    for i in vuelven:
        _mover(i, fecha, user_id)
    return len(vuelven)


def en_curso():
    """{casa_id: user_id} de las que alguien está haciendo ahora."""
    return {e.casa_id: e.user_id for e in EnCurso.query.filter(
        EnCurso.desde > datetime.now() - timedelta(hours=HORAS_EN_CURSO))}


def _item_de_hoy(casa_id):
    """Bloquea la casa para que dos empleados no la agarren a la vez."""
    db.session.query(Casa.id).filter_by(id=casa_id).with_for_update().first()
    dia = del_dia(date.today())
    item = next((i for i in dia['items'] if i['casa'].id == casa_id), None)
    if not item:
        raise ErrorSemana("Esa casa ya no se visita hoy.")
    return dia, item


def _nombre(user_id):
    return next((p.visible for p in personas() if p.id == user_id), 'otro empleado')


def agarrar(casa_id, user, de):
    """de: de quién era la casa en la pantalla del empleado; si cambió, alguien le ganó de mano."""
    _persona(user.id)
    dia, item = _item_de_hoy(casa_id)
    if item['hecha']:
        raise ErrorSemana("Esa casa ya está hecha.")
    if user.id in dia['faltaron']:
        raise ErrorSemana("Avisaste que hoy no vas. Primero tocá \"Al final voy\".")
    if item['user_id'] == user.id:
        return item['casa']
    if item['user_id'] != de:
        raise ErrorSemana(f"Esa casa ya la agarró {_nombre(item['user_id'])}." if item['cambio'] else "Esa casa cambió de empleado. Fijate de nuevo.")
    quien = en_curso().get(casa_id)
    if quien not in (None, user.id):
        raise ErrorSemana(f"{_nombre(quien)} ya está haciendo esa casa.")
    _mover(item, date.today(), user.id, tomada=True)
    return item['casa']


def adelantar(casa_ids, de_fecha, user):
    """Suma al final del recorrido de hoy casas de un día próximo, suyas o de otro. La que hoy no se hace vuelve sola a su día.
    Devuelve (casas que pasaron, cuántas ya no se podían)."""
    hoy = date.today()
    _persona(user.id)
    if not hoy < de_fecha <= hoy + timedelta(days=DIAS_ADELANTO):
        raise ErrorSemana(f"Solo podés adelantar casas de los próximos {DIAS_ADELANTO} días.")
    from app.services import dias_libres
    if dias_libres.motivo(hoy):
        raise ErrorSemana("Hoy no se trabaja. Si van a trabajar igual, el administrador lo cambia en Semana.")
    ids = set(casa_ids)
    if not ids:
        raise ErrorSemana("Elegí al menos una casa.")
    db.session.query(Casa.id).filter(Casa.id.in_(ids)).order_by(Casa.id).with_for_update().all()
    dia = del_dia(hoy)
    if user.id in dia['faltaron']:
        raise ErrorSemana("Avisaste que hoy no vas. Primero tocá \"Al final voy\".")
    de_hoy = {i['casa'].id for i in dia['items']}
    if ids <= de_hoy:
        raise ErrorSemana("Esa casa ya está en el recorrido de hoy." if len(ids) == 1 else "Esas casas ya están en el recorrido de hoy.")
    items = [i for i in del_dia(de_fecha)['items'] if i['casa'].id in ids - de_hoy and not i['hecha']]
    if not items:
        raise ErrorSemana("Esa casa ya no está ese día." if len(ids) == 1 else "Esas casas ya no están ese día.")
    for item in items:
        casa_id = item['casa'].id
        p = Pase.query.filter_by(casa_id=casa_id, a_fecha=hoy).first() or Pase(casa_id=casa_id, a_fecha=hoy)
        p.de_fecha, p.orden, p.user_id = de_fecha, None, user.id
        db.session.add(p)
        Reemplazo.query.filter_by(casa_id=casa_id, fecha=hoy).delete(synchronize_session=False)
        _mover(item, hoy, user.id, tomada=item['user_id'] != user.id)
    casas = [i['casa'] for i in items]
    ordenar_dia(hoy, user.id, [i['casa'].id for i in dia['items'] if i['user_id'] == user.id] + [c.id for c in casas])
    return casas, len(ids) - len(casas)


def _volver(item, fecha):
    """La casa adelantada vuelve a su día."""
    Pase.query.filter_by(casa_id=item['casa'].id, a_fecha=fecha).delete(synchronize_session=False)
    Reemplazo.query.filter_by(casa_id=item['casa'].id, fecha=fecha).delete(synchronize_session=False)


def vuelve_a_su_dia(item):
    """Al soltarla vuelve a su día. Solo si la adelantó el dueño y otro la agarró, le queda al dueño para hoy."""
    return bool(item['adelantada']) and (not item['tomada'] or item['adelanto_id'] not in (None, item['casa'].empleado_id))


def soltar(casa_id, user):
    _, item = _item_de_hoy(casa_id)
    if item['user_id'] != user.id or not (item['tomada'] or item['adelantada']) or item['hecha']:
        raise ErrorSemana("Esa casa ya no la tenés para soltar.")
    if vuelve_a_su_dia(item):
        _volver(item, date.today())
    else:
        _mover(item, date.today(), item['casa'].empleado_id)
    terminar(casa_id, user.id)
    return item['casa']


def empezar(casa_id, user):
    """Anota que la está haciendo. Devuelve un aviso si la casa es de otro."""
    _, item = _item_de_hoy(casa_id)
    if item['hecha']:
        return "Esta casa ya figura hecha hoy."
    quien = en_curso().get(casa_id)
    if quien not in (None, user.id):
        return f"{_nombre(quien)} ya está haciendo esta casa."
    e = db.session.get(EnCurso, casa_id) or EnCurso(casa_id=casa_id)
    e.user_id, e.desde = user.id, datetime.now()
    db.session.add(e)
    return f"Esta casa ahora la tiene {_nombre(item['user_id'])}." if item['user_id'] not in (None, user.id) else None


def terminar(casa_id, user_id):
    EnCurso.query.filter_by(casa_id=casa_id, user_id=user_id).delete(synchronize_session=False)


def pasar(casa_ids, de_fecha, a_fecha):
    """Las casas sin hacer de de_fecha se suman al recorrido de a_fecha."""
    if a_fecha < date.today() or a_fecha <= de_fecha or a_fecha > de_fecha + timedelta(days=14):
        raise ErrorSemana("Elegí un día de las próximas dos semanas.")
    from app.services import dias_libres
    if dias_libres.motivo(a_fecha):
        raise ErrorSemana("Ese día no se trabaja. Elegí otro.")
    casas = [_casa(i) for i in sorted(set(casa_ids))]
    if not casas:
        raise ErrorSemana("Marcá al menos una casa.")
    ya = {p.casa_id for p in Pase.query.filter_by(a_fecha=a_fecha)}
    for c in casas:
        if a_fecha.weekday() not in dias_de(c) and c.id not in ya:
            db.session.add(Pase(casa_id=c.id, de_fecha=de_fecha, a_fecha=a_fecha))
    return casas

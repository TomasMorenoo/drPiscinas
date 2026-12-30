"""Equipos y sus números: casas hechas, tiempos, las que no se pudieron y las ayudas."""
from datetime import date
from sqlalchemy.orm import contains_eager
from app import db
from app.models.acompanante import Acompanante
from app.models.asignacion import Reemplazo
from app.models.casa import Casa
from app.models.equipo import Equipo
from app.models.parada import Parada
from app.models.user import User
from app.models.visit import Visit
from app.services import rotacion, semana

MINIMO = 5 * 60


class ErrorEquipo(Exception):
    pass


def activos():
    return Equipo.query.filter_by(activo=True).order_by(Equipo.nombre).all()


def guardar(nombre, equipo=None):
    nombre = ' '.join((nombre or '').split())[:60]
    if not nombre:
        raise ErrorEquipo("Escribí el nombre del equipo.")
    if any(e.nombre.lower() == nombre.lower() and e is not equipo for e in activos()):
        raise ErrorEquipo("Ya hay un equipo con ese nombre.")
    if equipo is None:
        equipo = Equipo()
        db.session.add(equipo)
    equipo.nombre = nombre
    return equipo


def mover(usuario, equipo):
    """Al dejar una camioneta, sus casas quedan en ella sin empleado; si no tenía, las lleva a la nueva.
    Devuelve (cuántas casas dejó, si se canceló una rotación)."""
    nuevo = equipo.id if equipo else None
    viejo = usuario.equipo_id
    if viejo == nuevo:
        return 0, False
    casas = Casa.query.filter_by(empleado_id=usuario.id).all()
    for c in casas:
        if viejo:
            c.empleado_id = None
        else:
            c.equipo_id = nuevo
    if viejo and casas:
        semana.olvidar([c.id for c in casas])
    usuario.equipo_id = nuevo
    canceladas = [rotacion.cancelar(e) for e in (viejo, nuevo) if e]
    return len(casas) if viejo else 0, any(canceladas)


def quitar(equipo):
    """Con visitas cargadas se archiva, para no perder sus estadísticas. Devuelve True si se archivó."""
    User.query.filter_by(equipo_id=equipo.id).update({'equipo_id': None}, synchronize_session=False)
    Casa.query.filter_by(equipo_id=equipo.id).update({'equipo_id': None}, synchronize_session=False)
    rotacion.cancelar(equipo.id)
    con_datos = any(db.session.query(M.id).filter_by(equipo_id=equipo.id).first() for M in (Visit, Parada))
    if con_datos:
        equipo.activo = False
    else:
        db.session.delete(equipo)
    return con_datos


def periodo(anio, mes=None):
    if mes:
        return date(anio, mes, 1), date(anio + mes // 12, mes % 12 + 1, 1)
    return date(anio, 1, 1), date(anio + 1, 1, 1)


def cero():
    return {'casas': 0, 'medidas': 0, 'segundos': 0, 'no_se_pudo': 0, 'olvidos': 0, 'ayudas': 0}


def reales():
    return db.or_(Visit.observaciones.is_(None), ~Visit.observaciones.in_(['[EXTRA_MANUAL]', '[DEUDA_ANTERIOR]']))


def _olvidadas(desde, hasta):
    """{(equipo_id, user_id): [visita]} de las que se cargaron al final: marcadas sin fotos o con menos de MINIMO."""
    out = {}
    q = Parada.query.join(Parada.visit).options(contains_eager(Parada.visit).joinedload(Visit.casa)).filter(
        Parada.fecha >= desde, Parada.fecha < hasta, db.or_(Parada.sin_fotos, Parada.segundos < MINIMO))
    for p in q.order_by(Parada.fecha.desc(), Parada.id.desc()):
        out.setdefault((p.equipo_id, p.user_id), []).append(
            {'visit_id': p.visit_id, 'casa': p.visit.casa.nombre_formateado(), 'fecha': p.fecha,
             'que': 'sin fotos' if p.sin_fotos else 'menos de 1 min' if p.segundos < 60 else f"{p.segundos // 60} min"})
    return out


def estadisticas(desde, hasta):
    """[{nombre, archivado, casas, ..., empleados: [...]}] de desde (incluido) a hasta (excluido)."""
    datos = {}

    def sumar(eq, uid, **campos):
        fila = datos.setdefault(eq, {}).setdefault(uid, cero())
        for k, v in campos.items():
            fila[k] += int(v or 0)

    en_fecha = db.and_(Visit.fecha >= desde, Visit.fecha < hasta, reales())
    n = db.func.count(Visit.id)
    for eq, uid, casas in db.session.query(Visit.equipo_id, Visit.usuario_id, n).filter(en_fecha).group_by(
            Visit.equipo_id, Visit.usuario_id):
        sumar(eq, uid, casas=casas)
    for eq, uid, ayudas in db.session.query(Visit.equipo_id, Visit.usuario_id, n).join(Reemplazo, db.and_(
            Reemplazo.casa_id == Visit.casa_id, Reemplazo.fecha == Visit.fecha, Reemplazo.user_id == Visit.usuario_id,
            Reemplazo.tomada.is_(True), Reemplazo.de_user_id.isnot(None))).filter(en_fecha).group_by(
            Visit.equipo_id, Visit.usuario_id):
        sumar(eq, uid, ayudas=ayudas)
    base = db.session.query(Parada.equipo_id, Parada.user_id, db.func.count(Parada.id), db.func.sum(Parada.segundos)).filter(
        Parada.fecha >= desde, Parada.fecha < hasta).group_by(Parada.equipo_id, Parada.user_id)
    for eq, uid, medidas, segundos in base.filter(Parada.visit_id.isnot(None), Parada.segundos >= MINIMO):
        sumar(eq, uid, medidas=medidas, segundos=segundos)
    for eq, uid, veces, _ in base.filter(Parada.estado == 'no_se_pudo'):
        sumar(eq, uid, no_se_pudo=veces)
    olvidadas = _olvidadas(desde, hasta)
    for (eq, uid), vs in olvidadas.items():
        sumar(eq, uid, olvidos=len(vs))

    repetidas = {}
    vistas = set()
    for vid, uid, eq, eq_visita, segundos in db.session.query(
            Visit.id, Acompanante.user_id, Acompanante.equipo_id, Visit.equipo_id, Parada.segundos).join(
            Acompanante, Acompanante.visit_id == Visit.id).outerjoin(Parada, Parada.visit_id == Visit.id).filter(en_fecha):
        mide = segundos is not None and segundos >= MINIMO
        suma = {'casas': 1, 'medidas': int(mide), 'segundos': segundos if mide else 0}
        sumar(eq, uid, **suma)
        if eq == eq_visita or (vid, eq) in vistas:
            r = repetidas.setdefault(eq, cero())
            for k, v in suma.items():
                r[k] += v
        vistas.add((vid, eq))

    equipos = {e.id: e for e in Equipo.query.all()}
    nombres = {u.id: u.visible for u in User.query}
    for e in equipos.values():
        if e.activo:
            datos.setdefault(e.id, {})
            for m in e.miembros:
                datos[e.id].setdefault(m.id, cero())
    out = []
    for eq, filas in datos.items():
        total = cero()
        for f in filas.values():
            for k in total:
                total[k] += f[k]
        for k, v in repetidas.get(eq, {}).items():
            total[k] -= v
        e = equipos.get(eq)
        out.append({'id': eq, 'nombre': e.nombre if e else 'Sin equipo', 'archivado': bool(e and not e.activo),
                    **tiempos(total),
                    'empleados': sorted(({'id': u, 'nombre': nombres.get(u, 'Usuario borrado'), 'olvidadas': olvidadas.get((eq, u), []), **tiempos(f)} for u, f in filas.items()),
                                        key=lambda x: (-x['casas'], x['nombre']))})
    return sorted(out, key=lambda x: (x['id'] is None, -x['casas'], x['nombre']))


def tiempos(f):
    return {**f, 'promedio': duracion(f['segundos'] / f['medidas']) if f['medidas'] else None,
            'tiempo': duracion(f['segundos']) if f['medidas'] else None}


def duracion(segundos):
    minutos = max(1, round(segundos / 60))
    h, m = divmod(minutos, 60)
    return f"{h} h {m} min" if h and m else f"{h} h" if h else f"{m} min"

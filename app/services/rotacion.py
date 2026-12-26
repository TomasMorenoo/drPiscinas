"""Rotación de casas entre los empleados de una camioneta. Se pide hoy y corre desde el día siguiente."""
from datetime import date, datetime, timedelta
from app import db
from app.models.asignacion import Asignacion, Reemplazo
from app.models.casa import Casa
from app.models.equipo import Equipo, Rotacion
from app.services import semana
from app.utils import registrar_auditoria


def miembros(equipo_id):
    return [p for p in semana.personas() if p.equipo_id == equipo_id]


def pendientes():
    """{equipo_id: Rotacion} de las que todavía no corrieron."""
    return {r.equipo_id: r for r in Rotacion.query.filter(Rotacion.aplicada_en.is_(None)).order_by(Rotacion.id)}


def ultimas():
    """{equipo_id: Rotacion} con la última que corrió en cada equipo."""
    return {r.equipo_id: r for r in Rotacion.query.filter(Rotacion.aplicada_en.isnot(None)).order_by(Rotacion.id)}


def texto(pares, nombres):
    return ', '.join(f"{nombres.get(de, 'otro')} → {nombres.get(a, 'otro')}" for de, a in pares if de != a)


def programar(equipo_id, pares, usuario):
    """pares: [[de, a], ...] con todos los miembros una vez de cada lado."""
    equipo = Equipo.query.filter_by(id=equipo_id, activo=True).with_for_update().first()
    if not equipo:
        raise semana.ErrorSemana("Esa camioneta ya no está. Recargá la página.")
    ids = sorted(p.id for p in miembros(equipo_id))
    if sorted(de for de, _ in pares) != ids or sorted(a for _, a in pares) != ids:
        raise semana.ErrorSemana("Los empleados de la camioneta cambiaron. Recargá la página.")
    if all(de == a for de, a in pares):
        raise semana.ErrorSemana("Nadie cambia de casas. Elegí a quién pasan.")
    cancelar(equipo_id)
    r = Rotacion(equipo_id=equipo_id, desde=date.today() + timedelta(days=1), pares=pares, creada_por=usuario)
    db.session.add(r)
    return equipo, r


def cancelar(equipo_id):
    """Borra la pendiente del equipo. Devuelve los empleados que iban a cambiar."""
    r = Rotacion.query.filter_by(equipo_id=equipo_id, aplicada_en=None).first()
    if not r:
        return []
    cambian = [de for de, a in r.pares if de != a]
    db.session.delete(r)
    db.session.flush()
    return cambian


def aplicar():
    """Corre las que ya les llegó el día. Si el equipo cambió desde que se pidió, no toca nada."""
    hoy = date.today()
    for r in Rotacion.query.filter(Rotacion.aplicada_en.is_(None), Rotacion.desde <= hoy).with_for_update(skip_locked=True).all():
        equipo = db.session.get(Equipo, r.equipo_id)
        gente = {p.id: p.visible for p in miembros(r.equipo_id)}
        va = dict(r.pares)
        if set(va) != set(gente):
            registrar_auditoria('Sistema', 'ROTAR_CASAS', f"{equipo.nombre}: no se hizo porque cambiaron los empleados")
            db.session.delete(r)
            continue
        casas = {c.id: c.empleado_id for c in Casa.query.filter(Casa.equipo_id == r.equipo_id, Casa.empleado_id.in_(list(va)))
                 if va[c.empleado_id] != c.empleado_id}
        for a in Asignacion.query.filter(Asignacion.casa_id.in_(list(casas))):
            if a.user_id == casas[a.casa_id]:
                a.user_id = va[a.user_id]
        Reemplazo.query.filter(Reemplazo.fecha >= hoy, Reemplazo.casa_id.in_(list(casas))).delete(synchronize_session=False)
        for c in Casa.query.filter(Casa.id.in_(list(casas))):
            c.empleado_id = va[c.empleado_id]
        r.aplicada_en = datetime.now()
        registrar_auditoria('Sistema', 'ROTAR_CASAS', f"{equipo.nombre}: {texto(r.pares, gente)}")
    db.session.commit()

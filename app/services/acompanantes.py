"""Quiénes hicieron una visita junto con el empleado que la cargó."""
from app import db
from app.models.acompanante import Acompanante
from app.models.equipo import Equipo
from app.services import semana


def opciones(user_id, equipo_id):
    """[{nombre, gente}] sin user_id: primero su equipo, después el resto por id y al final los que no tienen."""
    nombres = {e.id: e.nombre for e in Equipo.query.filter_by(activo=True)}
    grupos = {}
    for p in semana.personas():
        if p.id != user_id:
            grupos.setdefault(p.equipo_id if p.equipo_id in nombres else None, []).append(p)
    orden = sorted(grupos, key=lambda e: (e is None, e != equipo_id, e or 0))
    return [{'nombre': nombres.get(e, 'Sin equipo'), 'gente': grupos[e]} for e in orden]


def guardar(visit, ids):
    validos = {p.id: p for p in semana.personas()}
    ids = {int(i) for i in ids if str(i).isdigit()} & validos.keys() - {visit.usuario_id}
    # los que ya no están no aparecen para marcar, pero siguen en la visita
    antes = {a.user_id: a for a in visit.acompanantes}
    for uid, a in antes.items():
        if uid in validos and uid not in ids:
            visit.acompanantes.remove(a)
    for uid in sorted(ids - antes.keys()):
        visit.acompanantes.append(Acompanante(user_id=uid, equipo_id=validos[uid].equipo_id))

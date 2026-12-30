"""Desglose de un empleado: lo mismo que Números, abierto por día, por casa, productos y faltas."""
from sqlalchemy.orm import joinedload, selectinload
from app import db
from app.models.acompanante import Acompanante
from app.models.asignacion import Falta
from app.models.casa import Casa
from app.models.parada import Parada
from app.models.visit import Visit
from app.models.visit_product import VisitProduct
from app.services import equipos


def _resumen(user_id, desde, hasta):
    total, olvidadas = equipos.cero(), []
    for e in equipos.estadisticas(desde, hasta):
        for f in e['empleados']:
            if f['id'] == user_id:
                for k in total:
                    total[k] += f[k]
                olvidadas += f['olvidadas']
    return {**equipos.tiempos(total), 'olvidadas': sorted(olvidadas, key=lambda o: o['fecha'], reverse=True)}


def _visitas(user_id, desde, hasta):
    acompano = db.session.query(Acompanante.visit_id).filter(Acompanante.user_id == user_id)
    return Visit.query.options(
        joinedload(Visit.casa), joinedload(Visit.parada),
        selectinload(Visit.productos).joinedload(VisitProduct.product)).filter(
        Visit.fecha >= desde, Visit.fecha < hasta, equipos.reales(),
        db.or_(Visit.usuario_id == user_id, Visit.id.in_(acompano))).all()


def _medida(v):
    p = v.parada
    return p.segundos if p and p.segundos is not None and p.segundos >= equipos.MINIMO else None


def _suma(visitas):
    medidas = [s for s in map(_medida, visitas) if s is not None]
    return {'n': len(visitas), 'tiempo': equipos.duracion(sum(medidas)) if medidas else None,
            'promedio': equipos.duracion(sum(medidas) / len(medidas)) if medidas else None,
            'orden': sum(medidas) / len(medidas) if medidas else 0}


def _agrupar(visitas, clave):
    grupos = {}
    for v in visitas:
        grupos.setdefault(clave(v), []).append(v)
    return grupos


def _llegada(v):
    p = v.parada
    return (p.inicio or p.fin) if p else None


def _tiempo(v):
    """También el de las que quedaron sin fotos: va del inicio al cierre y no entra en los promedios."""
    p = v.parada
    if not p or not p.inicio or not p.fin:
        return None
    return equipos.duracion(p.segundos if p.segundos is not None else max(0, (p.fin - p.inicio).total_seconds()))


def _dias(visitas):
    out = []
    for fecha, vs in sorted(_agrupar(visitas, lambda v: v.fecha).items(), reverse=True):
        inicios = [v.parada.inicio for v in vs if v.parada and v.parada.inicio]
        fines = [v.parada.fin for v in vs if v.parada and v.parada.fin]
        vs.sort(key=lambda v: (_llegada(v) is None, _llegada(v) or 0, v.id))
        out.append({'fecha': fecha, **_suma(vs), 'desde': min(inicios) if inicios else None, 'hasta': max(fines) if fines else None,
                    'visitas': [{'id': v.id, 'casa': v.casa.nombre_formateado(), 'hora': _llegada(v), 'tiempo': _tiempo(v)} for v in vs]})
    return out


def _casas(visitas):
    out = [{'casa': vs[0].casa, 'nombre': vs[0].casa.nombre_formateado(), **_suma(vs)} for vs in _agrupar(visitas, lambda v: v.casa_id).values()]
    return sorted(out, key=lambda c: (-c['orden'], -c['n'], c['nombre']))


def _productos(visitas, user_id):
    """Solo de las visitas que cargó: si acompañó a otro, los productos son del que la cargó."""
    out = {}
    for v in visitas:
        if v.usuario_id == user_id:
            for vp in v.productos:
                p = out.setdefault(vp.product_id, {'nombre': vp.product.nombre, 'unidad': vp.product.unidad or '', 'cantidad': 0})
                p['cantidad'] += vp.cantidad
    return sorted(out.values(), key=lambda p: (-p['cantidad'], p['nombre']))


def de(user_id, desde, hasta):
    visitas = _visitas(user_id, desde, hasta)
    no_pudo = db.session.query(Parada, Casa).join(Casa, Casa.id == Parada.casa_id).filter(Parada.user_id == user_id, Parada.estado == 'no_se_pudo', Parada.fecha >= desde, Parada.fecha < hasta)
    faltas = Falta.query.filter(Falta.user_id == user_id, Falta.fecha >= desde, Falta.fecha < hasta)
    return {'total': _resumen(user_id, desde, hasta), 'dias': _dias(visitas), 'casas': _casas(visitas),
            'productos': _productos(visitas, user_id),
            'no_pudo': [{'fecha': p.fecha, 'casa': c.nombre_formateado(), 'motivo': p.motivo}
                        for p, c in no_pudo.order_by(Parada.fecha.desc(), Parada.id.desc())],
            'faltas': [f.fecha for f in faltas.order_by(Falta.fecha.desc())]}

from app import db
from app.models.servicio import Servicio, VisitServicio


def _parse(valor):
    from app.routers.products_router import _parse_precio
    try:
        return _parse_precio(str(valor)) if valor not in (None, '') else None
    except ValueError:
        return None


def buscar_similar(nombre):
    from app.routers.products_router import _normalizar_nombre_producto
    clave = _normalizar_nombre_producto(nombre)
    for s in Servicio.query.filter_by(eliminado=False).order_by(Servicio.id).all():
        if _normalizar_nombre_producto(s.nombre) == clave:
            return s
    return None


def items_desde_form(form):
    ids = form.getlist('servicio_id[]')
    descs = form.getlist('servicio_desc[]')
    precios = form.getlist('servicio_precio[]')
    cats = form.getlist('servicio_cat[]')
    prevs = form.getlist('servicio_prev[]')
    n = max(len(ids), len(descs))
    g = lambda lst, i: lst[i] if i < len(lst) else ''
    return [dict(servicio_id=g(ids, i), descripcion=g(descs, i), precio=g(precios, i),
                 catalogo=g(cats, i) in ('1', 'true', 'on', True), previo_id=g(prevs, i)) for i in range(n)]


def _resolver(it, previos):
    sid = str(it.get('servicio_id') or '').strip()
    desc = (it.get('descripcion') or '').strip()[:150]
    precio = _parse(it.get('precio'))
    serv = Servicio.query.get(int(sid)) if sid.isdigit() else None
    if serv and not desc:
        desc = serv.nombre
    if precio is None:
        prev = str(it.get('previo_id') or '')
        if prev.isdigit() and int(prev) in previos:
            precio = previos[int(prev)]
        elif serv and serv.precio is not None:
            precio = float(serv.precio)
    return serv, desc, precio


def validar(items, previos=None):
    """Errores de servicios sin precio (ni cargado ni en catálogo)."""
    errores = []
    for it in items or []:
        _, desc, precio = _resolver(it, previos or {})
        if desc and (precio is None or precio <= 0):
            errores.append(f'El servicio "{desc}" no tiene precio. Cargá uno.')
    return errores


def guardar_en_visita(visit, items, previos=None):
    """Crea VisitServicio para la visita. previos: {id: precio} de servicios anteriores de la misma visita."""
    previos = previos or {}
    creados = []
    for it in items or []:
        serv, desc, precio = _resolver(it, previos)
        if not desc or precio is None:
            continue
        if not serv and it.get('catalogo'):
            serv = buscar_similar(desc)
            if not serv:
                serv = Servicio(nombre=desc, precio=_parse(it.get('precio')))
                db.session.add(serv)
                db.session.flush()
        vs = VisitServicio(visit_id=visit.id, servicio_id=serv.id if serv else None,
                           descripcion=desc, precio=round(float(precio), 2))
        db.session.add(vs)
        creados.append(vs)
    return creados


def catalogo_activo():
    return Servicio.query.filter_by(activo=True, eliminado=False).order_by(Servicio.nombre).all()

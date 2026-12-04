from app.models.promo import Promo


def _num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return 0.0


def cantidades(pares):
    out = {}
    for pid, cant in pares:
        out[int(pid)] = out.get(int(pid), 0.0) + _num(cant)
    return out


def veces(promo, cant):
    """Cuántas veces entran los productos cargados en la promo."""
    if not promo.productos:
        return 0
    return int(min(cant.get(pp.product_id, 0.0) // float(pp.cantidad) for pp in promo.productos))


def resolver(cant, promo_id=None):
    """(promo, veces, faltantes {product_id: cantidad}).
    Promo elegida a mano: se respeta (al menos 1) y se agregan los productos que le falten.
    Sin promo: se aplica sola la promo activa que más ahorre, tantas veces como entren los productos."""
    manual = Promo.query.get(int(promo_id)) if str(promo_id or '').isdigit() else None
    if manual:
        falt = {pp.product_id: round(float(pp.cantidad) - cant.get(pp.product_id, 0.0), 2) for pp in manual.productos}
        return manual, max(1, veces(manual, cant)), {k: v for k, v in falt.items() if v > 0}
    mejor, n_mejor, ahorro_max = None, 0, 0.0
    for p in Promo.query.filter_by(activo=True).all():
        n = veces(p, cant)
        if n < 1:
            continue
        ahorro = (sum(float(pp.cantidad) * float(pp.product.precio) for pp in p.productos) - float(p.precio)) * n
        if ahorro > ahorro_max:
            mejor, n_mejor, ahorro_max = p, n, ahorro
    return mejor, n_mejor, {}


def cobertura(visit):
    """{product_id: cantidad} que paga la promo de la visita (no se cobra aparte)."""
    if visit.promo and visit.promo.productos:
        n = visit.promo_cantidad or 1
        return {pp.product_id: float(pp.cantidad) * n for pp in visit.promo.productos}
    return {}


def nombre(visit):
    if not visit.promo:
        return ''
    n = visit.promo_cantidad or 1
    return f"{n}x {visit.promo.nombre}" if n > 1 else visit.promo.nombre


def promos_auto():
    """Promos con composición, ordenadas por ahorro (sin exponer precios)."""
    lista = []
    for p in Promo.query.filter_by(activo=True).all():
        if not p.productos:
            continue
        ahorro = sum(float(pp.cantidad) * float(pp.product.precio) for pp in p.productos) - float(p.precio)
        lista.append((ahorro, {'id': str(p.id), 'auto': ahorro > 0,
                               'productos': [{'product_id': str(pp.product_id), 'cantidad': float(pp.cantidad)} for pp in p.productos]}))
    lista.sort(key=lambda x: -x[0])
    return [d for _, d in lista]

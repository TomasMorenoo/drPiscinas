"""Cálculo único de lo que se le cobra a una casa en un mes.

Reglas:
- Fecha de alta: fecha_reactivacion o fecha_creacion (en ese orden), si el
  proporcional aplica (config 'proporcional_desde') o la casa tiene
  proporcional_pendiente. Nunca si cobro_alta_inmediato está activo.
- Alta día 1-14: el mes de alta cobra proporcional + productos.
- Alta día 15+: el mes de alta cobra 0; el proporcional y los productos de ese
  mes se cobran el mes siguiente.
- Mes pausado entero: no cobra abono, sí productos.
- Mes pausado en parte (pausa o reanudación a mitad de mes): cobra el abono
  proporcional a la parte con servicio (ver services/pausas.py).
- Mes cerrado (con AbonoHistorico): el abono sale de hist.monto, que ya incluye
  proporcional anterior y productos diferidos. Los productos del mes usan el
  precio congelado (precio_unitario).
- Mes abierto: abono = precio_base si la casa está activa o tuvo productos.
- Servicios de visitas: se suman a 'productos' (mismo diferimiento); el
  detalle va aparte en 'servicios'/'detalle_servicios' con precio congelado.
"""
_SIN_HIST = object()


def mes_siguiente(mes, anio):
    return (1, anio + 1) if mes == 12 else (mes + 1, anio)


def mes_anterior(mes, anio):
    return (12, anio - 1) if mes == 1 else (mes - 1, anio)


def cfg_proporcional():
    from app.models.configuracion import Configuracion
    return Configuracion.get('proporcional_desde')


def _dias_visita(dia_visita):
    return [int(d) for d in (dia_visita or '').split(',') if d.strip().isdigit()]


def calcular_proporcional(fecha, dia_visita, precio_base):
    dia = fecha.day
    semana = 1 if dia <= 7 else 2 if dia <= 14 else 3 if dia <= 21 else 4
    dias = _dias_visita(dia_visita)
    if dias and max(dias) < fecha.weekday():
        semana += 1
    return round(float(precio_base or 0) / 4 * max(0, 5 - semana), 2)


def pausado_en_mes(casa, mes, anio):
    from app.services.pausas import pausada_en
    return any(pausada_en(p, anio, mes) for p in casa.historial_pausas or [])


def _tiene_pendiente(casa):
    return casa.proporcional_pendiente is not None and float(casa.proporcional_pendiente) > 0


def fecha_alta(casa, cfg=_SIN_HIST):
    from app.utils import proporcional_aplica
    if casa.cobro_alta_inmediato:
        return None
    if cfg is _SIN_HIST:
        cfg = cfg_proporcional()
    pend = _tiene_pendiente(casa)
    for f in (casa.fecha_reactivacion, casa.fecha_creacion):
        if f and (pend or proporcional_aplica(f, cfg)):
            return f
    return None


def historial(casa, mes, anio):
    return next((h for h in (casa.historial_abonos or []) if h.mes == mes and h.anio == anio), None)


def proporcional_diferido(casa, fref):
    """Monto del proporcional de una alta día 15+ que se cobra el mes siguiente."""
    if _tiene_pendiente(casa):
        return float(casa.proporcional_pendiente)
    nm, na = mes_siguiente(fref.month, fref.year)
    h_sig = historial(casa, nm, na)
    if h_sig is not None and h_sig.proporcional_anterior:
        return float(h_sig.proporcional_anterior)
    return calcular_proporcional(fref, casa.dia_visita, casa.precio_base)


def servicios_mes(casa, mes, anio):
    """(total, [(descripcion, monto)]) de servicios cargados en visitas del mes."""
    fa = casa.fecha_creacion
    if fa and (anio, mes) < (fa.year, fa.month):
        return 0.0, []
    items = []
    for v in casa.visitas:
        if v.fecha.month != mes or v.fecha.year != anio:
            continue
        for vs in v.servicios:
            items.append((vs.descripcion, float(vs.precio or 0)))
    return round(sum(m for _, m in items), 2), items


def productos_mes(casa, mes, anio, congelado):
    """(total, detalle) de productos, promos y servicios del mes. El detalle no incluye servicios."""
    fa = casa.fecha_creacion
    if fa and (anio, mes) < (fa.year, fa.month):
        return 0.0, []
    total = 0.0
    agrupado = {}
    promos = []
    from app.services.promos import cobertura, nombre as nombre_promo
    for v in casa.visitas:
        if v.fecha.month != mes or v.fecha.year != anio:
            continue
        cub = cobertura(v)
        for vp in v.productos:
            cant = float(vp.cantidad)
            usado = min(cant, cub.get(vp.product_id, 0.0))
            if usado:
                cub[vp.product_id] -= usado
                cant -= usado
            if cant <= 0:
                continue
            precio = float(vp.precio_unitario) if (congelado and vp.precio_unitario) else float(vp.product.precio)
            total += cant * precio
            nombre = vp.product.nombre.strip()
            unidad = (vp.product.unidad or '').strip()
            item = agrupado.setdefault((nombre, unidad), [nombre, unidad, 0.0])
            item[2] += cant
        if v.promo:
            total += float(v.promo.precio) * (v.promo_cantidad or 1)
            promos.append(nombre_promo(v))
        for vs in v.servicios:
            total += float(vs.precio or 0)
    detalle = []
    for nombre, unidad, cant in agrupado.values():
        cs = str(int(cant)) if float(cant).is_integer() else str(cant)
        detalle.append(f"{cs}{unidad} de {nombre}")
    return round(total, 2), detalle + promos


def desglose(casa, mes, anio, hist=_SIN_HIST, cfg=_SIN_HIST):
    if hist is _SIN_HIST:
        hist = historial(casa, mes, anio)
    if cfg is _SIN_HIST:
        cfg = cfg_proporcional()

    fref = fecha_alta(casa, cfg)
    es_mes_alta = bool(fref and (fref.year, fref.month) == (anio, mes))
    alta_diferida = es_mes_alta and fref.day > 14
    pm, pa_ = mes_anterior(mes, anio)
    post_alta_diferida = bool(fref and (fref.year, fref.month) == (pa_, pm) and fref.day > 14)
    from app.services.pausas import factor_mes, detalle_parcial
    factor = factor_mes(casa, anio, mes)
    pausado = factor <= 0
    parcial = 0 < factor < 1

    productos, detalle = productos_mes(casa, mes, anio, hist is not None)
    servicios, det_serv = servicios_mes(casa, mes, anio)
    d = dict(
        fecha_alta=fref, es_mes_alta=es_mes_alta, alta_diferida=alta_diferida,
        post_alta_diferida=post_alta_diferida, pausado=pausado, factor_pausa=factor,
        pausa_parcial=detalle_parcial(casa, anio, mes) if parcial and not es_mes_alta and not alta_diferida else None,
        abono=0.0, proporcional=0.0, proporcional_ant=0.0,
        productos=productos, detalle_productos=detalle,
        productos_ant=0.0, detalle_productos_ant=[],
        servicios=servicios, detalle_servicios=det_serv,
        servicios_ant=0.0, detalle_servicios_ant=[],
    )

    if alta_diferida:
        d['productos'], d['detalle_productos'] = 0.0, []
        d['servicios'], d['detalle_servicios'] = 0.0, []
    elif pausado:
        pass
    elif es_mes_alta:
        if hist is not None:
            d['proporcional'] = float(hist.monto or 0)
        elif casa.proporcional_pendiente is not None:
            d['proporcional'] = float(casa.proporcional_pendiente)
        else:
            d['proporcional'] = calcular_proporcional(fref, casa.dia_visita, casa.precio_base)
    else:
        if post_alta_diferida:
            h_prev = historial(casa, pm, pa_)
            d['productos_ant'], d['detalle_productos_ant'] = productos_mes(casa, pm, pa_, h_prev is not None)
            d['servicios_ant'], d['detalle_servicios_ant'] = servicios_mes(casa, pm, pa_)
        if hist is not None:
            d['proporcional_ant'] = float(hist.proporcional_anterior or 0)
            d['abono'] = float(hist.monto or 0) - d['proporcional_ant'] - d['productos_ant']
        else:
            if post_alta_diferida:
                d['proporcional_ant'] = proporcional_diferido(casa, fref)
            d['abono'] = float(casa.precio_base or 0) if (casa.activo or productos > 0) else 0.0
            if parcial:
                d['abono'] = round(d['abono'] * factor, 2)

    from app.services.mora import recargo_vigente
    d['recargo'] = recargo_vigente(hist)
    d['total'] = round(d['abono'] + d['proporcional'] + d['proporcional_ant'] + d['productos'] + d['productos_ant'] + d['recargo'], 2)
    return d


def saldo_anterior(casa, mes, anio, cfg=_SIN_HIST):
    """Deuda (+) o crédito (-) acumulado antes del mes dado."""
    if cfg is _SIN_HIST:
        cfg = cfg_proporcional()
    fa = casa.fecha_creacion
    saldo = 0.0
    for h in casa.historial_abonos or []:
        if (h.anio, h.mes) >= (anio, mes):
            continue
        if fa and (h.anio, h.mes) < (fa.year, fa.month):
            continue
        pagado = float(h.monto_pagado or 0)
        if h.pagado and pagado == 0 and 'SISTEMA' not in (h.cobrado_por or ''):
            continue
        saldo += desglose(casa, h.mes, h.anio, hist=h, cfg=cfg)['total'] - pagado
    saldo += float(casa.saldo_a_favor or 0)
    return round(saldo, 2)

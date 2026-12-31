"""Cálculo único de lo que se le cobra a una casa en un mes.

Reglas:
- Fecha de alta: fecha_reactivacion o fecha_creacion (en ese orden), si el
  proporcional aplica (config 'proporcional_desde'). Nunca si ese mes se
  cobró en el momento (cobro_alta del registro).
- Alta día 1-14: el mes de alta cobra proporcional + productos.
- Alta día 15+: el mes de alta cobra 0; el proporcional y los productos de ese
  mes se cobran el mes siguiente.
- Mes pausado entero: no cobra abono, sí productos.
- Reanudación: cuenta desde el primer día de visita marcado a partir de la fecha en que se reanuda. Si cae el 15 o
  después y antes no se trabajó ese mes, se cobra como un alta: el proporcional y los productos pasan al siguiente.
- Mes pausado en parte (pausa o reanudación a mitad de mes): cobra el abono
  proporcional a la parte con servicio (ver services/pausas.py).
- Baja: el mes en que se va cobra lo trabajado (misma cuenta que una pausa) más los productos; después, solo
  productos. Si arrancó el 15 o más tarde y se fue ese mismo mes, no se pasa nada al siguiente: se cobra ahí.
- Mes cerrado (con AbonoHistorico): el abono sale de hist.monto, que ya incluye
  proporcional anterior y productos diferidos. Los productos del mes usan el
  precio congelado (precio_unitario).
- El precio sale siempre de services/precios.py: cada mes usa el que regía ese mes, y el
  proporcional, el del mes en que se trabajó.
- Mes abierto: abono = precio del mes por la parte con servicio.
- Servicios de visitas: se suman a 'productos' (mismo diferimiento); el
  detalle va aparte en 'servicios'/'detalle_servicios' con precio congelado.
"""
from datetime import date, datetime
from types import SimpleNamespace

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


def fecha_alta(casa, cfg=_SIN_HIST, mes=None, anio=None, lista=None):
    """Última alta (o reactivación). Con mes y año, la que regía en ese mes: reactivar no cambia los meses viejos."""
    from app.utils import proporcional_aplica
    if cfg is _SIN_HIST:
        cfg = cfg_proporcional()
    for f, _ in altas(casa, lista):
        if (mes and (f.year, f.month) > (anio, mes)):
            continue
        if proporcional_aplica(f, cfg):
            h = historial(casa, f.month, f.year)
            return None if h is not None and h.cobro_alta else f
    return None


def historial(casa, mes, anio):
    return next((h for h in (casa.historial_abonos or []) if h.mes == mes and h.anio == anio), None)


def en_orden(casa):
    """Del más viejo al más nuevo: un mes depende del anterior (el proporcional se pasa)."""
    return sorted(casa.historial_abonos or [], key=lambda h: (h.anio, h.mes))


def altas(casa, lista=None):
    """[(fecha, días de visita que tenía)] del arranque y de cada vuelta, de la más nueva a la más vieja.
    Incluye las reanudaciones de pausas que se cobran al mes siguiente. `lista`: pausas a usar en lugar de las suyas."""
    from app.services import pausas
    out = altas_propias(casa, lista)
    out.update(pausas.reanudaciones_diferidas(casa, out, lista))
    return sorted(out.items(), key=lambda x: x[0], reverse=True)


def altas_propias(casa, lista=None):
    """{fecha: días de visita} del arranque y de cada vuelta de una baja."""
    from app.services import pausas
    out = {datetime.fromisoformat(f): d for f, d in (casa.vueltas or [])}
    fr = casa.fecha_reactivacion
    if fr and fr.date() not in {f.date() for f in out}:
        # Versiones anteriores guardaban acá la reanudación de una pausa
        p = next((p for p in (casa.historial_pausas or [] if lista is None else lista) if pausas.valida(p) and p.hasta == fr.date()), None)
        if p:
            out[datetime.combine(pausas.dia_que_cuenta(p.hasta, pausas._dias(casa, p)), fr.time())] = pausas._dias(casa, p)
        else:
            out[fr] = casa.dia_visita
    fc = casa.fecha_creacion
    if fc:
        out.setdefault(fc, casa.dia_visita if casa.dia_visita_alta is None else casa.dia_visita_alta)
    return {f: d for f, d in out.items() if not fc or f >= fc}


def dias_alta(casa, fecha, lista=None):
    dia = fecha.date() if isinstance(fecha, datetime) else fecha
    return next((d for f, d in altas(casa, lista) if f.date() == dia), casa.dia_visita)


def bajas(casa):
    """Tramos sin servicio por baja, con la forma de una pausa. Terminan el 1 del mes en que volvió: ese mes lo cuenta la vuelta."""
    tramos = [(date.fromisoformat(a), date.fromisoformat(b).replace(day=1)) for a, b in casa.bajas or []]
    if not casa.activo and casa.fecha_inactivacion:
        tramos.append((casa.fecha_inactivacion.date(), None))
    return [SimpleNamespace(id=0, desde=a, hasta=b, dia_visita='', baja=True) for a, b in tramos]


def difiere(casa, fref):
    """¿Lo del mes en que arrancó se cobra al mes siguiente?"""
    f = fref.date() if isinstance(fref, datetime) else fref
    return f.day > 14 and not any(b.desde >= f and (b.desde.year, b.desde.month) == (f.year, f.month) for b in bajas(casa))


def precio_en(casa, mes, anio):
    from app.services import precios
    return precios.en(casa, mes, anio)


def proporcional_alta(casa, fref):
    """Lo trabajado en el mes en que arrancó, al precio de ese mes."""
    from app.services.pausas import parte_alta
    return round(precio_en(casa, fref.month, fref.year) * parte_alta(casa, fref), 2)


def proporcional_diferido(casa, fref):
    """Monto del proporcional de una alta día 15+ que se cobra el mes siguiente."""
    nm, na = mes_siguiente(fref.month, fref.year)
    h_sig = historial(casa, nm, na)
    if h_sig is not None:
        return float(h_sig.proporcional_anterior or 0)
    return proporcional_alta(casa, fref)


def proporcional_a_cobrar(casa):
    """Proporcional de la última alta que todavía no entró en ningún mes cerrado."""
    fref = fecha_alta(casa) if casa.activo else None
    if not fref:
        return 0.0
    cobro = mes_siguiente(fref.month, fref.year) if difiere(casa, fref) else (fref.month, fref.year)
    if any((h.anio, h.mes) >= cobro[::-1] for h in casa.historial_abonos or []):
        return 0.0
    return proporcional_alta(casa, fref)


def monto_a_facturar(casa, mes, anio, h=None):
    """(monto, proporcional anterior) que le corresponde al mes, calculado desde cero, sin mirar el monto guardado."""
    fa = casa.fecha_creacion
    if fa and (anio, mes) < (fa.year, fa.month):
        return 0.0, None
    if h is not None and h.sin_servicio:
        return 0.0, None
    if h is not None and h.cobro_alta == 'proporcional':
        alta = next((f for f, _ in altas(casa) if (f.year, f.month) == (anio, mes)), None)
        if alta:
            return proporcional_alta(casa, alta), None
    d = desglose(casa, mes, anio, hist=None)
    monto = d['total'] - d['productos'] - d['recargo']
    if not casa.activo and not casa.fecha_inactivacion and not (d['abono'] or d['pausado'] or d['es_mes_alta']):
        monto += precio_en(casa, mes, anio) * d['factor_pausa']
    return round(max(0.0, monto), 2), d['proporcional_ant'] or None


def completar_de_baja(casa):
    """Productos cargados en un mes ya cerrado, cuando la casa ya estaba de baja y no tenía registro: se cobran igual."""
    from app.models.abono_historico import AbonoHistorico
    from app.models.cierre_mes import CierreMes
    ina = casa.fecha_inactivacion
    if casa.activo or not ina:
        return
    for anio, mes in sorted({(v.fecha.year, v.fecha.month) for v in casa.visitas}):
        if ((anio, mes) < (ina.year, ina.month) or historial(casa, mes, anio) is not None
                or productos_mes(casa, mes, anio, True)[0] <= 0 or not CierreMes.query.filter_by(mes=mes, anio=anio).first()):
            continue
        monto, prop = monto_a_facturar(casa, mes, anio)
        casa.historial_abonos.append(AbonoHistorico(mes=mes, anio=anio, monto=monto, proporcional_anterior=prop, pagado=False, monto_pagado=0))


def recalcular(casa, h):
    h.monto, h.proporcional_anterior = monto_a_facturar(casa, h.mes, h.anio, h)
    h.recalcular = False
    if h.recargo and not h.recargo_perdonado:
        from app.services import mora
        h.recargo = mora.calcular(h, h.recargo_pct) or None


def _paso_al_siguiente(casa, mes, anio):
    h = historial(casa, *mes_siguiente(mes, anio))
    return h is not None and float(h.proporcional_anterior or 0) > 0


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
    from app.services.promos import cobertura, nombre as nombre_promo, precio as precio_promo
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
            total += precio_promo(v) * (v.promo_cantidad or 1)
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

    fref = fecha_alta(casa, cfg, mes, anio)
    es_mes_alta = bool(fref and (fref.year, fref.month) == (anio, mes))
    # Lo ya facturado manda sobre la fecha: con monto propio no se difirió; con proporcional en el mes siguiente, sí
    alta_diferida = (es_mes_alta and difiere(casa, fref) and not (hist is not None and float(hist.monto or 0) > 0.01)
                     or hist is not None and _paso_al_siguiente(casa, mes, anio))
    if alta_diferida and not es_mes_alta:
        fref = date(anio, mes, 15)  # alta vieja, tapada por una reactivación posterior
    pm, pa_ = mes_anterior(mes, anio)
    h_previo = historial(casa, pm, pa_)
    post_alta_diferida = (bool(fref and (fref.year, fref.month) == (pa_, pm) and difiere(casa, fref))
                          and not (h_previo is not None and float(h_previo.monto or 0) > 0.01)
                          or hist is not None and float(hist.proporcional_anterior or 0) > 0)
    from app.services.pausas import factor_mes, factor_sin_reanudacion, detalle_parcial, parte_alta
    factor = factor_mes(casa, anio, mes)
    h_mes = historial(casa, mes, anio)
    if factor < 1 and h_mes is not None and h_mes.cobro_alta == 'completo':
        factor = factor_sin_reanudacion(casa, anio, mes)
    pausado = (factor <= 0 and not (es_mes_alta and parte_alta(casa, fref) > 0)
               and (not bajas(casa) or factor_mes(casa, anio, mes, con_bajas=False) <= 0))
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
    elif es_mes_alta and pausado:
        pass
    elif es_mes_alta:
        if hist is not None:
            d['proporcional'] = float(hist.monto or 0)
        else:
            d['proporcional'] = proporcional_alta(casa, fref)
    else:
        if post_alta_diferida:
            h_prev = historial(casa, pm, pa_)
            d['productos_ant'], d['detalle_productos_ant'] = productos_mes(casa, pm, pa_, h_prev is not None)
            d['servicios_ant'], d['detalle_servicios_ant'] = servicios_mes(casa, pm, pa_)
        if hist is not None:
            d['proporcional_ant'] = float(hist.proporcional_anterior or 0)
            d['abono'] = 0.0 if pausado else float(hist.monto or 0) - d['proporcional_ant'] - d['productos_ant']
        else:
            if post_alta_diferida:
                d['proporcional_ant'] = proporcional_alta(casa, fref)
            if casa.activo or casa.fecha_inactivacion:
                d['abono'] = round(precio_en(casa, mes, anio) * factor, 2)

    # Arrancó del 1 al 7: es el mes completo, no se lo llama proporcional
    d['alta_completa'] = d['proporcional'] > 0 and d['proporcional'] >= precio_en(casa, mes, anio) - 0.01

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

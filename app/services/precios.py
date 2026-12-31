"""Precio de cada casa por mes: única forma de leerlo y cambiarlo.

- Un cambio rige desde un mes. Los meses anteriores siguen con el precio de entonces.
- casas.precio_base es el precio vigente hoy; se actualiza solo cuando empieza el mes de un cambio programado.
- No se cambia el precio de un mes si ya hay un cambio cargado para un mes posterior: primero se revierte ese.
"""
import math
import re
from datetime import datetime

from app import db
from app.models.abono_historico import AbonoHistorico
from app.models.precio_casa import PrecioCasa
from app.services import facturacion as fact

INICIO = (2000, 1)
MAXIMO = 99_999_999


class ErrorPrecio(Exception):
    pass


def leer_monto(texto):
    """'150.000', '1500.50' o '150.000,50' a float. None si no es un número válido."""
    t = str(texto if texto is not None else '').strip().replace('$', '').replace(' ', '')
    if ',' in t:
        t = t.replace('.', '').replace(',', '.')
    elif re.fullmatch(r'\d{1,3}(\.\d{3})+', t):
        t = t.replace('.', '')
    if not re.fullmatch(r'\d+(\.\d*)?', t):
        return None
    v = round(float(t), 2)
    return v if math.isfinite(v) and v <= MAXIMO else None


def _hoy():
    h = datetime.now()
    return h.month, h.year


def validar_mes(mes, anio):
    m, a = _hoy()
    if not mes or not anio or not 1 <= mes <= 12:
        raise ErrorPrecio("El mes no es válido.")
    if abs((anio * 12 + mes) - (a * 12 + m)) > 12:
        raise ErrorPrecio(f"{mes}/{anio} queda a más de un año. Revisá el año.")


def _filas(casa):
    return sorted(casa.precios, key=lambda p: (p.anio, p.mes))


def en(casa, mes, anio):
    """Precio que rige ese mes."""
    fs = _filas(casa)
    if not fs:
        return float(casa.precio_base or 0)
    previas = [p for p in fs if (p.anio, p.mes) <= (anio, mes)]
    return float((previas[-1] if previas else fs[0]).precio)


def posterior(casa, mes, anio):
    """Primer cambio cargado para después de ese mes, o None."""
    return next((p for p in _filas(casa) if (p.anio, p.mes) > (anio, mes)), None)


def programado(casa):
    """Cambio que todavía no empezó a regir, o None."""
    return posterior(casa, *_hoy())


def cambiar(casa, precio, mes, anio, con_parciales=False, recalcular=True):
    """Fija el precio desde ese mes y recalcula los meses impagos que alcanza."""
    validar_mes(mes, anio)
    p = posterior(casa, mes, anio)
    if p:
        raise ErrorPrecio(f"{casa.nombre_formateado()} ya tiene un cambio de precio desde {p.mes}/{p.anio}. "
                          "Revertilo primero desde la lista de aumentos.")
    _guardar(casa, precio, mes, anio)
    if recalcular:
        recalcular_impagos(casa, mes, anio, con_parciales)


def reiniciar(casa, precio):
    """Precio nuevo desde este mes para una casa que se restaura. Descarta lo que tuviera programado."""
    mes, anio = _hoy()
    for p in [p for p in casa.precios if (p.anio, p.mes) > (anio, mes)]:
        casa.precios.remove(p)
    _guardar(casa, precio, mes, anio)


def _guardar(casa, precio, mes, anio):
    precio = round(float(precio), 2)
    if not any((p.anio, p.mes) <= INICIO for p in casa.precios):
        casa.precios.append(PrecioCasa(anio=INICIO[0], mes=INICIO[1], precio=en(casa, mes, anio)))
    fila = next((p for p in casa.precios if (p.anio, p.mes) == (anio, mes)), None)
    pm, pa = fact.mes_anterior(mes, anio)
    if abs(en(casa, pm, pa) - precio) < 0.005:
        if fila:
            casa.precios.remove(fila)
    elif fila:
        fila.precio = precio
    else:
        casa.precios.append(PrecioCasa(anio=anio, mes=mes, precio=precio))
    casa.precio_base = en(casa, *_hoy())
    db.session.flush()


def recalcular_impagos(casa, mes, anio, con_parciales=False):
    """Vuelve a calcular desde cero los meses impagos. Repetirlo da siempre lo mismo."""
    from app.services import cobros
    for h in fact.en_orden(casa):
        if (h.anio, h.mes) < (anio, mes):
            continue
        if cobros.es_auto(h) and float(h.monto or 0) <= 0.01:  # marcado solo, porque no debía nada
            fact.recalcular(casa, h)
            if float(h.monto) > 0.01:
                cobros.desmarcar_auto(h)
            continue
        if h.pagado or (float(h.monto_pagado or 0) > 0.01 and not con_parciales):
            h.recalcular = True
            continue
        if not casa.activo and not casa.fecha_inactivacion and float(h.monto or 0) == 0:
            continue
        fact.recalcular(casa, h)


def actualizar_vigentes():
    """Pone en casas.precio_base el precio del mes en curso (cambios programados que empiezan a regir)."""
    mes, anio = _hoy()
    r = db.session.execute(db.text("""
        UPDATE casas c SET precio_base = x.precio FROM (
            SELECT DISTINCT ON (casa_id) casa_id, precio FROM precios_casa
            WHERE anio * 12 + mes <= :hoy ORDER BY casa_id, anio DESC, mes DESC
        ) x WHERE c.id = x.casa_id AND c.precio_base IS DISTINCT FROM x.precio
    """), {'hoy': anio * 12 + mes})
    db.session.commit()
    return r.rowcount


def _abonos_cobrados(casa):
    """{(año, mes): precio} de los meses ya terminados que se cobraron enteros."""
    mes, anio = _hoy()
    out = {}
    for h in casa.historial_abonos or []:
        if (h.anio, h.mes) >= (anio, mes) or h.sin_servicio or h.cobro_alta:
            continue
        d = fact.desglose(casa, h.mes, h.anio, hist=h)
        if d['es_mes_alta'] or d['alta_diferida'] or d['factor_pausa'] < 1 or d['abono'] <= 0:
            continue
        out[(h.anio, h.mes)] = round(d['abono'], 2)
    return out


def cargar_historia():
    """Una sola vez por casa: arma los precios por mes con los aumentos y las ediciones ya registradas, y con el
    abono que se cobró cada mes (hubo cambios que no quedaron registrados).
    Devuelve las casas cuya historia no coincide con el precio actual (quedan con el actual desde el último cambio)."""
    from app.models.auditoria import AuditoriaLog
    from app.models.casa import Casa, HistorialAumento, HistorialAumentoDetalle
    cambios = {}
    for d, a in db.session.query(HistorialAumentoDetalle, HistorialAumento).join(
            HistorialAumento, HistorialAumento.id == HistorialAumentoDetalle.aumento_id):
        if a.mes_desde and a.anio_desde and 1 <= a.mes_desde <= 12:
            cambios.setdefault(d.casa_id, []).append(
                (a.fecha, a.anio_desde, a.mes_desde, float(d.precio_viejo), float(d.precio_nuevo)))
    ediciones = {}
    for log in AuditoriaLog.query.filter_by(accion='CAMBIO_PRECIO'):
        m = re.fullmatch(r'(.+) — \$([\d.]+) → \$([\d.]+)', log.detalle or '')
        if m:
            ediciones.setdefault(m[1], []).append((log.fecha, log.fecha.year, log.fecha.month,
                                                   float(m[2].replace('.', '')), float(m[3].replace('.', ''))))
    raras = []
    for casa in Casa.query.all():
        if casa.precios:
            continue
        propios = cambios.get(casa.id, [])
        # Una edición puede estar anotada en los dos lados: es la misma si coincide en valores y momento
        propios = sorted(propios + [
            e for e in ediciones.get(casa.nombre_formateado(), [])
            if not any(c[1:] == e[1:] and abs((c[0] - e[0]).total_seconds()) < 60 for c in propios)
        ], key=lambda c: c[0])
        por_mes = {INICIO: propios[0][3] if propios else float(casa.precio_base or 0)}
        for _, a, m, _, nuevo in propios:
            por_mes = {k: v for k, v in por_mes.items() if k < (a, m)}
            por_mes[(a, m)] = nuevo
        actual = float(casa.precio_base or 0)
        ultimo = max(por_mes)
        if abs(por_mes[ultimo] - actual) >= 1:
            raras.append((casa.nombre_formateado(), por_mes[ultimo], actual))
        por_mes[ultimo] = actual
        cobrados = _abonos_cobrados(casa)
        # En el mes previo a un cambio registrado manda el precio que quedó anotado como anterior
        for _, a, m, viejo, _ in reversed(propios):
            previo = fact.mes_anterior(m, a)[::-1]
            if viejo > 0 and not any(c[1:3] == previo for c in propios):
                cobrados[previo] = viejo
        if cobrados:
            por_mes[INICIO] = cobrados[min(cobrados)]
        for k in sorted(cobrados):
            sig = fact.mes_siguiente(k[1], k[0])[::-1]
            por_mes.setdefault(sig, por_mes[max(x for x in por_mes if x <= sig)])
            por_mes[k] = cobrados[k]
        hoy = _hoy()[::-1]
        if ultimo <= hoy:
            por_mes[hoy] = actual
        if len(set(por_mes.values())) == 1:
            continue
        anterior = None
        for (a, m), precio in sorted(por_mes.items()):
            if anterior is None or abs(precio - anterior) >= 0.005:
                casa.precios.append(PrecioCasa(anio=a, mes=m, precio=precio))
            anterior = precio
    db.session.commit()
    return raras

"""Intereses por mora.

El día configurado (por defecto 11) a cada casa con el mes anterior impago se le
suma un recargo (por defecto 15%) sobre lo que falta pagar de ese mes. La deuda
de meses anteriores no se recarga de nuevo. El recargo queda guardado en el
AbonoHistorico del mes; al cobrar se puede perdonar (pagó 100%) o cobrar (115%).
"""
from datetime import datetime

from app import db

CLAVE_CFG = 'mora'
CLAVE_ULTIMO = 'mora_ultimo'


def _m(v):
    return f"{float(v):,.0f}".replace(',', '.')


def config():
    from app.models.configuracion import Configuracion
    c = Configuracion.get(CLAVE_CFG) or {}
    return {
        'activa': bool(c.get('activa', True)),
        'pct': float(c.get('pct', 15)),
        'dia': int(c.get('dia', 11)),
    }


def guardar_config(activa, pct, dia):
    from app.models.configuracion import Configuracion
    Configuracion.set(CLAVE_CFG, {'activa': bool(activa), 'pct': float(pct), 'dia': int(dia)})


def recargo_vigente(h):
    if h is None or not h.recargo or h.recargo_perdonado:
        return 0.0
    return float(h.recargo)


def pendientes(casa, mes, anio):
    return [h for h in (casa.historial_abonos or [])
            if h.recargo and not h.recargo_perdonado and not h.pagado
            and (h.anio, h.mes) <= (anio, mes)]


def total_pendiente(casa, mes, anio):
    return round(sum(float(h.recargo) for h in pendientes(casa, mes, anio)), 2)


def perdonar(casa, mes, anio, username):
    from app.utils import registrar_auditoria, nombre_mes
    hs = pendientes(casa, mes, anio)
    for h in hs:
        h.recargo_perdonado = True
        registrar_auditoria(username, 'PERDONAR_RECARGO',
                            f"{casa.nombre_formateado()} — {nombre_mes(h.mes)} {h.anio} — ${_m(h.recargo)}")
    return hs


def vincular_txn(hs, txn):
    for h in hs:
        h.recargo_txn = txn


def calcular(h, pct):
    """Recargo que le corresponde al mes: sobre lo que falta pagar de ese mes, descontando lo que tenga a favor."""
    from app.services import facturacion as fact
    casa = h.casa
    if casa.fecha_creacion and (h.anio, h.mes) < (casa.fecha_creacion.year, casa.fecha_creacion.month):
        return 0.0
    d = fact.desglose(casa, h.mes, h.anio, hist=h)
    base = d['total'] - d['recargo'] - float(h.monto_pagado or 0) + min(0.0, fact.saldo_anterior(casa, h.mes, h.anio))
    return round(base * float(pct or 0) / 100, 2) if base > 0.01 else 0.0


def aplicar(ahora=None):
    """Aplica el recargo del mes anterior si ya pasó el día. Idempotente."""
    from app.models.configuracion import Configuracion
    from app.models.abono_historico import AbonoHistorico
    from app.models.cierre_mes import CierreMes
    from app.services import facturacion as fact
    from app.utils import registrar_auditoria, nombre_mes

    cfg = config()
    if not cfg['activa'] or cfg['pct'] <= 0:
        return 0
    ahora = ahora or datetime.now()
    if ahora.day < cfg['dia']:
        return 0
    mes, anio = fact.mes_anterior(ahora.month, ahora.year)
    clave = f"{anio}-{mes:02d}"
    if Configuracion.get(CLAVE_ULTIMO) == clave:
        return 0
    from app.services import cobros
    cobros.tomar_turno()
    if Configuracion.get(CLAVE_ULTIMO) == clave:
        return 0
    if not CierreMes.query.filter_by(mes=mes, anio=anio).first():
        return 0

    n, total = 0, 0.0
    for h in AbonoHistorico.query.filter_by(mes=mes, anio=anio, pagado=False).all():
        if h.recargo:
            continue
        recargo = calcular(h, cfg['pct'])
        if recargo <= 0.01:
            continue
        h.recargo = recargo
        h.recargo_pct = cfg['pct']
        h.recargo_fecha = ahora
        h.recargo_perdonado = False
        n += 1
        total += float(h.recargo)

    Configuracion.set(CLAVE_ULTIMO, clave)
    registrar_auditoria('SISTEMA (Mora)', 'APLICAR_RECARGO',
                        f"{nombre_mes(mes)} {anio} — {('%g' % cfg['pct']).replace('.', ',')}% — {n} cliente(s) — ${_m(total)}")
    db.session.commit()
    return n

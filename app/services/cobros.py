"""Reglas compartidas de cobro: meses cubiertos con saldo, saldo del grupo y deshacer."""
import math
from functools import wraps

from app import db
from app.models.abono_historico import AbonoHistorico
from app.models.casa import Casa
from app.models.movimiento_saldo_grupo import MovimientoSaldoGrupo
from app.services import facturacion as fact

CUBIERTO = 'SISTEMA (Saldo a favor)'
BAJA = 'BAJA'  # mes sin servicio: nunca vuelve a cobrarse


_LLAVE_COBROS = 7302026


def tomar_turno():
    """Espera a que termine cualquier otra operación de cobro y relee los datos. Se suelta con commit o rollback."""
    if db.engine.dialect.name == 'postgresql':
        db.session.execute(db.text('SELECT pg_advisory_xact_lock(:k)'), {'k': _LLAVE_COBROS})
    db.session.expire_all()


def en_fila(f):
    """Para rutas que tocan pagos, precios, pausas o cierres: dos a la vez se pisarían los datos."""
    @wraps(f)
    def envuelta(*args, **kwargs):
        from flask import request
        if request.method == 'POST':
            tomar_turno()
        return f(*args, **kwargs)
    return envuelta


def monto_valido(valor):
    """float positivo y finito, o None."""
    try:
        monto = float(valor)
    except (TypeError, ValueError):
        return None
    return monto if math.isfinite(monto) and monto > 0 else None


def es_auto(h):
    """Mes marcado pagado por el sistema, sin plata."""
    return bool(h.pagado) and float(h.monto_pagado or 0) <= 0.01 and 'SISTEMA' in (h.cobrado_por or '')


def marcar_cubierto(h, txn_id, fecha, usuario=None, etiqueta=CUBIERTO):
    """Marca pagado un mes que no necesita plata. Sin 'SISTEMA', saldo_anterior no descontaría el crédito usado."""
    if h.cobrado_por == BAJA:
        return
    h.pagado = True
    h.mensaje_enviado = True
    h.fecha_pago = fecha
    if float(h.monto_pagado or 0) <= 0.01:
        h.cobrado_por = etiqueta
    elif usuario:
        h.cobrado_por = usuario
    h.transaccion_id = txn_id
    if txn_id not in (h.detalle_pagos or ''):
        h.detalle_pagos = f"{h.detalle_pagos}|{txn_id}:0.0" if h.detalle_pagos else f"{txn_id}:0.0"


def desmarcar_auto(h):
    h.pagado = False
    h.mensaje_enviado = False
    h.doble_instancia_enviada = False
    h.monto_pagado = 0.0
    h.cobrado_por = None
    h.fecha_pago = None
    h.transaccion_id = None
    h.detalle_pagos = None
    if h.recalcular:
        fact.recalcular(h.casa, h)


# --- PRODUCTOS MANUALES ---

def bloqueo_extra(casa, mes, anio):
    """Motivo por el que no se pueden cambiar los productos manuales del mes, o None."""
    from app.utils import nombre_mes
    fa = casa.fecha_creacion
    if fa and (anio, mes) < (fa.year, fa.month):
        return f"{casa.nombre_formateado()} todavía no era cliente en {nombre_mes(mes)} {anio}."
    if fact.desglose(casa, mes, anio, hist=fact.historial(casa, mes, anio))['alta_diferida']:
        sm, sa = fact.mes_siguiente(mes, anio)
        if fact.historial(casa, sm, sa) is not None:
            return f"Los productos de {nombre_mes(mes)} {anio} ya se facturaron en {nombre_mes(sm)} {sa}."
    q = AbonoHistorico.query.filter_by(mes=mes, anio=anio)
    if casa.grupo_id:
        q = q.join(Casa, Casa.id == AbonoHistorico.casa_id).filter(Casa.grupo_id == casa.grupo_id, Casa.activo)
    else:
        q = q.filter_by(casa_id=casa.id)
    registros = [r for r in q.all() if not es_auto(r)]
    de = "del grupo " if casa.grupo_id else ""
    if any(r.pagado for r in registros):
        return f"{nombre_mes(mes)} {anio} {de}ya está pagado. Deshacé el pago para cambiar los productos."
    if any(r.mensaje_enviado for r in registros):
        return f"Ya se envió el mensaje {de}de {nombre_mes(mes)} {anio}. Deshacé el mensaje para cambiar los productos."
    return None


# --- SALDO DEL GRUPO ---

def saldo_usable(grupo, mes, anio):
    """El saldo del grupo se usa recién en los meses posteriores al que lo generó."""
    saldo = float(grupo.saldo_a_favor or 0)
    sm, sa = grupo.saldo_desde_mes, grupo.saldo_desde_anio
    return saldo if saldo > 0.01 and sm and sa and (anio, mes) > (sa, sm) else 0.0


def mover_saldo(grupo, mes, anio, usado, generado, txns):
    """Descuenta lo usado, suma lo generado y lo anota para poder deshacerlo."""
    antes = float(grupo.saldo_a_favor or 0)
    previo = (grupo.saldo_desde_anio, grupo.saldo_desde_mes)
    grupo.saldo_a_favor_previo = None
    grupo.saldo_desde_mes_previo = None
    grupo.saldo_desde_anio_previo = None
    grupo.ultimo_saldo_aplicado = round(usado, 2)
    if usado <= 0.01 and generado <= 0.01:
        return
    db.session.add(MovimientoSaldoGrupo(
        grupo_id=grupo.id, mes=mes, anio=anio, usado=round(usado, 2), generado=round(generado, 2),
        desde_mes_previo=previo[1], desde_anio_previo=previo[0], txns='|'.join(sorted(set(txns)))))
    queda = max(0.0, antes - usado)
    desde = previo
    if generado > 0.01 and not (queda > 0.01 and all(previo) and previo > (anio, mes)):
        desde = (anio, mes)
    _fijar_saldo(grupo, queda + generado, desde)


def _fijar_saldo(grupo, saldo, desde):
    if saldo <= 0.01:
        saldo, desde = 0.0, (None, None)
    grupo.saldo_a_favor = round(saldo, 2)
    grupo.saldo_desde_anio, grupo.saldo_desde_mes = desde


def _revertir_movimientos(txns, grupo_id=None, mes=None, anio=None):
    """Devuelve el saldo de los movimientos cuyos pagos ya se deshicieron todos. True si encontró alguno."""
    from app.models.grupo import GrupoCliente
    db.session.flush()
    filtros = [MovimientoSaldoGrupo.txns.contains(t) for t in txns]
    if grupo_id:
        filtros.append(db.and_(MovimientoSaldoGrupo.grupo_id == grupo_id, MovimientoSaldoGrupo.mes == mes,
                               MovimientoSaldoGrupo.anio == anio, MovimientoSaldoGrupo.txns == ''))
    if not filtros:
        return False
    movs = MovimientoSaldoGrupo.query.filter(db.or_(*filtros)).order_by(MovimientoSaldoGrupo.id.desc()).all()
    for m in movs:
        quedan = [t for t in m.txns.split('|') if t and t not in txns]
        if quedan:
            m.txns = '|'.join(quedan)
            continue
        grupo = db.session.get(GrupoCliente, m.grupo_id)
        if grupo:
            saldo = max(0.0, float(grupo.saldo_a_favor or 0) + float(m.usado) - float(m.generado))
            _fijar_saldo(grupo, saldo, (m.desde_anio_previo, m.desde_mes_previo) if m.desde_mes_previo
                         else (grupo.saldo_desde_anio, grupo.saldo_desde_mes))
            grupo.ultimo_saldo_aplicado = 0
        db.session.delete(m)
        db.session.flush()
    return bool(movs)


# --- DESHACER ---

def txns_de(historiales):
    out = set()
    for h in historiales:
        if h.detalle_pagos:
            out |= {p.split(':')[0] for p in h.detalle_pagos.split('|') if ':' in p}
        elif h.transaccion_id:
            out.add(h.transaccion_id)
    return out


def _revertir_perdones(txns):
    """El perdón de un pago puede alcanzar meses donde ese pago no puso plata."""
    if txns:
        for h in AbonoHistorico.query.filter(AbonoHistorico.recargo_txn.in_(txns)).all():
            h.recargo_perdonado = False
            h.recargo_txn = None


def _con_todo_el_pago(txns):
    """Un pago de grupo que usó o generó saldo se deshace entero: por partes, ese saldo quedaría mal."""
    while True:
        movs = MovimientoSaldoGrupo.query.filter(db.or_(*[MovimientoSaldoGrupo.txns.contains(t) for t in txns])).all() if txns else []
        mas = txns | {t for m in movs for t in m.txns.split('|') if t}
        if mas == txns:
            return txns
        txns = mas


def _hermanos(txns):
    if not txns:
        return []
    return AbonoHistorico.query.filter(db.or_(
        AbonoHistorico.transaccion_id.in_(txns),
        *[AbonoHistorico.detalle_pagos.contains(t) for t in txns])).all()


def deshacer(historiales, casa_ids, revertir, grupo_id=None):
    """Deshace los pagos de estos meses. Devuelve (motivo de rechazo o None, si movió saldo de grupo)."""
    from app.utils import nombre_mes
    txns = _con_todo_el_pago(txns_de(historiales))
    hermanos = _hermanos(txns)
    casa_ids = set(casa_ids) | {h.casa_id for h in hermanos}
    mes, anio = historiales[0].mes, historiales[0].anio
    limite = max([(anio, mes)] + [(h.anio, h.mes) for h in hermanos])
    posteriores = [h for h in AbonoHistorico.query.filter(AbonoHistorico.casa_id.in_(casa_ids)).all()
                   if (h.anio, h.mes) > limite]
    pagos = [h for h in posteriores if float(h.monto_pagado or 0) > 0.01]
    if pagos:
        u = max(pagos, key=lambda h: (h.anio, h.mes))
        return (f"{u.casa.nombre_formateado()} tiene un pago en {nombre_mes(u.mes)} {u.anio}. "
                "Deshacé primero ese pago."), False
    if txns:
        for t in txns:
            for h in hermanos:
                if h.transaccion_id == t or t in (h.detalle_pagos or ''):
                    revertir(h, t)
    else:
        for h in historiales:
            revertir(h, "VIEJO")
    _revertir_perdones(txns)
    for h in sorted(set(hermanos) | set(historiales), key=lambda h: (h.anio, h.mes)):
        if h.recalcular and not h.pagado and float(h.monto_pagado or 0) <= 0.01:
            fact.recalcular(h.casa, h)
    for h in posteriores:
        if es_auto(h) and fact.desglose(h.casa, h.mes, h.anio, hist=h)['total'] > 0.01:
            desmarcar_auto(h)
    return None, _revertir_movimientos(txns, grupo_id, mes, anio)

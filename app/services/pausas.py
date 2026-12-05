"""Pausas y reanudaciones: única fuente de reglas.

Una pausa arranca el día 1 de un mes (`desde`) y termina el día en que se reanuda (`hasta`,
primer día con servicio). `hasta` None = sigue pausada.

Cobro de un mes:
- Pausado entero (desde <= día 1 del mes y reanuda después del último día): $0.
- Reanuda el día 1: el mes se cobra completo.
- Reanuda otro día: el mes se cobra proporcional desde ese día.

Reglas:
- Una casa tiene como máximo una pausa vigente.
- Las pausas no se superponen. El mes en que se reanudó a mitad de mes queda ocupado.
- La reanudación tiene que ser posterior al inicio de la pausa.
- No se pausan meses que ya tienen pagos.
"""
from datetime import date, datetime

from app import db
from app.models.pausa import Pausa
from app.services import facturacion as fact

MESES = ['enero', 'febrero', 'marzo', 'abril', 'mayo', 'junio', 'julio', 'agosto',
         'septiembre', 'octubre', 'noviembre', 'diciembre']


class ErrorPausa(Exception):
    pass


def _mes_txt(anio, mes):
    return f"{MESES[mes - 1]} {anio}"


def _fecha_txt(d):
    return d.strftime('%d/%m/%Y')


def _sig(anio, mes):
    return (anio + 1, 1) if mes == 12 else (anio, mes + 1)


def _ant(anio, mes):
    return (anio - 1, 12) if mes == 1 else (anio, mes - 1)


def valida(p):
    return p.hasta is None or p.hasta > p.desde


def pausada_en(p, anio, mes):
    """¿El mes entero está pausado por esta pausa?"""
    if not valida(p) or (anio, mes) < (p.desde.year, p.desde.month):
        return False
    return p.hasta is None or p.hasta >= date(*_sig(anio, mes), 1)


def _fin(reanuda):
    """Último mes (anio, mes) que ocupa una pausa que reanuda en esa fecha."""
    if reanuda.day == 1:
        return _ant(reanuda.year, reanuda.month)
    return (reanuda.year, reanuda.month)


def ocupa(p):
    """(inicio, fin) en (anio, mes) que la pausa bloquea para otras pausas. fin None = abierta."""
    return (p.desde.year, p.desde.month), (None if p.hasta is None else _fin(p.hasta))


def pausas(casa):
    return sorted([p for p in (casa.historial_pausas or []) if valida(p)], key=lambda p: (p.desde, p.id))


def vigente(casa, hoy=None):
    """Pausa abierta o que todavía no se reanudó."""
    hoy = hoy or date.today()
    vs = [p for p in pausas(casa) if p.hasta is None or p.hasta > hoy]
    return vs[-1] if vs else None


def sincronizar_flag(casa, hoy=None):
    casa.pausado = vigente(casa, hoy) is not None


def _pagos_reales(h):
    return float(h.monto_pagado or 0) > 0.01


def _auto_cero(h):
    return bool(h.pagado) and not _pagos_reales(h) and 'SISTEMA' in (h.cobrado_por or '')


def _chequear_pagos(casa, desde, reanuda):
    for h in casa.historial_abonos or []:
        if not _pagos_reales(h) or date(h.anio, h.mes, 1) < desde:
            continue
        if reanuda is None or reanuda >= date(*_sig(h.anio, h.mes), 1):
            raise ErrorPausa(f"No se puede pausar {_mes_txt(h.anio, h.mes)}: ya tiene pagos registrados.")


def _validar_reanuda(desde, reanuda):
    if reanuda <= desde:
        raise ErrorPausa(
            f"La pausa empieza el 01/{desde.month:02d}/{desde.year}: la reanudación tiene que ser posterior. "
            "Si la pausa no correspondía, usá Deshacer pausa.")


def pausar(casa, desde_anio, desde_mes, reanuda=None, usuario=None, hoy=None, ahora=None):
    """Pausa desde el 1 del mes. reanuda = primer día con servicio (opcional)."""
    if not casa.activo:
        raise ErrorPausa("No se puede pausar un cliente dado de baja.")
    desde = date(desde_anio, desde_mes, 1)
    if reanuda:
        _validar_reanuda(desde, reanuda)
    v = vigente(casa, hoy)
    if v:
        raise ErrorPausa(f"Ya está pausada desde {_mes_txt(v.desde.year, v.desde.month)}. Reanudala o deshacé esa pausa primero.")
    ini, fin = (desde.year, desde.month), (_fin(reanuda) if reanuda else None)
    for p in pausas(casa):
        p_ini, p_fin = ocupa(p)
        if (fin is None or p_ini <= fin) and (p_fin is None or ini <= p_fin):
            if p.hasta and p.hasta.day != 1 and ini == p_fin:
                raise ErrorPausa(f"Se reanudó el {_fecha_txt(p.hasta)}: la nueva pausa puede empezar desde {_mes_txt(*_sig(*p_fin))}.")
            raise ErrorPausa("Se superpone con otra pausa de este cliente.")
    _chequear_pagos(casa, desde, reanuda)
    p = Pausa(desde=desde, hasta=None, pausado_por=usuario)
    casa.historial_pausas.append(p)
    if reanuda:
        _aplicar_reanudacion(casa, p, reanuda, ahora=ahora)
    sincronizar_flag(casa, hoy)
    recalcular_abonos(casa)
    return p


def reanudar(casa, fecha, dias_visita=None, hoy=None, ahora=None):
    """fecha = primer día con servicio. Día 1: ese mes se cobra completo."""
    p = vigente(casa, hoy)
    if not p:
        raise ErrorPausa("El cliente no está pausado.")
    _aplicar_reanudacion(casa, p, fecha, dias_visita, ahora)
    sincronizar_flag(casa, hoy)
    recalcular_abonos(casa)
    return p


def _aplicar_reanudacion(casa, p, fecha, dias_visita=None, ahora=None):
    _validar_reanuda(p.desde, fecha)
    if dias_visita:
        casa.dia_visita = ','.join(sorted(dias_visita, key=int))
    if p.reanudada_en is None:
        p.fecha_reactivacion_previa = casa.fecha_reactivacion
        p.proporcional_pendiente_previo = casa.proporcional_pendiente
    p.reanudada_en = ahora or datetime.now()
    p.hasta = fecha
    if fecha.day != 1:
        hora = ahora or datetime.now()
        casa.fecha_reactivacion = datetime(fecha.year, fecha.month, fecha.day, hora.hour, hora.minute)
        casa.cobro_alta_inmediato = False
        prop = fact.calcular_proporcional(casa.fecha_reactivacion, casa.dia_visita, float(casa.precio_base or 0))
        casa.proporcional_pendiente = prop if prop > 0 else None
    else:
        casa.fecha_reactivacion = p.fecha_reactivacion_previa
        casa.proporcional_pendiente = p.proporcional_pendiente_previo


def _restaurar_reactivacion(casa, p):
    if p.reanudada_en is not None:
        casa.fecha_reactivacion = p.fecha_reactivacion_previa
        casa.proporcional_pendiente = p.proporcional_pendiente_previo


def _borrar(casa, p):
    _restaurar_reactivacion(casa, p)
    if p in casa.historial_pausas:
        casa.historial_pausas.remove(p)
    db.session.delete(p)


def pausa_del_mes(casa, anio, mes):
    return next((p for p in pausas(casa) if pausada_en(p, anio, mes)), None)


def deshacer(casa, anio, mes, solo_este_mes=False, hoy=None):
    p = pausa_del_mes(casa, anio, mes)
    if not p:
        raise ErrorPausa(f"No hay una pausa en {_mes_txt(anio, mes)}.")
    if solo_este_mes and (p.desde.year, p.desde.month) == (anio, mes):
        p.desde = date(*_sig(anio, mes), 1)
        if not valida(p):
            _borrar(casa, p)
    elif solo_este_mes:
        raise ErrorPausa("Solo se puede deshacer el primer mes de la pausa. Para otro mes, reanudá o deshacé la pausa completa.")
    else:
        _borrar(casa, p)
    sincronizar_flag(casa, hoy)
    recalcular_abonos(casa)


def corregir_reanudacion(casa, fecha, hoy=None, ahora=None):
    """Cambia la fecha de reanudación de la última pausa ya reanudada."""
    ps = [p for p in pausas(casa) if p.hasta is not None]
    if not ps:
        raise ErrorPausa("No hay pausas reanudadas para corregir.")
    p = ps[-1]
    if any(q.desde > p.desde for q in pausas(casa)):
        raise ErrorPausa("Hay una pausa posterior: corregí esa.")
    anterior = p.hasta
    _aplicar_reanudacion(casa, p, fecha, ahora=ahora)
    sincronizar_flag(casa, hoy)
    recalcular_abonos(casa)
    return anterior, p.hasta


def eliminar_ultima(casa, hoy=None):
    ps = pausas(casa)
    malas = [p for p in (casa.historial_pausas or []) if not valida(p)]
    p = (malas or ps or [None])[-1]
    if not p:
        raise ErrorPausa("No hay pausas para eliminar.")
    detalle = f"desde {p.desde}" + (f", reanuda {p.hasta}" if p.hasta else " (abierta)")
    _borrar(casa, p)
    sincronizar_flag(casa, hoy)
    recalcular_abonos(casa)
    return detalle


def recalcular_abonos(casa):
    """Ajusta los meses cerrados sin pagos reales a las pausas actuales.

    - Mes que deja de estar pausado y quedó en $0: se le asigna lo que correspondía al cerrar
      (abono o proporcional) y se le saca la marca de "pagado $0" automática.
    - No toca meses con pagos ni meses con monto ya cargado (respeta precios de ese momento).
    """
    if not casa.activo:
        return
    db.session.flush()
    for h in casa.historial_abonos or []:
        if _pagos_reales(h) or float(h.monto or 0) > 0.01:
            continue
        if h.pagado and not _auto_cero(h):
            continue
        if fact.pausado_en_mes(casa, h.mes, h.anio):
            continue
        d = fact.desglose(casa, h.mes, h.anio, hist=None)
        monto = round(d['total'] - d['productos'] - d.get('recargo', 0), 2)
        if monto <= 0.01:
            continue
        h.monto = monto
        h.proporcional_anterior = d['proporcional_ant'] or None
        if _auto_cero(h):
            h.pagado = False
            h.cobrado_por = None
            h.fecha_pago = None
            h.transaccion_id = None
            h.detalle_pagos = None
            h.mensaje_enviado = False
            h.doble_instancia_enviada = False


def fecha_form(form, campo='reanuda'):
    """Fecha 'YYYY-MM-DD' del formulario, o None."""
    v = (form.get(campo) or '').strip()
    if not v:
        return None
    try:
        return datetime.strptime(v, '%Y-%m-%d').date()
    except ValueError:
        raise ErrorPausa("Fecha inválida.")

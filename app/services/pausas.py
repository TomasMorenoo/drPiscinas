"""Pausas y reanudaciones: única fuente de reglas.

Una pausa va de `desde` (primer día sin servicio) a `hasta` (primer día con servicio).
`hasta` None = sigue pausada.

Cobro de un mes, por semanas (como el proporcional de las altas):
- Mes entero pausado: no se cobra.
- La pausa arranca a mitad de mes: se cobra lo trabajado. Trabajó hasta el día 7: 25%,
  hasta el 14: 50%, hasta el 21: 75%, más: 100%.
- Se reanuda a mitad de mes: se cobra proporcional desde ese día, en ese mismo mes.
  Día 1-7: 100%, 8-14: 75%, 15-21: 50%, 22+: 25% (corrido una semana si ya pasaron los días de visita).

Reglas:
- Una casa tiene como máximo una pausa vigente.
- Las pausas no se superponen.
- La reanudación tiene que ser posterior al inicio.
- No se pausan días de meses que ya tienen pagos.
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


def _primero(anio, mes):
    return date(anio, mes, 1)


def valida(p):
    return p.hasta is None or p.hasta > p.desde


def frac_trabajada(desde):
    """Parte del mes que se cobra cuando la pausa arranca ese día."""
    ult = desde.day - 1
    return 0.0 if ult <= 0 else 0.25 if ult <= 7 else 0.5 if ult <= 14 else 0.75 if ult <= 21 else 1.0


def frac_reanudada(hasta, dia_visita):
    """Parte del mes que se cobra cuando se reanuda ese día."""
    if hasta.day == 1:
        return 1.0
    return fact.calcular_proporcional(hasta, dia_visita, 4) / 4


def frac_pausada(p, anio, mes, dia_visita):
    """Parte del mes (0 a 1) que esta pausa deja sin cobrar."""
    if not valida(p):
        return 0.0
    ini, sig = _primero(anio, mes), _primero(*_sig(anio, mes))
    if p.desde >= sig or (p.hasta is not None and p.hasta <= ini):
        return 0.0
    antes = frac_trabajada(p.desde) if p.desde > ini else 0.0
    despues = frac_reanudada(p.hasta, dia_visita) if (p.hasta is not None and p.hasta < sig) else 0.0
    return max(0.0, 1.0 - antes - despues)


def factor_mes(casa, anio, mes, lista=None):
    """Parte del mes que se cobra (1 = completo, 0 = pausado)."""
    ps = (casa.historial_pausas or []) if lista is None else lista
    f = 1.0 - sum(frac_pausada(p, anio, mes, casa.dia_visita) for p in ps)
    return round(min(1.0, max(0.0, f)), 4)


def detalle_parcial(casa, anio, mes):
    """Si el mes se cobra en parte por una pausa: {'tipo', 'pct', 'desde', 'hasta', 'texto'}; si no, None."""
    f = factor_mes(casa, anio, mes)
    if not 0 < f < 1:
        return None
    ini, sig = _primero(anio, mes), _primero(*_sig(anio, mes))
    ps = [p for p in pausas(casa) if frac_pausada(p, anio, mes, casa.dia_visita) > 0]
    if not ps:
        return None
    arranca = next((p for p in ps if ini < p.desde < sig), None)
    termina = next((p for p in ps if p.hasta is not None and ini < p.hasta < sig), None)
    pct = _pct(f)
    if arranca and termina:
        tipo = 'ambos'
        texto = f"Proporcional trabajado ({pct} del mes): pausa del {arranca.desde.strftime('%d/%m')} al {termina.hasta.strftime('%d/%m')}"
    elif arranca:
        tipo = 'trabajado'
        texto = f"Proporcional trabajado ({pct} del mes): pausa desde el {arranca.desde.strftime('%d/%m')}"
    else:
        tipo = 'reanuda'
        texto = f"Proporcional ({pct} del mes): servicio reanudado el {termina.hasta.strftime('%d/%m')}"
    return {'tipo': tipo, 'pct': pct, 'factor': f, 'desde': (arranca or termina).desde,
            'hasta': (termina or arranca).hasta, 'texto': texto}


def pausada_en(p, anio, mes):
    """¿El mes entero está pausado por esta pausa?"""
    if not valida(p) or p.desde > _primero(anio, mes):
        return False
    return p.hasta is None or p.hasta >= _primero(*_sig(anio, mes))


def pausas(casa):
    return sorted([p for p in (casa.historial_pausas or []) if valida(p)], key=lambda p: (p.desde, p.id))


def vigente(casa, hoy=None):
    """Pausa abierta o que todavía no se reanudó."""
    hoy = hoy or date.today()
    vs = [p for p in pausas(casa) if p.hasta is None or p.hasta > hoy]
    return vs[-1] if vs else None


def sincronizar_flag(casa, hoy=None):
    casa.pausado = vigente(casa, hoy) is not None


def sincronizar_flags():
    """Ajusta casas.pausado de todas las casas activas a sus pausas (las que se reanudan solas por fecha)."""
    db.session.execute(db.text("""
        UPDATE casas c SET pausado = x.v FROM (
            SELECT c2.id, EXISTS (
                SELECT 1 FROM pausas p WHERE p.casa_id = c2.id
                  AND (p.hasta IS NULL OR (p.hasta > p.desde AND p.hasta > CURRENT_DATE))
            ) AS v FROM casas c2 WHERE c2.activo
        ) x
        WHERE c.id = x.id AND c.pausado IS DISTINCT FROM x.v
    """))
    db.session.commit()


def _pagos_reales(h):
    return float(h.monto_pagado or 0) > 0.01


def _auto_cero(h):
    return bool(h.pagado) and not _pagos_reales(h) and 'SISTEMA' in (h.cobrado_por or '')


def _meses(desde, hasta):
    """(anio, mes) que toca el rango; hasta None = solo el primero."""
    a, m = desde.year, desde.month
    fin = (desde.year, desde.month) if hasta is None else ((hasta - _un_dia()).year, (hasta - _un_dia()).month)
    out = []
    while (a, m) <= fin:
        out.append((a, m))
        a, m = _sig(a, m)
    return out


def _un_dia():
    from datetime import timedelta
    return timedelta(days=1)


def _validar(casa, desde, reanuda, excluir=None):
    if reanuda and reanuda <= desde:
        raise ErrorPausa(
            f"La pausa empieza el {_fecha_txt(desde)}: la reanudación tiene que ser posterior. "
            "Si la pausa no correspondía, usá Deshacer pausa.")
    for p in pausas(casa):
        if p is excluir:
            continue
        if (reanuda is None or p.desde < reanuda) and (p.hasta is None or desde < p.hasta):
            if p.hasta:
                raise ErrorPausa(f"Se superpone con la pausa del {_fecha_txt(p.desde)} al {_fecha_txt(p.hasta)}.")
            raise ErrorPausa(f"Se superpone con la pausa abierta desde el {_fecha_txt(p.desde)}.")
    nueva = Pausa(desde=desde, hasta=reanuda)
    for h in casa.historial_abonos or []:
        if not _pagos_reales(h) or date(h.anio, h.mes, 1) < date(desde.year, desde.month, 1):
            continue
        if frac_pausada(nueva, h.anio, h.mes, casa.dia_visita) > 0:
            raise ErrorPausa(f"No se puede pausar {_mes_txt(h.anio, h.mes)}: ya tiene pagos registrados.")


def pausar(casa, desde, reanuda=None, usuario=None, hoy=None):
    """desde = primer día sin servicio. reanuda = primer día con servicio (opcional)."""
    antes = _foto(casa)
    if not casa.activo:
        raise ErrorPausa("No se puede pausar un cliente dado de baja.")
    v = vigente(casa, hoy)
    if v:
        raise ErrorPausa(f"Ya está pausada desde el {_fecha_txt(v.desde)}. Reanudala o deshacé esa pausa primero.")
    _validar(casa, desde, reanuda)
    p = Pausa(desde=desde, hasta=reanuda, pausado_por=usuario)
    if reanuda:
        p.reanudada_en = datetime.now()
    casa.historial_pausas.append(p)
    sincronizar_flag(casa, hoy)
    recalcular_abonos(casa, antes)
    return p


def reanudar(casa, fecha, dias_visita=None, hoy=None):
    """fecha = primer día con servicio."""
    antes = _foto(casa)
    p = vigente(casa, hoy)
    if not p:
        raise ErrorPausa("El cliente no está pausado.")
    if dias_visita:
        casa.dia_visita = ','.join(sorted(dias_visita, key=int))
    _cambiar_reanuda(casa, p, fecha)
    sincronizar_flag(casa, hoy)
    recalcular_abonos(casa, antes)
    return p


def _soltar_reactivacion_vieja(casa, p):
    """Versiones anteriores cobraban la reanudación con fecha_reactivacion: se deshace."""
    fr = casa.fecha_reactivacion
    if p.hasta and fr and fr.date() == p.hasta:
        casa.fecha_reactivacion = p.fecha_reactivacion_previa if p.reanudada_en else None
        casa.proporcional_pendiente = p.proporcional_pendiente_previo if p.reanudada_en else None


def _cambiar_reanuda(casa, p, fecha):
    _validar(casa, p.desde, fecha, excluir=p)
    _soltar_reactivacion_vieja(casa, p)
    p.hasta = fecha
    p.reanudada_en = datetime.now()
    p.fecha_reactivacion_previa = None
    p.proporcional_pendiente_previo = None


def _borrar(casa, p):
    _soltar_reactivacion_vieja(casa, p)
    if p in casa.historial_pausas:
        casa.historial_pausas.remove(p)
    db.session.delete(p)


def pausa_del_mes(casa, anio, mes):
    return next((p for p in pausas(casa) if pausada_en(p, anio, mes)), None)


def deshacer(casa, anio, mes, solo_este_mes=False, hoy=None):
    antes = _foto(casa)
    p = pausa_del_mes(casa, anio, mes)
    if not p:
        raise ErrorPausa(f"No hay una pausa en {_mes_txt(anio, mes)}.")
    if solo_este_mes and (p.desde.year, p.desde.month) == (anio, mes):
        p.desde = _primero(*_sig(anio, mes))
        if not valida(p):
            _borrar(casa, p)
    elif solo_este_mes:
        raise ErrorPausa("Solo se puede deshacer el primer mes de la pausa. Para otro mes, reanudá o deshacé la pausa completa.")
    else:
        _borrar(casa, p)
    sincronizar_flag(casa, hoy)
    recalcular_abonos(casa, antes)


def corregir_reanudacion(casa, fecha, hoy=None):
    """Cambia la fecha de reanudación de la última pausa ya reanudada."""
    antes = _foto(casa)
    ps = [p for p in pausas(casa) if p.hasta is not None]
    if not ps:
        raise ErrorPausa("No hay pausas reanudadas para corregir.")
    p = ps[-1]
    if any(q.desde > p.desde for q in pausas(casa)):
        raise ErrorPausa("Hay una pausa posterior: corregí esa.")
    anterior = p.hasta
    _cambiar_reanuda(casa, p, fecha)
    sincronizar_flag(casa, hoy)
    recalcular_abonos(casa, antes)
    return anterior, p.hasta


def eliminar_ultima(casa, hoy=None):
    antes = _foto(casa)
    ps = pausas(casa)
    malas = [p for p in (casa.historial_pausas or []) if not valida(p)]
    p = (malas or ps or [None])[-1]
    if not p:
        raise ErrorPausa("No hay pausas para eliminar.")
    detalle = f"desde {p.desde}" + (f", reanuda {p.hasta}" if p.hasta else " (abierta)")
    _borrar(casa, p)
    sincronizar_flag(casa, hoy)
    recalcular_abonos(casa, antes)
    return detalle


def _foto(casa):
    return [Pausa(desde=p.desde, hasta=p.hasta) for p in pausas(casa)]


def recalcular_abonos(casa, antes=None):
    """Ajusta los meses cerrados sin pagos a las pausas actuales.

    - Meses tocados por una pausa (enteros o parciales): se recalcula el monto.
    - Mes que dejó de estar pausado y quedó en $0: se le asigna lo que corresponde.
    - Se saca la marca de "pagado $0" automática si ahora debe algo.
    - No toca meses con pagos ni meses marcados pagados a mano.
    """
    if not casa.activo:
        return
    db.session.flush()
    for h in casa.historial_abonos or []:
        if _pagos_reales(h) or (h.pagado and not _auto_cero(h)):
            continue
        nuevo = factor_mes(casa, h.anio, h.mes)
        viejo = nuevo if antes is None else factor_mes(casa, h.anio, h.mes, antes)
        if abs(nuevo - viejo) < 0.0001 and float(h.monto or 0) > 0.01:
            continue
        d = fact.desglose(casa, h.mes, h.anio, hist=None)
        monto = round(max(0.0, d['total'] - d['productos'] - d.get('recargo', 0)), 2)
        if abs(monto - float(h.monto or 0)) <= 0.01:
            continue
        h.monto = monto
        h.proporcional_anterior = d['proporcional_ant'] or None
        if monto > 0.01 and _auto_cero(h):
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


def _pct(f):
    return f"{int(round(f * 100))}%"


def resumen(casa, desde, reanuda, excluir=None):
    """Líneas de texto de cómo se cobra con esa pausa. Lanza ErrorPausa si no es válida."""
    _validar(casa, desde, reanuda, excluir=excluir)
    p = Pausa(desde=desde, hasta=reanuda)
    filas = []
    for a, m in _meses(desde, reanuda):
        filas.append((a, m, round(1 - frac_pausada(p, a, m, casa.dia_visita), 4)))
    lineas = []
    i = 0
    while i < len(filas):
        a, m, f = filas[i]
        if f <= 0:
            j = i
            while j + 1 < len(filas) and filas[j + 1][2] <= 0:
                j += 1
            if reanuda is None and j == len(filas) - 1:
                break
            txt = _mes_txt(a, m) if j == i else f"De {_mes_txt(a, m)} a {_mes_txt(filas[j][0], filas[j][1])}"
            lineas.append(f"{txt[0].upper()}{txt[1:]}: no se cobra.")
            i = j + 1
            continue
        es_ini = (a, m) == (desde.year, desde.month) and desde.day > 1
        es_fin = reanuda is not None and (a, m) == (reanuda.year, reanuda.month)
        if es_fin and not es_ini:
            i += 1
            continue
        if f < 1:
            motivo = "lo trabajado antes y después de la pausa" if es_fin else "lo trabajado antes de la pausa"
            lineas.append(f"{_mes_txt(a, m).capitalize()}: se cobra proporcional a {motivo} ({_pct(f)}).")
        else:
            lineas.append(f"{_mes_txt(a, m).capitalize()}: se cobra completo.")
        i += 1
    if reanuda is None:
        a, m = desde.year, desde.month
        if desde.day > 1:
            a, m = _sig(a, m)
        lineas.append(f"Desde {_mes_txt(a, m)} no se cobra hasta que se reanude.")
    else:
        a, m = reanuda.year, reanuda.month
        f = frac_reanudada(reanuda, casa.dia_visita)
        if (a, m) == (desde.year, desde.month):
            lineas.append(f"Se le cobra completo a partir de {_mes_txt(*_sig(a, m))}.")
        elif f < 1:
            lineas.append(f"Se le cobra proporcional a partir de {_mes_txt(a, m)} ({_pct(f)}) y completo desde {_mes_txt(*_sig(a, m))}.")
        else:
            lineas.append(f"Se le cobra completo a partir de {_mes_txt(a, m)}.")
    return lineas

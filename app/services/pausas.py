"""Pausas y reanudaciones: única fuente de reglas.

Una pausa va de `desde` (primer día sin servicio) a `hasta` (primer día con servicio).
`hasta` None = sigue pausada.

Cobro de un mes, por semanas (como el proporcional de las altas):
- Mes entero pausado: no se cobra.
- La pausa arranca a mitad de mes: se cobra lo trabajado. Trabajó hasta el día 7: 25%,
  hasta el 14: 50%, hasta el 21: 75%, más: 100%.
- Se reanuda a mitad de mes: cuenta desde el primer día de visita marcado a partir de esa fecha.
  Día 1-7: 100%, 8-14: 75%, 15-21: 50%, 22+: 25%. Si ese día ya es del mes siguiente, este no se cobra.
- Si ese día es el 15 o después y antes no se trabajó ese mes, el proporcional y los productos se cobran al mes
  siguiente (como un alta). Si antes de la pausa se trabajó, todo se cobra en el mismo mes.

Reglas:
- Una casa tiene como máximo una pausa vigente.
- Las pausas no se superponen.
- La reanudación tiene que ser posterior al inicio.
- No se pausan días de meses que ya tienen pagos.
"""
from datetime import date, datetime, timedelta
from types import SimpleNamespace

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
    d = dia_que_cuenta(hasta, dia_visita)
    if d.month != hasta.month:
        return 0.0
    return fact.calcular_proporcional(d, dia_visita, 4) / 4


def dia_que_cuenta(hasta, dia_visita):
    """Primer día de visita marcado desde que se reanuda. Sin días marcados, el de la reanudación."""
    dias = fact._dias_visita(dia_visita)
    return next((d for d in (hasta + timedelta(days=i) for i in range(7)) if d.weekday() in dias), hasta)


def reanudaciones_diferidas(casa, altas, lista=None):
    """{fecha que cuenta: días de visita} de las reanudaciones que se cobran al mes siguiente."""
    ps = sorted((p for p in ((casa.historial_pausas or []) if lista is None else lista) if valida(p)), key=lambda p: p.desde)
    out = {}
    meses = {(f.year, f.month) for f in altas if fact.difiere(casa, f)}
    for p in ps:
        if p.hasta is None:
            continue
        dias = _dias(casa, p)
        d = dia_que_cuenta(p.hasta, dias)
        k = (d.year, d.month)
        # Si el mes anterior ya pasa su proporcional a este, este se cobra en el mes: no se arrastra dos veces
        if d.day < 15 or d.month != p.hasta.month or _ant(*k) in meses or not fact.difiere(casa, d):
            continue
        # Se volvió a pausar antes del día de visita: manda la otra pausa
        if any(q is not p and q.desde <= d and (q.hasta is None or q.hasta > p.hasta) for q in ps):
            continue
        en_mes = [(f, x) for f, x in altas.items() if (f.year, f.month) == k]
        if any(f.date() >= p.hasta for f, _ in en_mes):
            continue
        ini, parte = _primero(*k), 1.0
        if en_mes:
            f, x = max(en_mes, key=lambda y: y[0])
            ini, parte = f.date(), fact.calcular_proporcional(f, x, 4) / 4
        previas = [q for q in ps if q is not p and q.desde < p.desde] + [SimpleNamespace(desde=p.desde, hasta=None, dia_visita=None)]
        if (_trabajado(casa, *k, ini, parte, previas) > 0
                or _trabajado(casa, *k, d, fact.calcular_proporcional(d, dias, 4) / 4, ps) <= 0):
            continue
        out[datetime(d.year, d.month, d.day, 12)] = dias
        meses.add(k)
    return out


def _dias(casa, p):
    return casa.dia_visita if p.dia_visita is None else p.dia_visita


def _trabajado(casa, anio, mes, desde, parte, lista=None, con_bajas=True):
    """Parte del mes con servicio, sumando cada tramo trabajado. `parte` es lo que se cobra si arranca en
    `desde` y sigue hasta fin de mes."""
    sig = _primero(*_sig(anio, mes))
    total = 0.0
    cuenta = desde
    tramos = list((casa.historial_pausas or []) if lista is None else lista) + (fact.bajas(casa) if con_bajas else [])
    for p in sorted((p for p in tramos if valida(p)),
                    key=lambda p: p.desde):
        if p.desde >= sig:
            break
        if p.hasta is not None and p.hasta <= desde:
            continue
        if p.desde > cuenta:  # si se volvió a pausar antes del día de visita, no hubo servicio
            total += max(0.0, parte + frac_trabajada(p.desde) - 1.0)
        if p.hasta is None or p.hasta >= sig:
            parte = 0.0
            break
        desde, cuenta, parte = p.hasta, dia_que_cuenta(p.hasta, _dias(casa, p)), frac_reanudada(p.hasta, _dias(casa, p))
    return round(min(1.0, total + parte), 4)


def parte_alta(casa, fecha, lista=None):
    """Parte del mes de alta que se cobra: desde que arrancó, menos lo que estuvo pausada después."""
    f = fecha.date() if isinstance(fecha, datetime) else fecha
    return _trabajado(casa, f.year, f.month, f, fact.calcular_proporcional(f, fact.dias_alta(casa, fecha, lista), 4) / 4, lista)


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


def factor_mes(casa, anio, mes, lista=None, con_bajas=True):
    """Parte del mes que se cobra (1 = completo, 0 = pausado)."""
    return _trabajado(casa, anio, mes, _primero(anio, mes), 1.0, lista, con_bajas)


def factor_sin_reanudacion(casa, anio, mes):
    """Parte del mes si se cobra completo aunque se haya reanudado a mitad de mes ("cobrar sin proporcional")."""
    f = next((f.date() for f in reanudaciones_diferidas(casa, fact.altas_propias(casa)) if (f.year, f.month) == (anio, mes)), None)
    return factor_mes(casa, anio, mes, [p for p in casa.historial_pausas or [] if not f or p.desde > f])


def detalle_parcial(casa, anio, mes):
    """Si el mes se cobra en parte por una pausa: {'tipo', 'pct', 'desde', 'hasta', 'texto'}; si no, None."""
    f = factor_mes(casa, anio, mes)
    h = fact.historial(casa, mes, anio)
    if not 0 < f < 1 or h is not None and h.cobro_alta == 'completo':
        return None
    ini, sig = _primero(anio, mes), _primero(*_sig(anio, mes))
    ps = [p for p in pausas(casa) if frac_pausada(p, anio, mes, _dias(casa, p)) > 0]
    baja = next((b for b in fact.bajas(casa) if ini < b.desde < sig), None)
    if not ps and not baja:
        return None
    if baja and not any(ini < p.desde < sig or p.hasta and ini < p.hasta < sig for p in ps):
        return {'tipo': 'trabajado', 'pct': _pct(f), 'factor': f, 'desde': baja.desde, 'hasta': None,
                'texto': f"Proporcional trabajado ({_pct(f)} del mes): baja el {baja.desde.strftime('%d/%m')}"}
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
    if baja:
        texto += f", baja el {baja.desde.strftime('%d/%m')}"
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
    return timedelta(days=1)


def _partes(casa, anio, mes, lista=None):
    """De qué depende el cobro del mes: lo trabajado en él y lo que arrastra de una alta."""
    pa, pm = _ant(anio, mes)
    out = [factor_mes(casa, anio, mes, lista)]
    for m, a in ((mes, anio), (pm, pa)):
        f = fact.fecha_alta(casa, mes=m, anio=a, lista=lista)
        de_ese_mes = bool(f) and (f.year, f.month) == (a, m)
        out += [parte_alta(casa, f, lista), fact.difiere(casa, f)] if de_ese_mes else [None, None]
    h = fact.historial(casa, mes, anio)
    if h is not None and h.cobro_alta == 'proporcional':
        out += [parte_alta(casa, f, lista) for f, _ in fact.altas(casa, lista) if (f.year, f.month) == (anio, mes)]
    return out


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
    quedan = [p for p in pausas(casa) if p is not excluir]
    nuevas = quedan + [Pausa(desde=desde, hasta=reanuda, dia_visita=casa.dia_visita)]
    antes = quedan + ([excluir] if excluir is not None and excluir.hasta is not None else [])
    for h in casa.historial_abonos or []:
        if _pagos_reales(h) and _partes(casa, h.anio, h.mes, nuevas) != _partes(casa, h.anio, h.mes, antes):
            raise ErrorPausa(f"No se puede: cambia lo que se cobra en {_mes_txt(h.anio, h.mes)}, que ya tiene pagos registrados. "
                             "Deshacé primero ese pago.")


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
        p.dia_visita = casa.dia_visita or ''
        p.reanudada_en = datetime.now()
    casa.historial_pausas.append(p)
    sincronizar_flag(casa, hoy)
    recalcular_abonos(casa, antes)
    return p


def quitar_futura(casa, hoy=None):
    """Al dar de baja: saca la pausa que todavía no empezó."""
    p = vigente(casa, hoy)
    if p and p.desde >= (hoy or date.today()):
        antes = _foto(casa)
        _borrar(casa, p)
        recalcular_abonos(casa, antes)


def volver_de_baja(casa, baja, hoy, usuario=None):
    """Vuelve el servicio hoy: cierra la pausa que había. Con `baja` (misma baja y vuelta en el mes), los días de baja
    quedan como una pausa, así se cobra lo trabajado antes y después."""
    antes = _foto(casa)
    for p in pausas(casa):
        if p.desde >= hoy:
            _borrar(casa, p)
            continue
        if p.hasta is None or p.hasta > hoy:
            p.hasta = hoy
            p.dia_visita = casa.dia_visita or ''
            p.reanudada_en = datetime.now()
        if baja and p.desde <= baja:
            baja = max(baja, p.hasta)
    if baja and baja < hoy:
        casa.historial_pausas.append(Pausa(desde=baja, hasta=hoy, pausado_por=usuario, dia_visita=casa.dia_visita or '',
                                           reanudada_en=datetime.now()))
    sincronizar_flag(casa, hoy)
    recalcular_abonos(casa, antes)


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
    de_baja = fr and any(v[0][:10] == fr.date().isoformat() for v in casa.vueltas or [])  # volvió de una baja: esa fecha queda
    if p.hasta and fr and fr.date() == p.hasta and not de_baja:
        casa.fecha_reactivacion = p.fecha_reactivacion_previa if p.reanudada_en else None
        casa.proporcional_pendiente = p.proporcional_pendiente_previo if p.reanudada_en else None


def _cambiar_reanuda(casa, p, fecha):
    _validar(casa, p.desde, fecha, excluir=p)
    _soltar_reactivacion_vieja(casa, p)
    p.hasta = fecha
    p.dia_visita = casa.dia_visita or ''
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
    ini, sig = _primero(anio, mes), _primero(*_sig(anio, mes))
    p = pausa_del_mes(casa, anio, mes) or next(
        (x for x in reversed(pausas(casa)) if x.desde < sig and (x.hasta is None or x.hasta > ini)), None)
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


def eliminar(casa, pausa_id, hoy=None):
    antes = _foto(casa)
    p = next((x for x in (casa.historial_pausas or []) if x.id == pausa_id), None)
    if not p:
        raise ErrorPausa("Esa pausa ya no existe. Actualizá la página.")
    detalle = f"desde {p.desde}" + (f", reanuda {p.hasta}" if p.hasta else " (abierta)")
    _borrar(casa, p)
    sincronizar_flag(casa, hoy)
    recalcular_abonos(casa, antes)
    return detalle


def _foto(casa):
    return [Pausa(desde=p.desde, hasta=p.hasta, dia_visita=p.dia_visita) for p in pausas(casa)]


def recalcular_abonos(casa, antes=None):
    """Ajusta los meses cerrados sin pagos a las pausas actuales.

    - Meses tocados por una pausa (enteros o parciales): se recalcula el monto.
    - Mes que dejó de estar pausado y quedó en $0: se le asigna lo que corresponde.
    - Se saca la marca de "pagado $0" automática si ahora debe algo.
    - No toca meses con pagos ni meses marcados pagados a mano.
    """
    db.session.flush()
    for h in fact.en_orden(casa):
        if _pagos_reales(h) or (h.pagado and not _auto_cero(h)):
            if antes is not None and _partes(casa, h.anio, h.mes) != _partes(casa, h.anio, h.mes, antes):
                h.recalcular = True
            continue
        cambia = antes is not None and _partes(casa, h.anio, h.mes) != _partes(casa, h.anio, h.mes, antes)
        if not cambia and (float(h.monto or 0) > 0.01 or not casa.activo):
            continue
        monto, prop = fact.monto_a_facturar(casa, h.mes, h.anio, h)
        if abs(monto - float(h.monto or 0)) <= 0.01:
            continue
        h.monto = monto
        h.proporcional_anterior = prop
        if h.recargo and not h.recargo_perdonado:
            from app.services import mora
            h.recargo = mora.calcular(h, h.recargo_pct) or None
        if monto > 0.01 and _auto_cero(h):
            h.pagado = False
            h.cobrado_por = None
            h.fecha_pago = None
            h.transaccion_id = None
            h.detalle_pagos = None
            h.mensaje_enviado = False
            h.doble_instancia_enviada = False
    fact.completar_de_baja(casa)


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
    otras = [q for q in pausas(casa) if q is not excluir]
    cuenta = dia_que_cuenta(reanuda, casa.dia_visita) if reanuda else None
    pasa = bool(reanuda) and any(f.date() == cuenta for f, _ in fact.altas(casa, otras + [p]) if fact.difiere(casa, f))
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
        if cuenta != reanuda:
            lineas.append(f"Cuenta desde el {_fecha_txt(cuenta)}, su primer día de visita.")
        if pasa:
            sa, sm = _sig(a, m)
            lineas.append(f"{_mes_txt(a, m).capitalize()}: no se cobra. El proporcional ({_pct(f)}) y sus productos pasan a {_mes_txt(sa, sm)}, que además se cobra completo.")
        elif f <= 0 or (a, m) == (desde.year, desde.month) and desde.day > 1:
            lineas.append(f"Se le cobra completo a partir de {_mes_txt(*_sig(a, m))}.")
        elif f < 1:
            lineas.append(f"Se le cobra proporcional a partir de {_mes_txt(a, m)} ({_pct(f)}) y completo desde {_mes_txt(*_sig(a, m))}.")
        else:
            lineas.append(f"Se le cobra completo a partir de {_mes_txt(a, m)}.")
    return lineas

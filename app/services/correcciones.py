"""Correcciones puntuales de datos. Cada una se aplica una sola vez y solo si los datos siguen como cuando se revisaron."""
from datetime import date

from app import db


def altos_50():
    """Volvió el 16/11/2026: noviembre queda en $0 y el medio mes con sus productos se cobra en diciembre, sin mora."""
    from app.models.casa import Casa
    from app.services import cobros, facturacion as fact
    from app.utils import registrar_auditoria
    cobros.tomar_turno()
    casa = db.session.get(Casa, 15)
    if casa is None or casa.nombre_formateado() != 'Altos 50':
        return None
    nov, dic = fact.historial(casa, 11, 2026), fact.historial(casa, 12, 2026)
    buena, sobra = date(2026, 11, 16), date(2026, 11, 13)
    ps = {p.hasta: p for p in casa.historial_pausas if p.desde == date(2026, 11, 1)}
    if (sobra not in ps or buena not in ps or nov is None or float(nov.monto or 0) != 99000
            or any(h is not None and (h.pagado or float(h.monto_pagado or 0) > 0) for h in (nov, dic))):
        return None
    casa.historial_pausas.remove(ps[sobra])
    db.session.delete(ps[sobra])
    casa.fecha_reactivacion = None
    db.session.flush()
    for h in (nov, dic):
        if h is not None:
            fact.recalcular(casa, h)
            db.session.flush()
    nov.recargo = nov.recargo_pct = nov.recargo_fecha = None
    registrar_auditoria('SISTEMA (Corrección)', 'CORREGIR_MES',
                        'Altos 50 — volvió el 16/11/2026: noviembre $0 y su proporcional con productos pasa a diciembre, sin mora')
    return 'Altos 50: noviembre pasa a diciembre, sin mora'


def _diciembre(casa_id, nombre, guardado, correcto, pausa=None):
    """Rehace diciembre de 2026 de una casa que quedó con aumentos de más o con una pausa que no iba."""
    from app.models.casa import Casa
    from app.services import cobros, facturacion as fact
    from app.utils import registrar_auditoria
    cobros.tomar_turno()
    casa = db.session.get(Casa, casa_id)
    if casa is None or casa.nombre_formateado() != nombre:
        return None
    dic = fact.historial(casa, 12, 2026)
    if dic is None or abs(float(dic.monto or 0) - guardado) > 0.01 or dic.pagado or float(dic.monto_pagado or 0) > 0:
        return None
    for p in [p for p in casa.historial_pausas if pausa and (p.desde, p.hasta) == pausa]:
        casa.historial_pausas.remove(p)
        db.session.delete(p)
    db.session.flush()
    fact.recalcular(casa, dic)
    if abs(float(dic.monto) - correcto) > 0.01:
        raise ValueError(f"daba {dic.monto} y tenía que dar {correcto}")
    registrar_auditoria('SISTEMA (Corrección)', 'CORREGIR_MES', f"{nombre} — Dic 2026: de ${guardado:.0f} a ${correcto:.0f}")
    return f"{nombre}: diciembre de {guardado:.0f} a {correcto:.0f}"


def araucarias_39():
    return _diciembre(232, 'Araucarias 39', 120000, 190000, (date(2026, 12, 16), date(2026, 12, 17)))


def hipico_58():
    return _diciembre(169, 'Hipico 58', 213959.6, 178500)


def altos_ii_43():
    return _diciembre(106, 'Altos II 43', 122400, 102000)


def altos_10():
    return _diciembre(170, 'Altos 10', 92969.48, 77625)


def greenville_i_7():
    # Incluye 13000 de productos de noviembre
    return _diciembre(224, 'Greenville I 7', 251000, 203000)


def aplicar():
    for corregir in (altos_50, araucarias_39, hipico_58, altos_ii_43, altos_10, greenville_i_7):
        try:
            hecho = corregir()
            db.session.commit()
            if hecho:
                print(f"  {hecho}")
        except Exception as e:
            db.session.rollback()
            print(f"[WARN] corrección {corregir.__name__}: {e}")

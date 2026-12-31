"""Comprobante de servicio (no fiscal) de una casa para un mes."""
from datetime import date

from app.services import facturacion as fact

CLAVE_EMISOR = 'emisor_comprobante'
CONDICIONES_IVA = ['Monotributo', 'Responsable inscripto', 'Exento', 'Consumidor final']
CAMPOS = ['nombre', 'cuit', 'condicion_iva', 'direccion', 'telefono', 'email', 'formas_pago']
DEFAULT = {'nombre': 'Dr. Piscinas', 'cuit': '', 'condicion_iva': '', 'direccion': '', 'telefono': '',
           'email': '', 'formas_pago': 'Efectivo.'}


def emisor():
    from app.models.configuracion import Configuracion
    return {**DEFAULT, **(Configuracion.get(CLAVE_EMISOR) or {})}


def guardar_emisor(datos):
    from app.models.configuracion import Configuracion
    Configuracion.set(CLAVE_EMISOR, {k: (datos.get(k) or '').strip() for k in CAMPOS})


def _productos(casa, anio, mes, congelado):
    from app.services.promos import cobertura, nombre as nombre_promo, precio as precio_promo
    items = {}
    for v in sorted(casa.visitas, key=lambda v: v.fecha):
        if (v.fecha.year, v.fecha.month) != (anio, mes):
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
            k = (vp.product.nombre.strip(), (vp.product.unidad or '').strip(), precio)
            items[k] = items.get(k, 0.0) + cant
        if v.promo:
            k = (nombre_promo(v), '', precio_promo(v))
            items[k] = items.get(k, 0.0) + (v.promo_cantidad or 1)
    out = []
    for (nombre, unidad, precio), cant in items.items():
        cs = str(int(cant)) if float(cant).is_integer() else str(cant).replace('.', ',')
        out.append({'nombre': nombre[:1].upper() + nombre[1:], 'cant': f"{cs} {unidad}".strip(),
                    'unit': precio, 'total': round(precio * cant, 2)})
    return out


def datos(casa, anio, mes):
    from app.services import mora
    hist = fact.historial(casa, mes, anio)
    d = fact.desglose(casa, mes, anio, hist=hist)
    abono = round(d['abono'] + d['proporcional'] + d['proporcional_ant'], 2)
    subtotal = round(abono + d['productos'] + d['productos_ant'], 2)
    saldo_ant = casa.obtener_saldo_anterior(mes, anio)
    pagado = float(hist.monto_pagado or 0) if hist else 0.0
    total = round(subtotal + d['recargo'] + saldo_ant - pagado, 2)
    cfg = mora.config()
    sa, sm = (anio + 1, 1) if mes == 12 else (anio, mes + 1)
    dia_limite = max(cfg['dia'] - 1, 1)
    from app.utils import MESES_LARGO
    periodo = f"{MESES_LARGO[mes - 1]} {anio}"
    if d['pausa_parcial'] or d['proporcional'] > 0 and not d['alta_completa']:
        abono_txt = f"Mantenimiento proporcional del mes — {periodo}"
    else:
        abono_txt = f"Mantenimiento mensual de pileta — {periodo}"
    return {
        'emisor': emisor(),
        'numero': f"{anio}{mes:02d}-{casa.id:05d}",
        'emision': date.today(),
        'casa': casa,
        'cliente': casa.nombre_cliente or '',
        'periodo': periodo,
        'vence': date(sa, sm, dia_limite),
        'abono_txt': abono_txt,
        'abono': abono,
        'productos': _productos(casa, anio, mes, hist is not None) if d['productos'] > 0 else [],
        'servicios': d['detalle_servicios'],
        'subtotal': subtotal,
        'recargo': d['recargo'],
        'saldo_anterior': saldo_ant,
        'pagado': pagado,
        'total': max(total, 0.0),
        'saldado': total <= 0.01,
        'mora': cfg,
        'dia_limite': dia_limite,
    }


def nombre_archivo(casa, anio, mes):
    from app.utils import MESES_LARGO
    base = ''.join(ch if ch.isalnum() or ch in ' -_' else ' ' for ch in casa.nombre_formateado())
    return ' '.join(f"Comprobante {base} {MESES_LARGO[mes - 1]} {anio}".split()) + '.pdf'


def pdf(casa, anio, mes):
    import base64
    import os
    from flask import current_app, render_template
    from weasyprint import HTML
    with open(os.path.join(current_app.static_folder, 'DRPiscinas2.png'), 'rb') as f:
        logo = 'data:image/png;base64,' + base64.b64encode(f.read()).decode()
    html = render_template('comprobantes/comprobante.html', c=datos(casa, anio, mes), sin_barra=True, logo_src=logo)
    return HTML(string=html).write_pdf()

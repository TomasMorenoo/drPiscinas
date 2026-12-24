from flask import Blueprint, render_template, request, redirect, url_for, flash, jsonify
from app.utils import nombre_mes, MESES_LARGO, registrar_auditoria
from flask_login import login_required, current_user
from app.decorators import admin_required
from app import db
from app.models import Casa, Country, Barrio
from app.models.abono_historico import AbonoHistorico
from app.models.cierre_mes import CierreMes
from app.models.visit import Visit
from app.models.visit_product import VisitProduct
from datetime import datetime, timedelta, timezone
import re
import urllib.parse
from sqlalchemy.orm import joinedload, selectinload
from sqlalchemy import func, extract, and_, or_
import calendar
import uuid

dashboard_bp = Blueprint("dashboard", __name__, url_prefix="/dashboard")

from app.utils import natural_sort_key
from app.services import facturacion as fact

# ==========================================
# UTILIDADES Y FORMATOS
# ==========================================

def format_money(value):
    return f"{value:,.0f}".replace(",", ".")

def limpiar_telefono(tel):
    if not tel: return ""
    num = re.sub(r'\D', '', tel)
    if len(num) == 10: num = "549" + num
    return num

def generar_wa_chat_url(casa):
    num = limpiar_telefono(casa.telefono)
    if not num:
        return None
    return f"whatsapp://send?phone={num}"

def obtener_marca_tiempo(mes_contexto=None, anio_contexto=None):
    """Siempre devuelve la fecha/hora real actual en zona horaria Argentina (UTC-3)."""
    tz_ar = timezone(timedelta(hours=-3))
    ahora_ar = datetime.now(tz_ar)
    # Devolvemos sin tzinfo para compatibilidad con el resto del ORM (naive datetime)
    return ahora_ar.replace(tzinfo=None)

# ==========================================
# LOGICA DE MENSAJES (WHATSAPP)
# ==========================================

def get_ar_time():
    tz_ar = timezone(timedelta(hours=-3))
    return datetime.now(tz_ar)

def obtener_saludo_tiempo(nombre):
    ahora = get_ar_time()
    saludo = "Buenos Días" if ahora.hour < 12 else "Buenas Tardes"
    return f"{saludo}, {nombre}"

def get_nombre_limpio(casa):
    nombre = casa.nombre_formateado()
    return re.sub(r'(?i)\s+S/N$', '', nombre).strip()

def _calcular_extras_diferidos(casa, mes, anio, prop_cfg=None):
    """(monto, detalle) de productos de un alta día 15+ que se cobran en este mes."""
    d = fact.desglose(casa, mes, anio, cfg=prop_cfg)
    return d['productos_ant'], d['detalle_productos_ant']

_BD_EMPTY = {
    'abono': 0.0,
    'proporcional': 0.0, 'extras_prop': 0.0, 'detalle_extras_prop': [],
    'proporcional_ant': 0.0, 'extras_prop_ant': 0.0, 'detalle_extras_prop_ant': [],
    'extras': 0.0, 'detalle_extras': [],
    'servicios': 0.0, 'detalle_servicios': [],
    'recargo': 0.0,
    'pausa_parcial': None,
}

def _bd_totals(bd):
    """Retorna (abono_total, extras_total) sumando los 3 componentes de cada."""
    return (
        bd['abono'] + bd['proporcional'] + bd['proporcional_ant'],
        bd['extras'] + bd['extras_prop'] + bd['extras_prop_ant'] + bd['servicios'],
    )

def _bd_label(bd):
    if bd.get('pausa_parcial') and bd['abono'] > 0:
        return 'Mantenimiento proporcional del mes'
    if bd['proporcional'] > 0 and bd['abono'] == 0:
        return 'Prop.'
    if bd['proporcional_ant'] > 0 and bd['abono'] > 0:
        return 'Abono+Prop.'
    return 'Abono'

def _wa_breakdown(casa, mes, anio, hist, pausado=False, prop_cfg=None):
    """Montos para el mensaje WA individual.
    proporcional/extras_prop = mes de alta actual (día 1-14)
    proporcional_ant/extras_prop_ant = proporcional diferido del mes anterior (día 15+)
    """
    from app.services.mora import recargo_vigente
    if pausado:
        return {**_BD_EMPTY, 'recargo': recargo_vigente(hist)}
    d = fact.desglose(casa, mes, anio, hist=hist, cfg=prop_cfg)
    if d['es_mes_alta']:
        if d['alta_diferida']:
            return {**_BD_EMPTY, 'recargo': d['recargo']}
        return {**_BD_EMPTY, 'recargo': d['recargo'], 'proporcional': d['proporcional'],
                'extras_prop': round(d['productos'] - d['servicios'], 2), 'detalle_extras_prop': d['detalle_productos'],
                'servicios': d['servicios'], 'detalle_servicios': d['detalle_servicios']}
    return {**_BD_EMPTY,
            'recargo': d['recargo'],
            'pausa_parcial': d['pausa_parcial'],
            'abono': d['abono'],
            'extras': round(d['productos'] - d['servicios'], 2), 'detalle_extras': d['detalle_productos'],
            'proporcional_ant': d['proporcional_ant'],
            'extras_prop_ant': round(d['productos_ant'] - d['servicios_ant'], 2), 'detalle_extras_prop_ant': d['detalle_productos_ant'],
            'servicios': round(d['servicios'] + d['servicios_ant'], 2),
            'detalle_servicios': d['detalle_servicios'] + d['detalle_servicios_ant']}

def obtener_detalle_productos(casa, mes, anio):
    return fact.productos_mes(casa, mes, anio, False)[1]

def generar_wa_individual(casa, mes, anio, abono_mes, extras, saldo_anterior_visual, pagos_en_este_dashboard,
                          pt=None, proporcional=0.0, extras_proporcional=0.0, detalle_proporcional=None,
                          proporcional_anterior=0.0, extras_proporcional_anterior=0.0, detalle_proporcional_anterior=None,
                          servicios=None, recargo=0.0, recargo_pct=None, pausa_parcial=None):
    from app.models.plantilla_mensaje import PlantillaMensaje, renderizar_template
    if pt is None:
        pt = PlantillaMensaje.get_activa()

    nombre_wa = casa.nombre_cliente if casa.nombre_cliente else get_nombre_limpio(casa)
    saludo = obtener_saludo_tiempo(nombre_wa)
    saldo_favor = abs(saldo_anterior_visual) if saldo_anterior_visual < -0.01 else 0.0
    saldo_deuda = saldo_anterior_visual if saldo_anterior_visual > 0.01 else 0.0
    servicios = servicios or []
    total_servicios = round(sum(m for _, m in servicios), 2)
    total_final = (abono_mes + extras + proporcional + extras_proporcional
                   + proporcional_anterior + extras_proporcional_anterior + total_servicios + recargo
                   + saldo_anterior_visual - pagos_en_este_dashboard)

    if total_final <= 0.01:
        resumen_total = "*-- CUENTA AL DÍA --*"
    else:
        resumen_total = f"*-- TOTAL A PAGAR: ${format_money(total_final)} --*"

    prods = obtener_detalle_productos(casa, mes, anio) if extras > 0 else []
    detalle_productos = '\n'.join(f'- {p}' for p in prods)
    det_prop = detalle_proporcional or []
    det_prop_ant = detalle_proporcional_anterior or []
    template = pt.get_template_individual()
    mantenimiento_display = abono_mes
    extras_display = extras
    if '{proporcional}' not in template:
        mantenimiento_display += proporcional
    if '{extras_proporcional}' not in template:
        extras_display += extras_proporcional
    if '{detalle_proporcional}' not in template:
        prods = prods + det_prop
        detalle_productos = '\n'.join(f'- {p}' for p in prods)
    if '{servicios}' not in template:
        lineas = template.split('\n')
        idx = next((i for i, l in enumerate(lineas) if '{saldo_anterior}' in l), None)
        if idx is not None:
            lineas.insert(idx, '{servicios}' + ('\r' if lineas[idx].endswith('\r') else ''))
            template = '\n'.join(lineas)
        else:
            extras_display += total_servicios
            prods = prods + [f'{n} ${format_money(m)}' for n, m in servicios]
            detalle_productos = '\n'.join(f'- {p}' for p in prods)
    if pausa_parcial and abono_mes > 0:
        lineas = template.split('\n')
        idx = next((i for i, l in enumerate(lineas) if '{mantenimiento}' in l), None)
        if idx is not None:
            lineas[idx] = 'Mantenimiento proporcional del mes: *${mantenimiento}*' + ('\r' if lineas[idx].endswith('\r') else '')
            template = '\n'.join(lineas)
    texto_servicios = 'Extras:\n' + '\n'.join(f'{n}: *${format_money(m)}*' for n, m in servicios)

    variables = {
        'saludo':                           (saludo,                                        None),
        'resumen_total':                    (resumen_total,                                 None),
        'mantenimiento':                    (format_money(mantenimiento_display),           mantenimiento_display),
        'extras':                           (format_money(extras_display),                  extras_display),
        'detalle_productos':                (detalle_productos,                             len(prods)),
        'proporcional':                     (format_money(proporcional),                    proporcional),
        'extras_proporcional':              (format_money(extras_proporcional),             extras_proporcional),
        'detalle_proporcional':             ('\n'.join(f'- {p}' for p in det_prop),         len(det_prop)),
        'proporcional_anterior':            (format_money(proporcional_anterior),           proporcional_anterior),
        'extras_proporcional_anterior':     (format_money(extras_proporcional_anterior),    extras_proporcional_anterior),
        'detalle_proporcional_anterior':    ('\n'.join(f'- {p}' for p in det_prop_ant),     len(det_prop_ant)),
        'servicios':                        (texto_servicios,                               len(servicios)),
        'saldo_anterior':                   (format_money(saldo_deuda),                     saldo_deuda),
        'saldo_favor':                      (format_money(saldo_favor),                     saldo_favor),
        'pagado':                           (format_money(pagos_en_este_dashboard),         pagos_en_este_dashboard),
        'mes':                              (MESES_LARGO[mes - 1],                          None),
        'anio':                             (str(anio),                                     None),
    }
    variables.update(_vars_recargo(total_final, recargo, recargo_pct))
    return renderizar_template(template, variables)

def _pct_txt(pct):
    return ('%g' % float(pct)).replace('.', ',')

def _vars_recargo(total_final, recargo=0.0, recargo_pct=None):
    """Variables de mora. Si el recargo ya se aplicó, no se muestra el 'total con recargo'."""
    from app.services import mora
    cfg = mora.config()
    pct = cfg['pct'] if cfg['activa'] else 0.0
    dia = cfg['dia']
    deuda = total_final if total_final > 0.01 else 0.0
    con_recargo = deuda if (pct > 0 and recargo <= 0.01) else 0.0
    return {
        'si_debe':           ('',                                     deuda),
        'recargo_pct':       (_pct_txt(recargo_pct if recargo > 0.01 and recargo_pct else pct), pct or recargo),
        'recargo_dia':       (str(dia),                               pct),
        'dia_limite':        (str(max(dia - 1, 1)),                   pct),
        'total_con_recargo': (format_money(deuda * (1 + pct / 100)), con_recargo),
        'recargo':           (format_money(recargo),                  recargo),
    }

def generar_wa_grupo(grupo_nombre, casas_data, mes, anio, total_grupo_mes, total_grupo_saldo_ant_visual, total_pagos_dashboard, saldo_a_favor=0.0, pt=None):
    from app.models.plantilla_mensaje import PlantillaMensaje, renderizar_template
    if pt is None:
        pt = PlantillaMensaje.get_activa()

    saludo = obtener_saludo_tiempo(grupo_nombre)
    total_final = total_grupo_mes + total_grupo_saldo_ant_visual - total_pagos_dashboard - saldo_a_favor

    casas_visibles = [c for c in casas_data if not (c.get('pausado', False) and (c['abono'] + c['extras']) == 0)]
    cant = len(casas_visibles)

    if total_final <= 0.01:
        resumen_total = "*-- CUENTAS AL DÍA --*"
    else:
        resumen_total = f"*-- TOTAL A PAGAR: ${format_money(total_final)} --*"

    lista_lines = []
    for c in casas_visibles:
        casa_obj = c['casa']
        nombre_casa = get_nombre_limpio(casa_obj)
        abono = c['abono']
        extras = c['extras']
        saldo_ant = c.get('saldo_anterior', 0.0)
        label = c.get('label_abono', 'Abono').replace('Abono', 'Mantenimiento')
        servs = c.get('servicios') or []
        total_serv = round(sum(m for _, m in servs), 2)
        prod = round(extras - total_serv, 2)
        rec = c.get('recargo', 0.0)
        total_c = abono + extras + rec
        linea = f"• {nombre_casa}: {label} ${format_money(abono)} + Prod. ${format_money(prod)}"
        if total_serv > 0:
            linea += f" + Extras ${format_money(total_serv)}"
        if rec > 0.01:
            linea += f" + Recargo ${format_money(rec)}"
        linea += f" = *${format_money(total_c)}*"
        if saldo_ant < -0.1:
            linea += f" _(saldo a favor: ${format_money(abs(saldo_ant))})_"
        if prod > 0:
            prods = obtener_detalle_productos(casa_obj, mes, anio)
            if prods:
                linea += "\n  _(" + ", ".join(prods) + ")_"
        if servs:
            linea += "\n  _(Extras: " + ", ".join(f"{n} ${format_money(m)}" for n, m in servs) + ")_"
        lista_lines.append(linea)

    variables = {
        'saludo':          (saludo,                                str(cant)),
        'cant':            (str(cant),                             None),
        'mes':             (MESES_LARGO[mes - 1],                  None),
        'anio':            (str(anio),                             None),
        'resumen_total':   (resumen_total,                         None),
        'lista_casas':     ('\n'.join(lista_lines),                None),
        'saldo_anterior':  (format_money(total_grupo_saldo_ant_visual), total_grupo_saldo_ant_visual),
        'pagado':          (format_money(total_pagos_dashboard),   total_pagos_dashboard),
        'saldo_favor':     (format_money(saldo_a_favor),           saldo_a_favor),
    }
    recargo_total = round(sum(c.get('recargo', 0.0) for c in casas_visibles), 2)
    variables.update(_vars_recargo(total_final, recargo_total, casas_visibles and next((c.get('recargo_pct') for c in casas_visibles if c.get('recargo_pct')), None)))
    return renderizar_template(pt.get_template_grupo(), variables)

# ==========================================
# LOGICA DE PAGOS Y CASCADA
# ==========================================

def _perdonar_si(decision, casa, mes, anio):
    """Si al cobrar eligieron 'pagó 100%', perdona los recargos pendientes de la casa."""
    if decision != 'perdonar':
        return []
    from app.services import mora
    return mora.perdonar(casa, mes, anio, current_user.username)

def _vincular_perdon(hs, txn):
    if hs and txn:
        from app.services import mora
        mora.vincular_txn(hs, txn)

def revertir_transaccion(h, txn_id):
    if getattr(h, 'recargo_txn', None) and h.recargo_txn == txn_id:
        h.recargo_perdonado = False
        h.recargo_txn = None
    if getattr(h, 'detalle_pagos', None) and txn_id in h.detalle_pagos:
        pagos = h.detalle_pagos.split('|')
        nuevos_pagos = []
        monto_a_restar = 0.0
        ultimo_txn = None
        
        for p in pagos:
            if ':' in p:
                t_id, amt = p.split(':')
                if t_id == txn_id:
                    monto_a_restar += float(amt)
                else:
                    nuevos_pagos.append(p)
                    ultimo_txn = t_id
        
        h.monto_pagado = max(0.0, float(h.monto_pagado or 0) - monto_a_restar)
        h.detalle_pagos = "|".join(nuevos_pagos) if nuevos_pagos else None
        h.transaccion_id = ultimo_txn
        
        datos = h.casa.obtener_gastos_mensuales(h.mes, h.anio)
        total_mes = float(datos['total'])
        
        if h.monto_pagado < (total_mes - 0.01):
            h.pagado = False
            
        if h.monto_pagado <= 0.01:
            h.monto_pagado = 0.0
            h.fecha_pago = None
            h.cobrado_por = None
            h.mensaje_enviado = False
            h.doble_instancia_enviada = False
    else:
        h.pagado = False
        h.mensaje_enviado = False
        h.doble_instancia_enviada = False
        h.monto_pagado = 0.0
        h.cobrado_por = None
        h.fecha_pago = None
        h.transaccion_id = None
        if hasattr(h, 'detalle_pagos'):
            h.detalle_pagos = None

def aplicar_pago_en_cascada(casa, monto_ingresado, username, mes_contexto, anio_contexto):
    from app.models.abono_historico import AbonoHistorico
    marca_tiempo = obtener_marca_tiempo(mes_contexto, anio_contexto)
    aplicaciones = {}  # (mes, anio) -> monto aplicado

    txn_id = f"TXN-{uuid.uuid4().hex[:8].upper()}"
    historiales = AbonoHistorico.query.filter_by(casa_id=casa.id).order_by(AbonoHistorico.anio.asc(), AbonoHistorico.mes.asc()).all()
    historiales = [h for h in historiales if (h.anio, h.mes) <= (anio_contexto, mes_contexto)]
    plata = float(monto_ingresado)

    # Calcular el mes/anio mínimo a considerar según fecha_creacion de la casa
    _fa = None
    if casa.fecha_creacion:
        from datetime import datetime as _dt
        _fa_raw = casa.fecha_creacion
        _fa = _fa_raw.date() if isinstance(_fa_raw, _dt) else _fa_raw

    saldo_arrastrado = 0.0  # negativo = crédito a favor, positivo = deuda acumulada

    for h in historiales:
        # Saltar meses anteriores a la fecha de alta del cliente
        if _fa and (h.anio, h.mes) < (_fa.year, _fa.month):
            continue

        datos = casa.obtener_gastos_mensuales(h.mes, h.anio, hist=h)
        total_mes = float(datos['total'])
        pagado_hist = float(h.monto_pagado or 0)

        if h.pagado:
            # Acumular crédito/deuda de meses ya cerrados
            saldo_arrastrado += total_mes - pagado_hist
            continue

        if plata <= 0.01 and saldo_arrastrado >= -0.01:
            break

        # Deuda real considerando crédito acumulado de meses anteriores
        deuda_efectiva = total_mes + saldo_arrastrado - pagado_hist
        saldo_arrastrado = 0.0

        if deuda_efectiva <= 0.01:
            # El crédito acumulado cubre este mes completo
            h.pagado = True
            h.mensaje_enviado = True
            h.cobrado_por = username
            h.fecha_pago = marca_tiempo
            h.transaccion_id = txn_id
            actual = getattr(h, 'detalle_pagos', None)
            if not actual:
                h.detalle_pagos = f"{txn_id}:0.0"
            elif txn_id not in actual:
                h.detalle_pagos = f"{actual}|{txn_id}:0.0"
            saldo_arrastrado = deuda_efectiva  # crédito restante (negativo) para el próximo mes
            continue

        # deuda_efectiva > 0.01 — aplicar cash
        if plata <= 0.01:
            break

        monto_aplicado = 0.0
        if plata >= deuda_efectiva - 0.01:
            monto_aplicado = deuda_efectiva
            h.monto_pagado = pagado_hist + monto_aplicado
            plata -= monto_aplicado
            h.pagado = True
            h.mensaje_enviado = True
        else:
            monto_aplicado = plata
            h.monto_pagado = pagado_hist + monto_aplicado
            plata = 0

        h.cobrado_por = username
        h.fecha_pago = marca_tiempo
        h.transaccion_id = txn_id

        detalle_str = f"{txn_id}:{monto_aplicado}"
        actual = getattr(h, 'detalle_pagos', None)
        h.detalle_pagos = f"{actual}|{detalle_str}" if actual else detalle_str
        aplicaciones[(h.mes, h.anio)] = aplicaciones.get((h.mes, h.anio), 0) + monto_aplicado

    if plata > 0.01 and historiales:
        ultimo = historiales[-1]
        datos_ultimo = casa.obtener_gastos_mensuales(ultimo.mes, ultimo.anio)
        deficit = float(datos_ultimo['total']) - float(ultimo.monto_pagado or 0)
        if deficit > 0.01:
            a_aplicar = min(plata, deficit)
            ultimo.monto_pagado = float(ultimo.monto_pagado or 0) + a_aplicar
            plata -= a_aplicar
            ultimo.pagado = True
            ultimo.mensaje_enviado = True
            ultimo.cobrado_por = username
            ultimo.fecha_pago = marca_tiempo
            ultimo.transaccion_id = txn_id
            detalle_str = f"{txn_id}:{a_aplicar}"
            actual = getattr(ultimo, 'detalle_pagos', None)
            ultimo.detalle_pagos = f"{actual}|{detalle_str}" if actual else detalle_str
            aplicaciones[(ultimo.mes, ultimo.anio)] = aplicaciones.get((ultimo.mes, ultimo.anio), 0) + a_aplicar
    hist_actual = next((h for h in historiales if h.mes == mes_contexto and h.anio == anio_contexto), None)
    if hist_actual:
        hist_actual.transaccion_id = txn_id
        actual = getattr(hist_actual, 'detalle_pagos', None) or ''
        if plata > 0.01:
            hist_actual.monto_pagado = float(hist_actual.monto_pagado or 0) + plata
            if txn_id not in actual:
                entry = f"{txn_id}:{plata}"
                hist_actual.detalle_pagos = f"{actual}|{entry}" if actual else entry
            else:
                entries = actual.split('|')
                for i, e in enumerate(entries):
                    if e.startswith(txn_id + ':'):
                        entries[i] = f"{txn_id}:{float(e.split(':')[1]) + plata}"
                        break
                hist_actual.detalle_pagos = '|'.join(entries)
            aplicaciones[(mes_contexto, anio_contexto)] = aplicaciones.get((mes_contexto, anio_contexto), 0) + plata
        else:
            if not actual:
                hist_actual.detalle_pagos = f"{txn_id}:0.0"
            elif txn_id not in actual:
                hist_actual.detalle_pagos = f"{actual}|{txn_id}:0.0"

    return aplicaciones

def _casa_pausada_en_mes(casa, mes, anio, extras=0.0):
    return fact.pausado_en_mes(casa, mes, anio)

def _saldo_grupo_para_mes(grupo, mes, anio):
    """Retorna el saldo_a_favor del grupo solo si aplica al mes consultado (mes posterior al de origen)."""
    saldo = float(grupo.saldo_a_favor or 0)
    if saldo <= 0.01:
        return 0.0
    sm, sy = grupo.saldo_desde_mes, grupo.saldo_desde_anio
    if sm and sy and (anio, mes) > (sy, sm):
        return saldo
    return 0.0

# ==========================================
# OPTIMIZACIÓN: SALDO ANTERIOR EN BATCH
# ==========================================

def calcular_saldos_anteriores_batch(mes, anio, casas=None):
    """Saldo anterior de todas las casas (deuda + / crédito -)."""
    if casas is None:
        casas = Casa.query.options(
            selectinload(Casa.historial_abonos),
            selectinload(Casa.historial_pausas),
            selectinload(Casa.visitas).selectinload(Visit.productos).joinedload(VisitProduct.product),
            selectinload(Casa.visitas).joinedload(Visit.promo),
        selectinload(Casa.visitas).selectinload(Visit.servicios)
        ).all()
    cfg = fact.cfg_proporcional()
    return {c.id: fact.saldo_anterior(c, mes, anio, cfg) for c in casas}

# ==========================================
# RUTAS DEL DASHBOARD
# ==========================================

@dashboard_bp.route("/")
@login_required
@admin_required
def index():
    from app.services import tareas
    tareas.correr_pendientes()
    _now = datetime.now()
    mes_actual = _now.month
    anio_actual = _now.year
    _default_mes  = 12 if mes_actual == 1 else mes_actual - 1
    _default_anio = anio_actual - 1 if mes_actual == 1 else anio_actual

    try:
        mes = int(request.args.get("mes", _default_mes))
        anio = int(request.args.get("anio", _default_anio))
    except ValueError:
        mes = _default_mes
        anio = _default_anio

    ver_inactivas = request.args.get("ver_inactivas", "0") == "1"

    registro_congelado = CierreMes.query.filter_by(mes=mes, anio=anio).first()
    mes_congelado = True if registro_congelado else False

    query_casas = Casa.query.options(
        joinedload(Casa.country),
        joinedload(Casa.barrio),
        joinedload(Casa.grupo),
        selectinload(Casa.historial_pausas),
        selectinload(Casa.historial_abonos),
        selectinload(Casa.visitas).selectinload(Visit.productos).joinedload(VisitProduct.product),
        selectinload(Casa.visitas).joinedload(Visit.promo),
        selectinload(Casa.visitas).selectinload(Visit.servicios)
    )

    casas_raw = query_casas.all()
    historial_dict = {h.casa_id: h for h in AbonoHistorico.query.filter_by(mes=mes, anio=anio).all()}
    saldos_batch = calcular_saldos_anteriores_batch(mes, anio, casas_raw)

    # Detecta pagos en cascada: txn_id del mes actual que también aparece en un mes POSTERIOR
    _cascade_txns = set()
    _txn_ids = {h.transaccion_id for h in historial_dict.values() if h and h.transaccion_id}
    if _txn_ids:
        _cascade_rows = AbonoHistorico.query.filter(
            AbonoHistorico.transaccion_id.in_(_txn_ids),
            or_(AbonoHistorico.anio > anio, and_(AbonoHistorico.anio == anio, AbonoHistorico.mes > mes))
        ).with_entities(AbonoHistorico.casa_id, AbonoHistorico.transaccion_id).all()
        _cascade_txns = {(r.casa_id, r.transaccion_id) for r in _cascade_rows}

    from app.models.configuracion import Configuracion
    _prop_cfg = Configuracion.get('proporcional_desde')

    from app.services import mora as mora_svc
    casas = []
    _cache_datos = {}
    for c in casas_raw:
        if c.fecha_creacion:
            if c.fecha_creacion.year > anio or (c.fecha_creacion.year == anio and c.fecha_creacion.month > mes):
                continue
        if not c.activo and not ver_inactivas:
            continue
        _cache_datos[c.id] = {
            "desglose": fact.desglose(c, mes, anio, hist=historial_dict.get(c.id), cfg=_prop_cfg),
            "saldo_anterior": saldos_batch.get(c.id, 0.0),
        }
        casas.append(c)

    casas.sort(key=natural_sort_key)

    reporte_sueltas = []
    reporte_grupos = {} 
    total_clientes = 0
    total_abono = 0.0
    total_extras = 0.0
    total_recaudado = 0.0 
    total_recargo = 0.0
    total_deuda_anterior = 0.0 
    hubo_cambios = False

    for casa in casas:
        _cd = _cache_datos[casa.id]
        _d = _cd["desglose"]
        saldo_anterior_real = _cd["saldo_anterior"]
        historial = historial_dict.get(casa.id)

        pausado_mes = _d['pausado']
        extras = _d['productos']
        abono_mes = _d['proporcional'] if (_d['es_mes_alta'] and not pausado_mes) else _d['abono']
        _prop_preview = _d['proporcional_ant']
        extras_diferidos, detalle_extras_diferidos = _d['productos_ant'], _d['detalle_productos_ant']

        recargo_mes = _d['recargo']
        total_mes = abono_mes + extras + extras_diferidos + recargo_mes
        recargo_pend = mora_svc.total_pendiente(casa, mes, anio)

        # --- LÓGICA VISUAL DE FOTO DEL MES ---
        saldo_anterior_visual = saldo_anterior_real
        monto_pagado_mes_actual = float(getattr(historial, 'monto_pagado', 0) or 0)

        fp = getattr(historial, 'fecha_pago', None) if historial else None
        if monto_pagado_mes_actual > 0.01 and fp and (fp.year, fp.month) < (anio, mes):
            saldo_anterior_visual = saldo_anterior_real - monto_pagado_mes_actual
            pagos_en_este_dashboard = 0.0
        else:
            pagos_en_este_dashboard = monto_pagado_mes_actual

        saldo_restante = (total_mes + saldo_anterior_visual + _prop_preview) - pagos_en_este_dashboard
        
        esta_pagado = getattr(historial, 'pagado', False) if historial else False
        mensaje_enviado = getattr(historial, 'mensaje_enviado', False) if historial else False
        doble_instancia_enviada = getattr(historial, 'doble_instancia_enviada', False) if historial else False

        if saldo_anterior_visual > 0:
            total_deuda_anterior += saldo_anterior_visual

        if mes_congelado and historial and not casa.grupo_id:
            if saldo_restante <= 0.01 and not historial.pagado:
                esta_pagado = True
                mensaje_enviado = True
                historial.pagado = True
                historial.mensaje_enviado = True
                historial.cobrado_por = "SISTEMA (Auto $0)"
                historial.fecha_pago = obtener_marca_tiempo(mes, anio)
                txn_id = f"TXN-{uuid.uuid4().hex[:8].upper()}"
                historial.transaccion_id = txn_id
                historial.detalle_pagos = f"{txn_id}:{abono_mes + extras}"
                hubo_cambios = True

        # Estado para filtros: pagado > notificado > saldar > pendiente
        # "saldar" = solo quienes hicieron un pago parcial
        _pago_parcial_flag = pagos_en_este_dashboard > 0 and not esta_pagado
        if esta_pagado:
            estado_item = "pagado"
        elif mensaje_enviado:
            estado_item = "notificado"
        elif _pago_parcial_flag:
            estado_item = "saldar"
        else:
            estado_item = "pendiente"

        es_prop_diferido_disp = _d['alta_diferida']
        prop_pendiente_val = fact.proporcional_diferido(casa, _d['fecha_alta']) if es_prop_diferido_disp else 0.0

        _txn = historial.transaccion_id if historial else None
        item_casa = {
            "id_historial": historial.id if historial else None,
            "historial_obj": historial,
            "casa": casa,
            "abono": abono_mes,
            "proporcional_preview": _prop_preview,
            "pausa_parcial": _d['pausa_parcial'] if abono_mes > 0 else None,
            "extras": extras,
            "detalle_productos": _d['detalle_productos'] if extras > 0 else [],
            "extras_diferidos": extras_diferidos,
            "detalle_extras_diferidos": detalle_extras_diferidos,
            "extras_info": {
                "productos": round(extras - _d['servicios'], 2), "det": _d['detalle_productos'],
                "prod_ant": round(extras_diferidos - _d['servicios_ant'], 2), "det_ant": detalle_extras_diferidos,
                "servicios": [[n, m] for n, m in _d['detalle_servicios'] + _d['detalle_servicios_ant']],
            },
            "total_mes": total_mes,
            "saldo_anterior": saldo_anterior_visual,
            "saldo_restante": saldo_restante,
            "monto_pagado": pagos_en_este_dashboard,
            "pagado": esta_pagado,
            "mensaje_enviado": mensaje_enviado,
            "doble_instancia_enviada": doble_instancia_enviada,
            "pagos_en_este_dashboard": pagos_en_este_dashboard,
            "estado": estado_item,
            "tiene_telefono": bool(casa.telefono),
            "pausado": pausado_mes,
            "pagado_atrasado": bool(_txn and (casa.id, _txn) in _cascade_txns),
            "prop_pendiente": prop_pendiente_val,
            "es_proporcional_diferido": es_prop_diferido_disp,
            "extras_alta": fact.productos_mes(casa, mes, anio, historial is not None)[0] if es_prop_diferido_disp else 0.0,
            "recargo": recargo_mes,
            "recargo_pct": float(historial.recargo_pct) if recargo_mes > 0 and historial.recargo_pct else None,
            "recargo_pend": recargo_pend,
        }

        _skip_pausada = pausado_mes and total_mes <= 0.01 and saldo_anterior_visual <= 0.01

        if casa.grupo_id:
            if casa.grupo_id not in reporte_grupos:
                reporte_grupos[casa.grupo_id] = {
                    "grupo_id": casa.grupo_id,
                    "nombre": casa.grupo.nombre,
                    "nombre_display": casa.grupo.nombre_display,
                    "casas": [],
                    "total_mes": 0.0, "saldo_anterior": 0.0, "saldo_restante": 0.0,
                    "monto_pagado": 0.0, "telefono": casa.telefono,
                    "saldo_a_favor": _saldo_grupo_para_mes(casa.grupo, mes, anio),
                    "ultimo_saldo_aplicado": float(casa.grupo.ultimo_saldo_aplicado or 0),
                    "recargo": 0.0, "recargo_pend": 0.0, "recargo_pct": None,
                }
            if not _skip_pausada:
                g = reporte_grupos[casa.grupo_id]
                g["casas"].append(item_casa)
                g["total_mes"] += total_mes + _prop_preview
                g["saldo_anterior"] += saldo_anterior_visual
                g["saldo_restante"] += saldo_restante
                g["monto_pagado"] += pagos_en_este_dashboard
                g["recargo"] += recargo_mes
                g["recargo_pend"] += recargo_pend
                g["recargo_pct"] = g["recargo_pct"] or item_casa["recargo_pct"]
        else:
            if not _skip_pausada:
                reporte_sueltas.append(item_casa)

        if not _skip_pausada:
            total_clientes += 1
            total_abono += abono_mes
            total_extras += extras + extras_diferidos
            total_recargo += recargo_mes
            total_recaudado += pagos_en_este_dashboard

    total_general = total_abono + total_extras + total_recargo + total_deuda_anterior

    for g_id, g in reporte_grupos.items():
        if mes_congelado and g["saldo_restante"] <= 0.01:
            g["pagado"] = True
            g["mensaje_enviado"] = True
            g["doble_instancia_enviada"] = False
            for c in g["casas"]:
                c["pagado"] = True; c["mensaje_enviado"] = True
                hist_obj = c["historial_obj"]
                if hist_obj and not hist_obj.pagado:
                    hist_obj.pagado = True
                    hist_obj.mensaje_enviado = True
                    txn_id = f"TXN-{uuid.uuid4().hex[:8].upper()}"
                    hist_obj.transaccion_id = txn_id
                    total_c = float(hist_obj.monto) + c["extras"]
                    hist_obj.detalle_pagos = f"{txn_id}:{total_c}"
                    hubo_cambios = True
        else:
            g["pagado"] = all(c["pagado"] for c in g["casas"])
            g["mensaje_enviado"] = all(c["mensaje_enviado"] for c in g["casas"])
            g["doble_instancia_enviada"] = all(c.get("doble_instancia_enviada", False) for c in g["casas"])

        # Estado del grupo para filtros
        if g["pagado"]:
            g["estado"] = "pagado"
        elif g.get("mensaje_enviado"):
            g["estado"] = "notificado"
        elif any(c.get("estado") == "saldar" for c in g["casas"]):
            g["estado"] = "saldar"
        else:
            g["estado"] = "pendiente"

        pass  # url_wa generada on-demand via /api/wa-url-grupo/<grupo_id>

    if hubo_cambios:
        db.session.commit()

    # KPI Falta Saldar
    kpi_saldar_count = sum(1 for it in reporte_sueltas if it.get("estado") == "saldar")
    kpi_saldar_monto = sum(it.get("saldo_restante", 0) for it in reporte_sueltas if it.get("estado") == "saldar")
    for g in reporte_grupos.values():
        if g.get("estado") == "saldar":
            kpi_saldar_count += 1
            kpi_saldar_monto += g.get("saldo_restante", 0)

    return render_template(
        "dashboard/index.html",
        reporte_sueltas=reporte_sueltas,
        reporte_grupos=list(reporte_grupos.values()),
        mes=mes, anio=anio, mes_congelado=mes_congelado,
        mes_actual=mes_actual, anio_actual=anio_actual,
        kpi_clientes=total_clientes, kpi_abono=total_abono, kpi_extras=total_extras,
        kpi_deuda=total_deuda_anterior, kpi_recaudado=total_recaudado,
        kpi_pendiente=total_general - total_recaudado, kpi_total=total_general,
        kpi_saldar_count=kpi_saldar_count, kpi_saldar_monto=kpi_saldar_monto,
        ver_inactivas=ver_inactivas
    )

@dashboard_bp.route("/marcar-mensaje/<int:id>", methods=["POST"])
@login_required
@admin_required
def marcar_mensaje(id):
    registro = AbonoHistorico.query.get_or_404(id)
    registro.mensaje_enviado = True
    db.session.commit()
    return jsonify({"success": True})


@dashboard_bp.route("/marcar-doble-instancia/<int:id>", methods=["POST"])
@login_required
@admin_required
def marcar_doble_instancia(id):
    registro = AbonoHistorico.query.get_or_404(id)
    registro.doble_instancia_enviada = True
    db.session.commit()
    return jsonify({"success": True})


@dashboard_bp.route("/marcar-doble-instancia-grupo/<int:grupo_id>", methods=["POST"])
@login_required
@admin_required
def marcar_doble_instancia_grupo(grupo_id):
    data = request.get_json(silent=True) or {}
    mes = data.get("mes")
    anio = data.get("anio")
    historiales = AbonoHistorico.query.filter(
        AbonoHistorico.casa_id.in_(
            db.session.query(Casa.id).filter_by(grupo_id=grupo_id)
        ),
        AbonoHistorico.mes == mes,
        AbonoHistorico.anio == anio
    ).all()
    for h in historiales:
        h.doble_instancia_enviada = True
    db.session.commit()
    return jsonify({"success": True})


@dashboard_bp.route("/api/wa-url-recordatorio-grupo/<int:grupo_id>")
@login_required
@admin_required
def api_wa_url_recordatorio_grupo(grupo_id):
    mes = request.args.get("mes", type=int)
    anio = request.args.get("anio", type=int)
    if not mes or not anio:
        return jsonify({"url": None})
    from app.models.grupo import GrupoCliente
    grupo = GrupoCliente.query.get_or_404(grupo_id)
    casas_grupo = Casa.query.filter_by(grupo_id=grupo_id, activo=True).options(
        selectinload(Casa.historial_abonos),
        selectinload(Casa.historial_pausas),
        selectinload(Casa.visitas).selectinload(Visit.productos).joinedload(VisitProduct.product),
        selectinload(Casa.visitas).joinedload(Visit.promo),
        selectinload(Casa.visitas).selectinload(Visit.servicios)
    ).all()
    telefono_repr = next((c.telefono for c in casas_grupo if c.telefono), None)
    if not telefono_repr:
        return jsonify({"url": None})
    hist_dict = {h.casa_id: h for h in AbonoHistorico.query.filter(
        AbonoHistorico.casa_id.in_([c.id for c in casas_grupo]),
        AbonoHistorico.mes == mes, AbonoHistorico.anio == anio
    ).all()}
    from app.services.mora import recargo_vigente
    total_deuda = 0.0
    recargo_total = 0.0
    recargo_pct = None
    for c in casas_grupo:
        h = hist_dict.get(c.id)
        datos = c.obtener_gastos_mensuales(mes, anio, hist=h)
        extras = float(datos.get("extras", 0))
        pausado = _casa_pausada_en_mes(c, mes, anio, extras)
        abono = 0.0 if pausado else (float(h.monto) if h and float(h.monto) > 0 else float(c.precio_base or 0))
        saldo = c.obtener_saldo_anterior(mes, anio)
        pagos = float(h.monto_pagado or 0) if h else 0.0
        rec = recargo_vigente(h)
        if rec > 0.01:
            recargo_total += rec
            recargo_pct = recargo_pct or h.recargo_pct
        total_deuda += abono + extras + rec + saldo - pagos
    saldo_a_favor = _saldo_grupo_para_mes(grupo, mes, anio)
    total_deuda = max(0.0, total_deuda - saldo_a_favor)
    saludo = obtener_saludo_tiempo(grupo.nombre)
    from app.models.plantilla_mensaje import PlantillaMensaje, renderizar_template
    pt = PlantillaMensaje.get_activa()
    variables = {
        'saludo': (saludo, None),
        'deuda':  (format_money(total_deuda), None),
        'mes':    (MESES_LARGO[mes - 1], None),
        'anio':   (str(anio), None),
    }
    variables.update(_vars_recargo(total_deuda, round(recargo_total, 2), recargo_pct))
    texto = renderizar_template(pt.get_template_recordatorio(), variables)
    tel = limpiar_telefono(telefono_repr)
    return jsonify({"url": f"whatsapp://send?phone={tel}&text={urllib.parse.quote(texto)}"})


@dashboard_bp.route("/api/wa-url-recordatorio/<int:id_historial>")
@login_required
@admin_required
def api_wa_url_recordatorio(id_historial):
    hist = AbonoHistorico.query.get_or_404(id_historial)
    casa = Casa.query.options(
        selectinload(Casa.historial_abonos),
        selectinload(Casa.historial_pausas),
        selectinload(Casa.visitas).selectinload(Visit.productos).joinedload(VisitProduct.product),
        selectinload(Casa.visitas).joinedload(Visit.promo),
        selectinload(Casa.visitas).selectinload(Visit.servicios)
    ).get(hist.casa_id)
    if not casa or not casa.telefono:
        return jsonify({"url": None})
    mes, anio = hist.mes, hist.anio
    from app.models.configuracion import Configuracion
    _pcfg_wa_r = Configuracion.get('proporcional_desde')
    pausado = _casa_pausada_en_mes(casa, mes, anio)
    bd_r = _wa_breakdown(casa, mes, anio, hist, pausado, _pcfg_wa_r)
    saldo_anterior = casa.obtener_saldo_anterior(mes, anio)
    pagos = float(hist.monto_pagado or 0)
    _bd_ab, _bd_ex = _bd_totals(bd_r)
    recargo = bd_r['recargo']
    deuda = _bd_ab + _bd_ex + recargo + saldo_anterior - pagos
    nombre_wa = casa.nombre_cliente if casa.nombre_cliente else get_nombre_limpio(casa)
    saludo = obtener_saludo_tiempo(nombre_wa)
    from app.models.plantilla_mensaje import PlantillaMensaje, renderizar_template
    pt = PlantillaMensaje.get_activa()
    variables = {
        'saludo': (saludo, None),
        'deuda':  (format_money(deuda), None),
        'mes':    (MESES_LARGO[mes - 1], None),
        'anio':   (str(anio), None),
    }
    variables.update(_vars_recargo(deuda, recargo, hist.recargo_pct))
    texto = renderizar_template(pt.get_template_recordatorio(), variables)
    num_tel = limpiar_telefono(casa.telefono)
    return jsonify({"url": f"whatsapp://send?phone={num_tel}&text={urllib.parse.quote(texto)}"})


@dashboard_bp.route("/toggle-pago/<int:id>", methods=["POST"])
@login_required
@admin_required
def toggle_pago(id):
    data = request.get_json(silent=True) or {}
    action = data.get("action")
    
    registro = AbonoHistorico.query.get_or_404(id)
    pagado = getattr(registro, 'pagado', False)
    enviado = getattr(registro, 'mensaje_enviado', False)
    url_wa = None
    wa_chat_url = None

    if action == 'undo_mensaje':
        registro.mensaje_enviado = False
        if hasattr(registro, 'doble_instancia_enviada'):
            registro.doble_instancia_enviada = False
        db.session.commit()
        return jsonify({"success": True})

    if action == 'undo' or (pagado and action != 'advance'):
        # --- AUDITORÍA: deshacer pago ---
        casa_undo = registro.casa
        mes_nombre_undo = nombre_mes(registro.mes)
        registrar_auditoria(
            current_user.username,
            'DESHACER_PAGO',
            f"{casa_undo.nombre_formateado()} — {mes_nombre_undo} {registro.anio}"
        )

        txns_to_revert = []
        if getattr(registro, 'detalle_pagos', None):
            for p in registro.detalle_pagos.split('|'):
                if ':' in p:
                    txns_to_revert.append(p.split(':')[0])
        elif getattr(registro, 'transaccion_id', None):
            txns_to_revert.append(registro.transaccion_id)

        if txns_to_revert:
            for t_id in txns_to_revert:
                hermanos = AbonoHistorico.query.filter(
                    or_(
                        AbonoHistorico.transaccion_id == t_id,
                        AbonoHistorico.detalle_pagos.like(f"%{t_id}%")
                    )
                ).all()
                for h in hermanos:
                    revertir_transaccion(h, t_id)
        else:
            revertir_transaccion(registro, "VIEJO")

    elif action == 'advance' or not pagado:
        if not pagado and not enviado:
            registro.mensaje_enviado = True
            casa = registro.casa
            if casa.telefono:
                from app.models.configuracion import Configuracion
                _pcfg_tw = Configuracion.get('proporcional_desde')
                _pausado_tw = _casa_pausada_en_mes(casa, registro.mes, registro.anio)
                bd = _wa_breakdown(casa, registro.mes, registro.anio, registro, _pausado_tw, _pcfg_tw)
                saldo_anterior_visual = casa.obtener_saldo_anterior(registro.mes, registro.anio)
                pagos_en_este_dashboard = float(registro.monto_pagado or 0)
                texto_wa = generar_wa_individual(
                    casa, registro.mes, registro.anio,
                    bd['abono'], bd['extras'], saldo_anterior_visual, pagos_en_este_dashboard,
                    proporcional=bd['proporcional'],
                    extras_proporcional=bd['extras_prop'],
                    detalle_proporcional=bd['detalle_extras_prop'],
                    proporcional_anterior=bd['proporcional_ant'],
                    extras_proporcional_anterior=bd['extras_prop_ant'],
                    detalle_proporcional_anterior=bd['detalle_extras_prop_ant'],
                    servicios=bd['detalle_servicios'],
                    recargo=bd['recargo'], recargo_pct=registro.recargo_pct,
                    pausa_parcial=bd['pausa_parcial']
                )
                url_wa = f"whatsapp://send?phone={limpiar_telefono(casa.telefono)}&text={urllib.parse.quote(texto_wa)}"
        else:
            casa = registro.casa
            perdonados = _perdonar_si(data.get("recargo"), casa, registro.mes, registro.anio)
            datos = casa.obtener_gastos_mensuales(registro.mes, registro.anio)
            saldo_ant = casa.obtener_saldo_anterior(registro.mes, registro.anio)
            total_a_pagar = float(datos['total']) + saldo_ant - float(registro.monto_pagado or 0)

            # --- AUDITORÍA: marcar pagado ---
            mes_nombre_pago = nombre_mes(registro.mes)
            registrar_auditoria(
                current_user.username,
                'PAGO',
                f"{casa.nombre_formateado()} — {mes_nombre_pago} {registro.anio} — ${format_money(total_a_pagar)}"
            )

            if total_a_pagar > 0.01:
                aplicar_pago_en_cascada(casa, total_a_pagar, current_user.username, registro.mes, registro.anio)
            else:
                registro.pagado = True
                registro.mensaje_enviado = True
                registro.cobrado_por = current_user.username
                registro.fecha_pago = obtener_marca_tiempo(registro.mes, registro.anio)

                if hasattr(registro, 'transaccion_id'):
                    txn_id = f"TXN-{uuid.uuid4().hex[:8].upper()}"
                    registro.transaccion_id = txn_id
                    detalle_str = f"{txn_id}:{total_a_pagar}"
                    actual = getattr(registro, 'detalle_pagos', None)
                    registro.detalle_pagos = f"{actual}|{detalle_str}" if actual else detalle_str

            _vincular_perdon(perdonados, registro.transaccion_id)
            wa_chat_url = generar_wa_chat_url(casa)

    db.session.commit()
    return jsonify({"success": True, "url_wa": url_wa, "wa_chat_url": wa_chat_url})


@dashboard_bp.route("/cobrar-alta/<int:id_historial>", methods=["POST"])
@login_required
@admin_required
def cobrar_alta(id_historial):
    registro = AbonoHistorico.query.get_or_404(id_historial)
    casa = registro.casa
    modo = (request.get_json(silent=True) or {}).get("modo")
    if modo not in ("proporcional", "completo"):
        return jsonify({"success": False, "error": "Modo inválido"}), 400
    d = fact.desglose(casa, registro.mes, registro.anio, hist=registro)
    if not d['alta_diferida'] or float(registro.monto_pagado or 0) > 0.01:
        return jsonify({"success": False, "error": "No aplica"}), 400

    nm, na = fact.mes_siguiente(registro.mes, registro.anio)
    h_next = AbonoHistorico.query.filter_by(casa_id=casa.id, mes=nm, anio=na).first()

    monto = fact.proporcional_diferido(casa, d['fecha_alta']) if modo == "proporcional" else float(casa.precio_base or 0)

    if h_next is not None:
        ed = fact.desglose(casa, nm, na, hist=h_next)['productos_ant']
        pa = float(h_next.proporcional_anterior or 0)
        h_next.monto = round(float(h_next.monto or 0) - pa - ed, 2)
        h_next.proporcional_anterior = None

    registro.monto = monto
    registro.pagado = False
    registro.mensaje_enviado = False
    registro.cobrado_por = None
    registro.fecha_pago = None
    registro.transaccion_id = None
    registro.detalle_pagos = None
    casa.proporcional_pendiente = None
    casa.cobro_alta_inmediato = True

    registrar_auditoria(
        current_user.username,
        'COBRO_ALTA',
        f"{casa.nombre_formateado()} — {nombre_mes(registro.mes)} {registro.anio} — {'con' if modo == 'proporcional' else 'sin'} proporcional — ${format_money(monto)}"
    )
    db.session.commit()
    return jsonify({"success": True})


@dashboard_bp.route("/marcar-pagado-directo/<int:id>", methods=["POST"])
@login_required
@admin_required
def marcar_pagado_directo(id):
    registro = AbonoHistorico.query.get_or_404(id)
    casa = registro.casa
    perdonados = _perdonar_si((request.get_json(silent=True) or {}).get("recargo"), casa, registro.mes, registro.anio)
    datos = casa.obtener_gastos_mensuales(registro.mes, registro.anio)
    saldo_ant = casa.obtener_saldo_anterior(registro.mes, registro.anio)

    total_a_pagar = float(datos['total']) + saldo_ant - float(registro.monto_pagado or 0)

    # --- AUDITORÍA ---
    mes_nombre_d = nombre_mes(registro.mes)
    registrar_auditoria(
        current_user.username,
        'PAGO',
        f"{casa.nombre_formateado()} — {mes_nombre_d} {registro.anio} — ${format_money(total_a_pagar)}"
    )

    if total_a_pagar > 0.01:
        aplicar_pago_en_cascada(casa, total_a_pagar, current_user.username, registro.mes, registro.anio)
    else:
        registro.pagado = True
        registro.mensaje_enviado = True
        registro.cobrado_por = current_user.username
        registro.fecha_pago = obtener_marca_tiempo(registro.mes, registro.anio)
        if hasattr(registro, 'transaccion_id'):
            txn_id = f"TXN-{uuid.uuid4().hex[:8].upper()}"
            registro.transaccion_id = txn_id
            detalle_str = f"{txn_id}:{total_a_pagar}"
            actual = getattr(registro, 'detalle_pagos', None)
            registro.detalle_pagos = f"{actual}|{detalle_str}" if actual else detalle_str

    _vincular_perdon(perdonados, registro.transaccion_id)
    db.session.commit()
    return jsonify({"success": True, "wa_chat_url": generar_wa_chat_url(casa)})


@dashboard_bp.route("/sync-abonos", methods=["POST"])
@login_required
@admin_required
def sync_abonos():
    mes = request.form.get("mes", type=int)
    anio = request.form.get("anio", type=int)
    if not mes or not anio: return redirect(url_for('dashboard.index'))
    _cerrar_mes(mes, anio, current_user.username)
    return redirect(url_for('dashboard.index', mes=mes, anio=anio))


def _auto_cerrar_mes_anterior():
    from app.models.configuracion import Configuracion
    _now = datetime.now()
    mes = 12 if _now.month == 1 else _now.month - 1
    anio = _now.year - 1 if _now.month == 1 else _now.year
    clave = f"{anio}-{mes:02d}"
    if Configuracion.get('auto_cierre_ultimo') == clave:
        return
    try:
        if not CierreMes.query.filter_by(mes=mes, anio=anio).first():
            _cerrar_mes(mes, anio, 'SISTEMA (Cierre automático)')
        Configuracion.set('auto_cierre_ultimo', clave)
        db.session.commit()
    except Exception:
        db.session.rollback()


def _cerrar_mes(mes, anio, usuario):
    cierre = CierreMes.query.filter_by(mes=mes, anio=anio).first()
    if not cierre:
        db.session.add(CierreMes(mes=mes, anio=anio))

    casas_sync = Casa.query.options(
        selectinload(Casa.historial_pausas),
        selectinload(Casa.historial_abonos),
        selectinload(Casa.visitas).selectinload(Visit.productos).joinedload(VisitProduct.product),
        selectinload(Casa.visitas).joinedload(Visit.promo),
        selectinload(Casa.visitas).selectinload(Visit.servicios)
    ).all()
    hist_sync_dict = {h.casa_id: h for h in AbonoHistorico.query.filter_by(mes=mes, anio=anio).all()}
    _prop_cfg_sync = fact.cfg_proporcional()

    for casa in casas_sync:
        hist = hist_sync_dict.get(casa.id)
        d = fact.desglose(casa, mes, anio, hist=None, cfg=_prop_cfg_sync)
        if not casa.activo and d['productos'] <= 0:
            continue

        prop = d['proporcional_ant']
        alta_inmediata = d['es_mes_alta'] and not d['alta_diferida']

        if hist is not None:
            if prop > 0:
                if not getattr(hist, 'proporcional_anterior', None):
                    hist.proporcional_anterior = prop
                    hist.monto = float(hist.monto or 0) + prop
                casa.proporcional_pendiente = None
            elif alta_inmediata:
                casa.proporcional_pendiente = None
            continue

        nuevo = AbonoHistorico(casa_id=casa.id, mes=mes, anio=anio, monto=round(d['total'] - d['productos'], 2))
        if prop > 0:
            nuevo.proporcional_anterior = prop
            casa.proporcional_pendiente = None
        elif alta_inmediata:
            casa.proporcional_pendiente = None
        db.session.add(nuevo)

    mes_nombre_s = nombre_mes(mes)
    registrar_auditoria(usuario, 'CERRAR_MES', f"{mes_nombre_s} {anio}")
    db.session.commit()

@dashboard_bp.route("/unsync-abonos", methods=["POST"])
@login_required
@admin_required
def unsync_abonos():
    mes = request.form.get("mes", type=int)
    anio = request.form.get("anio", type=int)
    if mes and anio:
        CierreMes.query.filter_by(mes=mes, anio=anio).delete()
        mes_nombre_u = nombre_mes(mes)
        registrar_auditoria(current_user.username, 'ABRIR_MES', f"{mes_nombre_u} {anio}")
        db.session.commit()
    return redirect(url_for('dashboard.index', mes=mes, anio=anio))


@dashboard_bp.route("/marcar-mensaje-grupo/<int:grupo_id>", methods=["POST"])
@login_required
@admin_required
def marcar_mensaje_grupo(grupo_id):
    mes = request.json.get("mes")
    anio = request.json.get("anio")
    casas_grupo = Casa.query.filter_by(grupo_id=grupo_id, activo=True).all()
    historiales = AbonoHistorico.query.filter(
        AbonoHistorico.casa_id.in_([c.id for c in casas_grupo]),
        AbonoHistorico.mes == mes,
        AbonoHistorico.anio == anio
    ).all()
    for h in historiales:
        h.mensaje_enviado = True
    db.session.commit()
    return jsonify({"success": True})


@dashboard_bp.route("/toggle-pago-grupo/<int:grupo_id>", methods=["POST"])
@login_required
@admin_required
def toggle_pago_grupo(grupo_id):
    from app.models.configuracion import Configuracion
    mes = request.json.get("mes")
    anio = request.json.get("anio")
    action = request.json.get("action")
    _pcfg_tpg = Configuracion.get('proporcional_desde')
    
    casas_grupo = Casa.query.filter_by(grupo_id=grupo_id, activo=True).options(
        joinedload(Casa.grupo),
        selectinload(Casa.historial_abonos),
        selectinload(Casa.historial_pausas),
        selectinload(Casa.visitas).selectinload(Visit.productos).joinedload(VisitProduct.product),
        selectinload(Casa.visitas).joinedload(Visit.promo),
        selectinload(Casa.visitas).selectinload(Visit.servicios)
    ).all()
    historiales = AbonoHistorico.query.filter(
        AbonoHistorico.casa_id.in_([c.id for c in casas_grupo]),
        AbonoHistorico.mes == mes,
        AbonoHistorico.anio == anio
    ).all()

    if not historiales:
        return jsonify({"success": False, "message": "Sin historiales para este período. Cerrá el mes primero."})

    # Usar len() > 0 para evitar que all([]) = True engañe la lógica de estado
    all_pagado  = len(historiales) > 0 and all(h.pagado for h in historiales)
    all_enviado = len(historiales) > 0 and all(h.mensaje_enviado for h in historiales)
    url_wa = None
    wa_chat_url = None

    if action == 'undo_mensaje':
        for h in historiales:
            h.mensaje_enviado = False
            if hasattr(h, 'doble_instancia_enviada'):
                h.doble_instancia_enviada = False
        db.session.commit()
        return jsonify({"success": True})

    if action == 'undo':
        # ── DESHACER PAGO ────────────────────────────────────────────
        from app.models.grupo import GrupoCliente
        grupo_undo = GrupoCliente.query.get(grupo_id)
        if grupo_undo:
            if grupo_undo.saldo_a_favor_previo is not None:
                grupo_undo.saldo_a_favor = grupo_undo.saldo_a_favor_previo
                grupo_undo.saldo_desde_mes = grupo_undo.saldo_desde_mes_previo
                grupo_undo.saldo_desde_anio = grupo_undo.saldo_desde_anio_previo
                grupo_undo.saldo_a_favor_previo = None
                grupo_undo.saldo_desde_mes_previo = None
                grupo_undo.saldo_desde_anio_previo = None
                grupo_undo.ultimo_saldo_aplicado = 0
            # else: pago via toggle (no modificó saldo) → no tocar saldo
        if casas_grupo:
            grupo_obj_aud = casas_grupo[0].grupo
            mes_nombre_gu = nombre_mes(mes)
            registrar_auditoria(
                current_user.username,
                'DESHACER_PAGO',
                f"Grupo {grupo_obj_aud.nombre if grupo_obj_aud else grupo_id} — {mes_nombre_gu} {anio}"
            )

        txns_to_revert = set()
        for h in historiales:
            if getattr(h, 'detalle_pagos', None):
                for p in h.detalle_pagos.split('|'):
                    if ':' in p:
                        txns_to_revert.add(p.split(':')[0])
            elif getattr(h, 'transaccion_id', None):
                txns_to_revert.add(h.transaccion_id)

        if txns_to_revert:
            for t_id in txns_to_revert:
                hermanos = AbonoHistorico.query.filter(
                    or_(
                        AbonoHistorico.transaccion_id == t_id,
                        AbonoHistorico.detalle_pagos.like(f"%{t_id}%")
                    )
                ).all()
                for hm in hermanos:
                    revertir_transaccion(hm, t_id)
        else:
            for h in historiales:
                revertir_transaccion(h, "VIEJO")

    elif action == 'advance':
        if all_pagado:
            # Ya están todos pagados, nada que hacer
            pass

        elif all_enviado:
            # ── NOTIFICADO → PAGADO ──────────────────────────────────
            grupo_obj_p = casas_grupo[0].grupo if casas_grupo else None
            if grupo_obj_p:
                mes_nombre_gp = nombre_mes(mes)
                registrar_auditoria(
                    current_user.username,
                    'PAGO',
                    f"Grupo {grupo_obj_p.nombre if grupo_obj_p else grupo_id} — {mes_nombre_gp} {anio}"
                )
                # Snapshot
                grupo_obj_p.saldo_a_favor_previo = grupo_obj_p.saldo_a_favor
                grupo_obj_p.saldo_desde_mes_previo = grupo_obj_p.saldo_desde_mes
                grupo_obj_p.saldo_desde_anio_previo = grupo_obj_p.saldo_desde_anio
                _saldo_toggle = _saldo_grupo_para_mes(grupo_obj_p, mes, anio)

            txn_id = f"TXN-{uuid.uuid4().hex[:8].upper()}"
            deuda_casas = 0.0
            for h in historiales:
                c = h.casa
                perdonados = _perdonar_si(request.json.get("recargo"), c, mes, anio)
                datos = c.obtener_gastos_mensuales(mes, anio)
                saldo_ant = c.obtener_saldo_anterior(mes, anio)
                total_a_pagar = float(datos['total']) + saldo_ant - float(h.monto_pagado or 0)

                if total_a_pagar > 0.01:
                    deuda_casas += total_a_pagar
                    aplicar_pago_en_cascada(c, total_a_pagar, current_user.username, mes, anio)
                else:
                    h.pagado = True
                    h.mensaje_enviado = True
                    h.cobrado_por = current_user.username
                    h.fecha_pago = obtener_marca_tiempo(mes, anio)
                    if hasattr(h, 'transaccion_id'):
                        h.transaccion_id = txn_id
                        detalle_str = f"{txn_id}:0.0"
                        actual = getattr(h, 'detalle_pagos', None)
                        h.detalle_pagos = f"{actual}|{detalle_str}" if actual else detalle_str
                _vincular_perdon(perdonados, h.transaccion_id)

            if grupo_obj_p:
                saldo_aplicado = min(_saldo_toggle, deuda_casas)
                grupo_obj_p.saldo_a_favor = float(grupo_obj_p.saldo_a_favor or 0) - saldo_aplicado
                if grupo_obj_p.saldo_a_favor <= 0.01:
                    grupo_obj_p.saldo_a_favor = 0.0
                    grupo_obj_p.saldo_desde_mes = None
                    grupo_obj_p.saldo_desde_anio = None
                grupo_obj_p.ultimo_saldo_aplicado = saldo_aplicado

            wa_chat_url = next((generar_wa_chat_url(c) for c in casas_grupo if c.telefono), None)

        else:
            # ── PENDIENTE → NOTIFICADO ───────────────────────────────
            for h in historiales:
                h.mensaje_enviado = True
                h.pagado = False

            grupo = casas_grupo[0].grupo
            telefono_repr = next((c.telefono for c in casas_grupo if c.telefono), None)

            if telefono_repr:
                casas_data = []
                total_grupo_mes = 0
                total_grupo_saldo_ant_visual = 0
                total_pagos_dashboard = 0

                for h in historiales:
                    c = h.casa
                    pausado = _casa_pausada_en_mes(c, mes, anio)
                    bd = _wa_breakdown(c, mes, anio, h, pausado, _pcfg_tpg)
                    abono, extras = _bd_totals(bd)
                    saldo_ant = c.obtener_saldo_anterior(mes, anio)

                    total_grupo_mes += (abono + extras + bd['recargo'])
                    total_grupo_saldo_ant_visual += saldo_ant
                    total_pagos_dashboard += float(h.monto_pagado or 0)

                    casas_data.append({'casa': c, 'abono': abono, 'extras': extras, 'saldo_anterior': saldo_ant, 'pausado': pausado, 'label_abono': _bd_label(bd), 'servicios': bd['detalle_servicios'], 'recargo': bd['recargo'], 'recargo_pct': h.recargo_pct})

                saldo_a_favor_grupo = _saldo_grupo_para_mes(grupo, mes, anio)
                texto_wa = generar_wa_grupo(grupo.nombre, casas_data, mes, anio, total_grupo_mes, total_grupo_saldo_ant_visual, total_pagos_dashboard, saldo_a_favor_grupo)

                url_wa = f"whatsapp://send?phone={limpiar_telefono(telefono_repr)}&text={urllib.parse.quote(texto_wa)}"

    db.session.commit()
    return jsonify({"success": True, "url_wa": url_wa, "wa_chat_url": wa_chat_url})

@dashboard_bp.route("/registrar-pago-grupo/<int:grupo_id>", methods=["POST"])
@login_required
@admin_required
def registrar_pago_grupo(grupo_id):
    mes = request.json.get("mes")
    anio = request.json.get("anio")
    monto_ingresado = float(request.json.get("monto", 0))
    monto_usd = request.json.get("monto_usd")
    cotizacion_usd = request.json.get("cotizacion_usd")

    from app.models.grupo import GrupoCliente
    casas_grupo = Casa.query.filter_by(grupo_id=grupo_id, activo=True).options(
        selectinload(Casa.historial_abonos),
        selectinload(Casa.historial_pausas),
        selectinload(Casa.visitas).selectinload(Visit.productos).joinedload(VisitProduct.product),
        selectinload(Casa.visitas).joinedload(Visit.promo),
        selectinload(Casa.visitas).selectinload(Visit.servicios)
    ).all()
    grupo_obj = GrupoCliente.query.get(grupo_id)
    historiales = AbonoHistorico.query.filter(
        AbonoHistorico.casa_id.in_([c.id for c in casas_grupo]),
        AbonoHistorico.mes == mes,
        AbonoHistorico.anio == anio
    ).all()

    # --- AUDITORÍA ---
    if casas_grupo and monto_ingresado > 0:
        mes_nombre_rg = nombre_mes(mes)
        if monto_usd and cotizacion_usd:
            detalle_rg = f"Grupo {grupo_obj.nombre if grupo_obj else grupo_id} — {mes_nombre_rg} {anio} — {format_money(float(monto_usd))} USD X ${format_money(float(cotizacion_usd))} = ${format_money(monto_ingresado)}"
        else:
            detalle_rg = f"Grupo {grupo_obj.nombre if grupo_obj else grupo_id} — {mes_nombre_rg} {anio} — ${format_money(monto_ingresado)}"
        registrar_auditoria(current_user.username, 'PAGO_PARCIAL', detalle_rg)

    deudas = []
    total_deuda_grupo = 0

    perdonados_por_hist = {}
    for h in historiales:
        perdonados_por_hist[h.id] = _perdonar_si(request.json.get("recargo"), h.casa, mes, anio)

    for h in historiales:
        c = h.casa
        total_mes = float(c.obtener_gastos_mensuales(mes, anio)['total'])
        saldo_ant = c.obtener_saldo_anterior(mes, anio)
        deuda_total = total_mes + saldo_ant
        # Clamp a 0: si la casa tiene saldo a favor (deuda_restante < 0), no genera deuda
        deuda_restante = max(0.0, deuda_total - float(h.monto_pagado or 0))

        total_deuda_grupo += deuda_restante
        deudas.append({"hist": h, "restante": deuda_restante})

    # Solo usar saldo_a_favor si fue generado en un mes anterior al actual
    saldo_grupo = 0.0
    if grupo_obj and float(grupo_obj.saldo_a_favor or 0) > 0.01:
        sm, sy = grupo_obj.saldo_desde_mes, grupo_obj.saldo_desde_anio
        if sm and sy and (anio, mes) > (sy, sm):
            saldo_grupo = float(grupo_obj.saldo_a_favor)
    disponible_total = monto_ingresado + saldo_grupo

    if disponible_total >= total_deuda_grupo:
        # Pagar cada casa exactamente su deuda (sin distribuir sobrante a las casas)
        for d in deudas:
            if d["restante"] > 0.01:
                aplicar_pago_en_cascada(d["hist"].casa, d["restante"], current_user.username, mes, anio)
        # El sobrante queda a favor del grupo, registrado desde este mes
        if grupo_obj is not None:
            grupo_obj.saldo_a_favor_previo = grupo_obj.saldo_a_favor
            grupo_obj.saldo_desde_mes_previo = grupo_obj.saldo_desde_mes
            grupo_obj.saldo_desde_anio_previo = grupo_obj.saldo_desde_anio
            grupo_obj.saldo_a_favor = disponible_total - total_deuda_grupo
            grupo_obj.saldo_desde_mes = mes
            grupo_obj.saldo_desde_anio = anio
            grupo_obj.ultimo_saldo_aplicado = saldo_grupo
    else:
        # Pago parcial: aplica en cascada hasta agotar el disponible (incluyendo saldo del grupo)
        if grupo_obj is not None:
            grupo_obj.saldo_a_favor_previo = grupo_obj.saldo_a_favor
            grupo_obj.saldo_desde_mes_previo = grupo_obj.saldo_desde_mes
            grupo_obj.saldo_desde_anio_previo = grupo_obj.saldo_desde_anio
            grupo_obj.saldo_a_favor = 0.0
            grupo_obj.saldo_desde_mes = None
            grupo_obj.saldo_desde_anio = None
            grupo_obj.ultimo_saldo_aplicado = saldo_grupo
        plata_disponible = disponible_total
        for d in deudas:
            if plata_disponible <= 0.01:
                break
            if d["restante"] <= 0.01:
                continue  # casa con saldo a favor, no requiere pago
            if plata_disponible >= d["restante"]:
                aplicar_pago_en_cascada(d["hist"].casa, d["restante"], current_user.username, mes, anio)
                plata_disponible -= d["restante"]
            else:
                aplicar_pago_en_cascada(d["hist"].casa, plata_disponible, current_user.username, mes, anio)
                plata_disponible = 0

    for h in historiales:
        _vincular_perdon(perdonados_por_hist.get(h.id), h.transaccion_id)
    db.session.commit()
    wa_chat_url = next((generar_wa_chat_url(c) for c in casas_grupo if c.telefono), None)
    return jsonify({"success": True, "wa_chat_url": wa_chat_url})


@dashboard_bp.route("/registrar-pago-especial/<int:id_historial>", methods=["POST"])
@login_required
@admin_required
def registrar_pago_especial(id_historial):
    registro = AbonoHistorico.query.get_or_404(id_historial)
    monto_ingresado = float(request.json.get("monto", 0))
    monto_usd = request.json.get("monto_usd")
    cotizacion_usd = request.json.get("cotizacion_usd")

    if monto_ingresado > 0:
        perdonados = _perdonar_si(request.json.get("recargo"), registro.casa, registro.mes, registro.anio)
        aplicaciones = aplicar_pago_en_cascada(registro.casa, monto_ingresado, current_user.username, registro.mes, registro.anio)
        _vincular_perdon(perdonados, registro.transaccion_id)

        # --- AUDITORÍA ---
        mes_nombre_e = nombre_mes(registro.mes)
        if monto_usd and cotizacion_usd:
            base_e = f"{registro.casa.nombre_formateado()} — {mes_nombre_e} {registro.anio} — {format_money(float(monto_usd))} USD X ${format_money(float(cotizacion_usd))} = ${format_money(monto_ingresado)}"
        else:
            base_e = f"{registro.casa.nombre_formateado()} — {mes_nombre_e} {registro.anio} — ${format_money(monto_ingresado)}"
        if len(aplicaciones) > 1:
            desglose = ' | '.join(
                f"{nombre_mes(m)} {a}: ${format_money(mo)}"
                for (m, a), mo in sorted(aplicaciones.items())
            )
            detalle_e = f"{base_e} → {desglose}"
        else:
            detalle_e = base_e
        registrar_auditoria(current_user.username, 'PAGO_PARCIAL', detalle_e)

    db.session.commit()
    return jsonify({"success": True, "wa_chat_url": generar_wa_chat_url(registro.casa)})


@dashboard_bp.route("/planilla-impresion")
@login_required
@admin_required
def planilla_impresion():
    mes    = int(request.args.get("mes",    datetime.now().month))
    anio   = int(request.args.get("anio",   datetime.now().year))
    filtro = request.args.get("filtro", "todos")
    
    registro_congelado = CierreMes.query.filter_by(mes=mes, anio=anio).first()
    mes_congelado = True if registro_congelado else False

    casas_raw = Casa.query.options(
        joinedload(Casa.country),
        joinedload(Casa.barrio),
        joinedload(Casa.grupo),
        selectinload(Casa.historial_pausas),
        selectinload(Casa.visitas).selectinload(Visit.productos).joinedload(VisitProduct.product),
        selectinload(Casa.visitas).joinedload(Visit.promo),
        selectinload(Casa.visitas).selectinload(Visit.servicios),
        selectinload(Casa.historial_abonos)
    ).all()
    historial_dict = {h.casa_id: h for h in AbonoHistorico.query.filter_by(mes=mes, anio=anio).all()}
    saldos_batch = calcular_saldos_anteriores_batch(mes, anio, casas_raw)

    casas = []
    for c in casas_raw:
        # Excluir clientes cuya fecha de inicio es posterior al mes consultado
        if c.fecha_creacion:
            if (c.fecha_creacion.year, c.fecha_creacion.month) > (anio, mes):
                continue
        datos_v = c.obtener_gastos_mensuales(mes, anio, hist=historial_dict.get(c.id))
        if not c.activo and float(datos_v.get("extras", 0)) <= 0:
            continue
        casas.append(c)

    casas.sort(key=natural_sort_key)

    reporte_sueltas = []
    reporte_grupos = {}

    for casa in casas:
        historial = historial_dict.get(casa.id)
        _d = fact.desglose(casa, mes, anio, hist=historial)
        producto = _d['productos']

        pausado_mes = _d['pausado']
        if pausado_mes and producto == 0:
            continue
        abono = round(_d['total'] - producto, 2)

        saldo_anterior_visual = saldos_batch.get(casa.id, 0.0)

        total_a_pagar = abono + producto + saldo_anterior_visual

        if not casa.activo and total_a_pagar <= 0.1:
            continue

        monto_pagado_mes_actual = float(getattr(historial, 'monto_pagado', 0) or 0)

        esta_pagado = False
        if historial and getattr(historial, 'pagado', False) and (total_a_pagar - monto_pagado_mes_actual) <= 0.01:
            esta_pagado = True
        elif total_a_pagar <= 0.01 and historial and getattr(historial, 'pagado', False):
            esta_pagado = True

        notificado = bool(getattr(historial, 'mensaje_enviado', False)) if historial else False
        tiene_saldo = saldo_anterior_visual > 0.1
        pago_parcial = monto_pagado_mes_actual > 0 and not esta_pagado

        # Estado para filtros: pagado > notificado > saldar > pendiente
        # "saldar" = solo quienes hicieron un pago parcial (tienen el botón amarillo)
        # Saldo anterior sin pago = pendiente o notificado, no saldar
        if esta_pagado:
            estado = "pagado"
        elif notificado:
            estado = "notificado"
        elif pago_parcial:
            estado = "saldar"
        else:
            estado = "pendiente"

        # Monto restante a cobrar (total menos lo ya pagado este mes)
        restante = max(0.0, total_a_pagar - monto_pagado_mes_actual)

        # Agrupa productos del mes (normales + extras) sin distinguir origen
        prods_agrupados = {}
        for v in casa.visitas:
            if v.fecha.month == mes and v.fecha.year == anio:
                for vp in v.productos:
                    nombre = vp.product.nombre.strip()
                    unidad = (vp.product.unidad or "").strip()
                    clave = f"{nombre}_{unidad}"
                    if clave not in prods_agrupados:
                        prods_agrupados[clave] = {"nombre": nombre, "unidad": unidad, "cantidad": 0.0}
                    prods_agrupados[clave]["cantidad"] += float(vp.cantidad)

        detalle_prods = []
        for p in prods_agrupados.values():
            c = p["cantidad"]
            cant_str = str(int(c)) if c == int(c) else str(round(c, 2))
            detalle_prods.append(f"{cant_str}{p['unidad']} {p['nombre']}")

        texto_detalle = ", ".join(detalle_prods)

        item = {
            "cliente": casa.nombre_formateado(),
            "producto": producto,
            "detalle_productos": texto_detalle,
            "abono": abono,
            "saldo_anterior": saldo_anterior_visual,
            "total_a_pagar": total_a_pagar,
            "restante": restante,
            "monto_pagado": monto_pagado_mes_actual,
            "pagado": esta_pagado,
            "notificado": notificado,
            "tiene_saldo": tiene_saldo,
            "pago_parcial": pago_parcial,
            "estado": estado,
        }

        if casa.grupo_id:
            if casa.grupo_id not in reporte_grupos:
                reporte_grupos[casa.grupo_id] = {
                    "nombre": casa.grupo.nombre,
                    "nombre_display": casa.grupo.nombre_display,
                    "filas": [],
                    "total_grupo": 0.0,
                    "saldo_a_favor": _saldo_grupo_para_mes(casa.grupo, mes, anio),
                    "grupo_pagado": True,
                    "grupo_notificado": False,
                    "grupo_tiene_saldo": False,
                }
            reporte_grupos[casa.grupo_id]["filas"].append(item)
            reporte_grupos[casa.grupo_id]["total_grupo"] += restante
            if not esta_pagado:
                reporte_grupos[casa.grupo_id]["grupo_pagado"] = False
            if notificado:
                reporte_grupos[casa.grupo_id]["grupo_notificado"] = True
            if tiene_saldo:
                reporte_grupos[casa.grupo_id]["grupo_tiene_saldo"] = True
        else:
            reporte_sueltas.append(item)
        
    # Calcular estado de cada grupo para filtros
    # "saldar" = solo si algún miembro hizo pago parcial (mismo criterio que filas)
    for g in reporte_grupos.values():
        any_parcial = any(f.get("pago_parcial") for f in g["filas"])
        if g["grupo_pagado"]:
            g["estado"] = "pagado"
        elif g["grupo_notificado"]:
            g["estado"] = "notificado"
        elif any_parcial:
            g["estado"] = "saldar"
        else:
            g["estado"] = "pendiente"

    return render_template("dashboard/planilla.html",
                           reporte_sueltas=reporte_sueltas,
                           reporte_grupos=list(reporte_grupos.values()),
                           mes_nombre=nombre_mes(mes, largo=True),
                           anio=anio,
                           filtro=filtro)

@dashboard_bp.route("/api/totales")
@login_required
@admin_required
def api_totales():
    mes = int(request.args.get("mes", datetime.now().month))
    anio = int(request.args.get("anio", datetime.now().year))
    
    query_casas = Casa.query.options(
        selectinload(Casa.historial_pausas),
        selectinload(Casa.historial_abonos),
        selectinload(Casa.visitas).selectinload(Visit.productos).joinedload(VisitProduct.product),
        selectinload(Casa.visitas).joinedload(Visit.promo),
        selectinload(Casa.visitas).selectinload(Visit.servicios)
    )
    casas_raw = query_casas.all()
    historial_dict = {h.casa_id: h for h in AbonoHistorico.query.filter_by(mes=mes, anio=anio).all()}
    saldos_batch = calcular_saldos_anteriores_batch(mes, anio, casas_raw)

    total_abono = 0.0
    total_extras = 0.0
    total_recaudado = 0.0
    total_deuda_anterior = 0.0

    for casa in casas_raw:
        historial = historial_dict.get(casa.id)
        _d = fact.desglose(casa, mes, anio, hist=historial)
        extras_v = _d['productos']

        if not casa.activo and extras_v <= 0:
            continue

        saldo_anterior_real = saldos_batch.get(casa.id, 0.0)
        abono_mes = round(_d['total'] - extras_v, 2)

        # obtener_saldo_anterior ya refleja correctamente todos los pagos en cascada
        saldo_anterior_visual = saldo_anterior_real

        if not casa.activo and (abono_mes + extras_v + saldo_anterior_visual) <= 0.1:
            continue

        total_mes = abono_mes + extras_v

        if saldo_anterior_visual > 0:
            total_deuda_anterior += saldo_anterior_visual

        monto_pagado_mes_actual = float(getattr(historial, 'monto_pagado', 0) or 0)
        pagos_en_este_dashboard = monto_pagado_mes_actual

        total_abono += abono_mes
        total_extras += extras_v
        total_recaudado += pagos_en_este_dashboard

    total_general = total_abono + total_extras + total_deuda_anterior
    return jsonify({
        "kpi_deuda": f"${format_money(total_deuda_anterior)}",
        "kpi_recaudado": f"${format_money(total_recaudado)}",
        "kpi_pendiente": f"${format_money(total_general - total_recaudado)}",
        "kpi_total": f"${format_money(total_general)}"
    })

# ================================================
# API: WA URL ON-DEMAND
# ================================================

@dashboard_bp.route("/api/wa-url/<int:id_historial>")
@login_required
@admin_required
def api_wa_url(id_historial):
    hist = AbonoHistorico.query.get_or_404(id_historial)
    casa = Casa.query.options(
        selectinload(Casa.historial_abonos),
        selectinload(Casa.historial_pausas),
        selectinload(Casa.visitas).selectinload(Visit.productos).joinedload(VisitProduct.product),
        selectinload(Casa.visitas).joinedload(Visit.promo),
        selectinload(Casa.visitas).selectinload(Visit.servicios)
    ).get(hist.casa_id)
    if not casa or not casa.telefono:
        return jsonify({"url": None})
    mes, anio = hist.mes, hist.anio
    from app.models.plantilla_mensaje import PlantillaMensaje
    from app.models.configuracion import Configuracion
    pt = PlantillaMensaje.get_activa()
    _pcfg_wa = Configuracion.get('proporcional_desde')
    pausado = _casa_pausada_en_mes(casa, mes, anio)
    bd_wa = _wa_breakdown(casa, mes, anio, hist, pausado, _pcfg_wa)
    saldo_anterior = casa.obtener_saldo_anterior(mes, anio)
    pagos = float(hist.monto_pagado or 0)
    num_tel = limpiar_telefono(casa.telefono)
    texto = generar_wa_individual(
        casa, mes, anio, bd_wa['abono'], bd_wa['extras'], saldo_anterior, pagos, pt=pt,
        proporcional=bd_wa['proporcional'],
        extras_proporcional=bd_wa['extras_prop'],
        detalle_proporcional=bd_wa['detalle_extras_prop'],
        proporcional_anterior=bd_wa['proporcional_ant'],
        extras_proporcional_anterior=bd_wa['extras_prop_ant'],
        detalle_proporcional_anterior=bd_wa['detalle_extras_prop_ant'],
        servicios=bd_wa['detalle_servicios'],
        recargo=bd_wa['recargo'], recargo_pct=hist.recargo_pct,
        pausa_parcial=bd_wa['pausa_parcial']
    )
    return jsonify({"url": f"whatsapp://send?phone={num_tel}&text={urllib.parse.quote(texto)}"})


@dashboard_bp.route("/api/wa-url-grupo/<int:grupo_id>")
@login_required
@admin_required
def api_wa_url_grupo(grupo_id):
    mes = request.args.get("mes", type=int)
    anio = request.args.get("anio", type=int)
    if not mes or not anio:
        return jsonify({"url": None})
    from app.models.grupo import GrupoCliente
    grupo = GrupoCliente.query.get_or_404(grupo_id)
    casas_grupo = Casa.query.filter_by(grupo_id=grupo_id, activo=True).options(
        selectinload(Casa.historial_abonos),
        selectinload(Casa.historial_pausas),
        selectinload(Casa.visitas).selectinload(Visit.productos).joinedload(VisitProduct.product),
        selectinload(Casa.visitas).joinedload(Visit.promo),
        selectinload(Casa.visitas).selectinload(Visit.servicios)
    ).all()
    telefono_repr = next((c.telefono for c in casas_grupo if c.telefono), None)
    if not telefono_repr:
        return jsonify({"url": None})
    hist_dict = {h.casa_id: h for h in AbonoHistorico.query.filter(
        AbonoHistorico.casa_id.in_([c.id for c in casas_grupo]),
        AbonoHistorico.mes == mes, AbonoHistorico.anio == anio
    ).all()}
    from app.models.configuracion import Configuracion
    from app.models.plantilla_mensaje import PlantillaMensaje
    _pcfg_wa_g = Configuracion.get('proporcional_desde')
    casas_data = []
    total_grupo_mes = total_grupo_saldo = total_pagos = 0.0
    for c in casas_grupo:
        h = hist_dict.get(c.id)
        pausado = _casa_pausada_en_mes(c, mes, anio)
        bd = _wa_breakdown(c, mes, anio, h, pausado, _pcfg_wa_g)
        abono, extras = _bd_totals(bd)
        saldo = c.obtener_saldo_anterior(mes, anio)
        pagos = float(h.monto_pagado or 0) if h else 0.0
        total_grupo_mes += abono + extras + bd['recargo']
        total_grupo_saldo += saldo
        total_pagos += pagos
        casas_data.append({"casa": c, "abono": abono, "extras": extras, "saldo_anterior": saldo, "pausado": pausado, "label_abono": _bd_label(bd), "servicios": bd['detalle_servicios'], "recargo": bd['recargo'], "recargo_pct": h.recargo_pct if h else None})
    pt = PlantillaMensaje.get_activa()
    saldo_a_favor = _saldo_grupo_para_mes(grupo, mes, anio)
    texto = generar_wa_grupo(grupo.nombre, casas_data, mes, anio, total_grupo_mes, total_grupo_saldo, total_pagos, saldo_a_favor, pt=pt)
    return jsonify({"url": f"whatsapp://send?phone={limpiar_telefono(telefono_repr)}&text={urllib.parse.quote(texto)}"})


# ================================================
# API: COTIZACIÓN DÓLAR
# ================================================
@dashboard_bp.route("/api/cotizacion-dolar")
@login_required
@admin_required
def api_cotizacion_dolar():
    """Devuelve la cotización actualizada según el tipo configurado en root."""
    import urllib.request
    import json as _json
    from app.models.configuracion import Configuracion

    tipo = Configuracion.get('tipo_dolar', 'blue')  # 'blue' o 'mep'
    endpoint_map = {
        'blue': 'blue',
        'mep':  'bolsa',  # MEP = Bolsa en dolarapi.com
    }
    casa = endpoint_map.get(tipo, 'blue')

    try:
        url = f"https://dolarapi.com/v1/dolares/{casa}"
        req = urllib.request.Request(url, headers={"User-Agent": "DrPiscinas/1.0"})
        with urllib.request.urlopen(req, timeout=5) as resp:
            data = _json.loads(resp.read().decode())
        return jsonify({
            "ok":    True,
            "tipo":  tipo,
            "label": "Dólar Blue" if tipo == 'blue' else "Dólar MEP",
            "compra": data.get("compra"),
            "venta":  data.get("venta"),
        })
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 502


@dashboard_bp.route("/versiones")
@login_required
def versiones():
    if not (current_user.is_admin() or current_user.username == 'root'):
        flash("No tenés permisos para ver esta sección.", "error")
        return redirect(url_for('main.home'))
    from app.changelog import CHANGELOG
    return render_template("dashboard/versiones.html", versiones=CHANGELOG)


@dashboard_bp.route("/auditoria")
@login_required
def auditoria():
    from app.models.auditoria import AuditoriaLog
    from datetime import datetime as _dt, timedelta as _td
    if not (current_user.is_admin() or current_user.username == 'root'):
        flash("No tenés permisos para ver esta sección.", "error")
        return redirect(url_for('main.home'))

    page    = request.args.get("page", 1, type=int)
    usuario = request.args.get("usuario", "").strip()
    accion  = request.args.get("accion", "").strip()
    fecha_d = request.args.get("fecha_desde", "").strip()
    fecha_h = request.args.get("fecha_hasta", "").strip()
    casa    = request.args.get("casa", "").strip()

    q = AuditoriaLog.query.order_by(AuditoriaLog.fecha.desc())

    if current_user.username != 'root':
        q = q.filter(func.lower(AuditoriaLog.usuario).notin_(['root', 'sistema']))

    acciones_disponibles = [r[0] for r in q.with_entities(AuditoriaLog.accion).order_by(None).distinct().order_by(AuditoriaLog.accion).all()]

    if usuario:
        from app.models.user import User
        con_ese_nombre = [u.username.lower() for u in User.query if usuario.lower() in u.visible.lower()]
        otros = [u.username.lower() for u in User.query if u.username.lower() not in con_ese_nombre]
        q = q.filter(db.or_(func.lower(AuditoriaLog.usuario).in_(con_ese_nombre),
                            db.and_(AuditoriaLog.usuario.ilike(f"%{usuario}%"), func.lower(AuditoriaLog.usuario).notin_(otros))))
    if accion:
        q = q.filter(AuditoriaLog.accion == accion)
    if fecha_d:
        try:
            q = q.filter(AuditoriaLog.fecha >= _dt.strptime(fecha_d, "%Y-%m-%d"))
        except ValueError:
            pass
    if fecha_h:
        try:
            q = q.filter(AuditoriaLog.fecha < _dt.strptime(fecha_h, "%Y-%m-%d") + _td(days=1))
        except ValueError:
            pass
    if casa:
        q = q.filter(AuditoriaLog.detalle.ilike(f"%{casa}%"))

    paginacion = q.paginate(page=page, per_page=50, error_out=False)

    return render_template(
        "dashboard/auditoria.html",
        logs=paginacion.items,
        paginacion=paginacion,
        acciones_disponibles=acciones_disponibles,
        filtro_usuario=usuario,
        filtro_accion=accion,
        filtro_fecha_desde=fecha_d,
        filtro_fecha_hasta=fecha_h,
        filtro_casa=casa,
    )


@dashboard_bp.route("/test-forzar-error")
@login_required
@admin_required
def test_forzar_error():
    raise Exception("Error de prueba forzado manualmente")

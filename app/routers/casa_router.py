from flask import Blueprint, render_template, request, redirect, url_for, flash, jsonify, Response
import io
import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment
from flask_login import login_required, current_user
from app.decorators import admin_required, root_required
from app import db
from app.models import Casa, Country, Barrio
from app.models.casa_guia import CasaGuia
from app.models.visit import Visit
from app.models.visit_product import VisitProduct
from app.models.products import Product
from app.models.abono_historico import AbonoHistorico
from sqlalchemy.exc import IntegrityError
from sqlalchemy import or_, and_, case
from sqlalchemy.orm import joinedload, selectinload
from app.utils import nombre_mes, registrar_auditoria, mover_stock, natural_sort_key, nombre_propio
from app.services import cobros, facturacion as fact
from app.greenville import (
    codigo_barrio_greenville,
    es_greenville,
    lote_tiene_sector,
)
import re
import calendar
import math

DIAS_SEMANA = ['Lunes', 'Martes', 'Miércoles', 'Jueves', 'Viernes', 'Sábado', 'Domingo']

from datetime import datetime, timedelta
from app.models.casa import HistorialAumento, HistorialAumentoDetalle
import os

from app.services import pausas as _pausas_svc
from app.services import precios

casa_bp = Blueprint("casas", __name__, url_prefix="/casas")


def _country_y_barrio(country_id, barrio_id, casa=None):
    country = Country.query.get(country_id) if country_id else None
    if not country or not (country.activo or (casa and casa.country_id == country.id)):
        return None, None, "El country seleccionado no es válido."

    barrio = None
    if barrio_id:
        barrio = Barrio.query.filter_by(
            id=barrio_id,
            country_id=country.id,
        ).first()
        if barrio and not barrio.activo and not (casa and casa.barrio_id == barrio.id):
            barrio = None
        if not barrio:
            return country, None, "El barrio no pertenece al country seleccionado."

    if es_greenville(country.nombre) and not barrio:
        return country, None, "En Greenville es obligatorio seleccionar el barrio."

    return country, barrio, None


def _validar_lote_greenville(country, numero):
    if es_greenville(country.nombre) and lote_tiene_sector(numero):
        return "En Greenville elegí el barrio por separado e ingresá solo el lote, por ejemplo 47."
    return None

# ==========================================
# LOG EN TXT DE AUMENTOS (AUDITORÍA)
# ==========================================

def format_money(value):
    """Formatea números a texto con puntos en los miles (ej: 15.000)"""
    return f"{value:,.0f}".replace(",", ".")

def log_aumento_txt(cliente, p_i, aumento, p_f, mes_num):
    """Guarda el registro exacto del aumento en un archivo de texto"""
    mes_nombre = nombre_mes(mes_num, largo=True) if 1 <= mes_num <= 12 else str(mes_num)
    linea = f"{cliente} | {format_money(p_i)} | {format_money(aumento)} | {format_money(p_f)} | {mes_nombre}\n"
    
    # Se guarda en la raíz del proyecto (junto a docker-compose.yml)
    filepath = os.path.join(os.getcwd(), 'registro_aumentos.txt')
    
    escribir_encabezado = not os.path.exists(filepath) or os.path.getsize(filepath) == 0
    
    with open(filepath, "a", encoding="utf-8") as f:
        if escribir_encabezado:
            f.write("CLIENTE | P.I | AUMENTO | P.F | a partir\n")
        f.write(linea)

# ==========================================
# MAGIA DE REDONDEO Y LINEA DE TIEMPO
# ==========================================
def aplicar_redondeo(valor):
    """Redondea siempre hacia arriba al próximo múltiplo de 500."""
    # round(…, 2) evita que 115500.00000000001 salte a 116000
    return float(math.ceil(round(valor, 2) / 500) * 500)

# ==========================================
# LISTADO
# ==========================================
@casa_bp.route("/", methods=["GET"])
@login_required
@admin_required
def listar_casas():
    _pausas_svc.sincronizar_flags()
    buscar = request.args.get("buscar", "").strip()
    estado = request.args.get("estado", "todo")
    country_id = request.args.get("country_id", "")
    barrio_id = request.args.get("barrio_id", "")

    query = Casa.query

    if buscar:
        query = query.join(Country).outerjoin(Barrio).filter(
            db.or_(
                Casa.numero.ilike(f"%{buscar}%"),
                Barrio.nombre.ilike(f"%{buscar}%"),
                Country.nombre.ilike(f"%{buscar}%"),
                Casa.nombre_cliente.ilike(f"%{buscar}%")
            )
        )

    if estado in ("todo", ""):
        query = query.filter(Casa.activo == True)
    if estado == "activos":
        query = query.filter(Casa.activo == True, Casa.pausado == False)
    elif estado == "inactivos":
        query = query.filter(Casa.activo == False)
    elif estado == "pausados":
        query = query.filter(Casa.pausado == True)

    if country_id:
        query = query.filter(Casa.country_id == country_id)

    if barrio_id:
        query = query.filter(Casa.barrio_id == barrio_id)

    casas = query.all()
    casas.sort(key=natural_sort_key)

    countries = Country.query.filter_by(activo=True).order_by(Country.nombre).all()

    barrios = []
    if country_id:
        barrios = Barrio.query.filter_by(country_id=country_id, activo=True).order_by(Barrio.nombre).all()

    activos_count = Casa.query.filter_by(activo=True).count()
    pausados_count = Casa.query.filter_by(activo=True, pausado=True).count()
    inactivos_count = Casa.query.filter_by(activo=False).count()

    return render_template(
        "casas/list.html",
        casas=casas,
        countries=countries,
        barrios=barrios,
        buscar_actual=buscar,
        estado_actual=estado,
        country_actual=country_id,
        barrio_actual=barrio_id,
        activos_count=activos_count,
        pausados_count=pausados_count,
        inactivos_count=inactivos_count,
        timedelta=timedelta,
    )

@casa_bp.route("/exportar-excel", methods=["GET"])
@login_required
@admin_required
def exportar_casas_csv():
    buscar = request.args.get("buscar", "").strip()
    estado = request.args.get("estado", "todo")
    country_id = request.args.get("country_id", "")
    barrio_id = request.args.get("barrio_id", "")

    query = Casa.query

    if buscar:
        query = query.join(Country).outerjoin(Barrio).filter(
            db.or_(
                Casa.numero.ilike(f"%{buscar}%"),
                Barrio.nombre.ilike(f"%{buscar}%"),
                Country.nombre.ilike(f"%{buscar}%"),
                Casa.nombre_cliente.ilike(f"%{buscar}%")
            )
        )

    if estado in ("todo", ""):
        query = query.filter(Casa.activo == True)
    if estado == "activos":
        query = query.filter(Casa.activo == True, Casa.pausado == False)
    elif estado == "inactivos":
        query = query.filter(Casa.activo == False)
    elif estado == "pausados":
        query = query.filter(Casa.pausado == True)

    if country_id:
        query = query.filter(Casa.country_id == country_id)

    if barrio_id:
        query = query.filter(Casa.barrio_id == barrio_id)

    casas = query.all()
    casas.sort(key=natural_sort_key)

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Clientes"

    headers = ["Dirección", "Cliente", "Teléfono", "Email", "Precio Base", "Estado", "Productos"]
    ws.append(headers)
    header_fill = PatternFill("solid", fgColor="1F4E79")
    header_font = Font(bold=True, color="FFFFFF")
    for cell in ws[1]:
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center")

    for casa in casas:
        if not casa.activo:
            estado_str = "Inactivo"
        elif casa.pausado:
            estado_str = "Pausado"
        else:
            estado_str = "Activo"
        ws.append([
            casa.nombre_formateado(),
            casa.nombre_cliente or "",
            casa.telefono or "",
            casa.email or "",
            float(casa.precio_base or 0),
            estado_str,
            "No" if casa.no_usa_producto else "Sí",
        ])

    for col in ws.columns:
        max_len = max((len(str(cell.value)) if cell.value else 0) for cell in col)
        ws.column_dimensions[col[0].column_letter].width = min(max_len + 4, 50)

    output = io.BytesIO()
    wb.save(output)
    output.seek(0)
    return Response(
        output.getvalue(),
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": "attachment; filename=clientes.xlsx"}
    )


def _resumen_seleccion(casas):
    """Ej: ABRIL, FINCAS (9 de 10)."""
    totales = dict(db.session.query(Casa.country_id, db.func.count(Casa.id)).filter(Casa.activo.is_(True)).group_by(Casa.country_id))
    elegidas = {}
    for casa in casas:
        elegidas.setdefault(casa.country, []).append(casa)
    partes = []
    for country, cs in sorted(elegidas.items(), key=lambda x: x[0].nombre):
        total = totales[country.id]
        partes.append(country.nombre.upper() + (f" ({len(cs)} de {total})" if len(cs) < total else ""))
    return ", ".join(partes)


# ==========================================
# HERRAMIENTA DE AUMENTOS GLOBALES
# ==========================================
def _con_mismo_aumento(casas, tipo, valor, mes_desde, anio_desde):
    """Casas que ya tienen este aumento exacto desde ese mes: repetirlo lo cobraría dos veces."""
    texto = f"{valor}%" if tipo == "porcentaje" else f"${format_money(valor)}"
    filas = db.session.query(HistorialAumentoDetalle.casa_id).join(
        HistorialAumento, HistorialAumento.id == HistorialAumentoDetalle.aumento_id
    ).filter(
        HistorialAumento.mes_desde == mes_desde, HistorialAumento.anio_desde == anio_desde,
        HistorialAumento.descripcion.contains(f"({texto})", autoescape=True),
        HistorialAumentoDetalle.casa_id.in_([c.id for c in casas]),
    ).all()
    ids = {x.casa_id for x in filas}
    return [c for c in casas if c.id in ids]


def _datos_aumento(tipo, campo):
    if tipo not in ("porcentaje", "fijo"):
        raise precios.ErrorPrecio("Elegí si el aumento es por porcentaje o por monto fijo.")
    valor = precios.leer_monto(request.form.get(campo))
    if not valor:
        raise precios.ErrorPrecio("El aumento tiene que ser un número mayor a 0.")
    if tipo == "porcentaje" and valor > 300:
        raise precios.ErrorPrecio(f"{valor:g}% es demasiado. ¿Quisiste elegir monto fijo?")
    hoy = datetime.now()
    mes = request.form.get("mes_desde", hoy.month, type=int)
    anio = request.form.get("anio_desde", hoy.year, type=int)
    precios.validar_mes(mes, anio)
    return valor, mes, anio


def _aplicar_aumento(casas, tipo, valor, mes, anio):
    """Aumenta sobre el precio que rige ese mes. Devuelve el detalle de cada casa, para poder revertirlo."""
    detalles = []
    for casa in casas:
        viejo = precios.en(casa, mes, anio)
        if viejo <= 0:
            continue
        nuevo = aplicar_redondeo(viejo * (1 + valor / 100) if tipo == "porcentaje" else viejo + valor)
        precios.cambiar(casa, nuevo, mes, anio)
        detalles.append(HistorialAumentoDetalle.de_casa(casa, viejo, nuevo))
    return detalles


def _anotar_txt(detalles, mes):
    for d in detalles:
        viejo, nuevo = float(d.precio_viejo), float(d.precio_nuevo)
        log_aumento_txt(d.casa_nombre, viejo, nuevo - viejo, nuevo, mes)


def _lista_corta(casas):
    nombres = [c.nombre_formateado() for c in casas[:4]]
    return ", ".join(nombres) + (f" y {len(casas) - 4} más" if len(casas) > 4 else "")


@casa_bp.route("/aumento", methods=["GET", "POST"])
@login_required
@admin_required 
@cobros.en_fila
def herramienta_aumento():
    if request.method == "POST":
        tipo = request.form.get("tipo")
        country_id = request.form.get("country_id")
        try:
            valor, mes_desde, anio_desde = _datos_aumento(tipo, "valor")
        except precios.ErrorPrecio as e:
            flash(str(e), "error")
            return redirect(url_for("casas.herramienta_aumento"))

        if country_id == "personalizado":
            casa_ids = request.form.getlist("casa_ids", type=int)
            if not casa_ids:
                flash("Seleccioná al menos una casa.", "error")
                return redirect(url_for("casas.herramienta_aumento"))
            casas_afectadas = Casa.query.filter(Casa.id.in_(casa_ids), Casa.activo == True).all()
        else:
            query = Casa.query.filter_by(activo=True)
            if country_id:
                query = query.filter_by(country_id=country_id)
            casas_afectadas = query.all()
        repetidas = _con_mismo_aumento(casas_afectadas, tipo, valor, mes_desde, anio_desde)
        if repetidas:
            flash(f"No se aplicó nada: {_lista_corta(repetidas)} ya tiene ese mismo aumento desde {mes_desde}/{anio_desde}. "
                  "Revertilo de la lista o sacá esas casas.", "error")
            return redirect(url_for("casas.herramienta_aumento"))

        try:
            detalles = _aplicar_aumento(casas_afectadas, tipo, valor, mes_desde, anio_desde)
        except precios.ErrorPrecio as e:
            db.session.rollback()  # todo o nada
            flash(f"No se aplicó nada: {e}", "error")
            return redirect(url_for("casas.herramienta_aumento"))
        count = len(detalles)

        # --- REGISTRO DEL AUMENTO ---
        if count > 0:
            target = "TODOS LOS CLIENTES"
            if country_id == "personalizado":
                target = _resumen_seleccion(casas_afectadas)
            elif country_id:
                c_obj = Country.query.get(country_id)
                if c_obj: target = f"COUNTRY {c_obj.nombre.upper()}"

            if tipo == "porcentaje":
                texto_valor = f"{valor}%"
            else:
                texto_valor = f"${format_money(valor)}"
            desc = f"Aumento Global ({texto_valor}) a {target}"
            if len(desc) > 255:
                desc = desc[:254] + "…"

            log = HistorialAumento(fecha=datetime.now(), descripcion=desc, casas_afectadas=count, mes_desde=mes_desde, anio_desde=anio_desde, detalles=detalles)
            db.session.add(log)

            # --- AUDITORÍA: un resumen por operación ---
            registrar_auditoria(
                current_user.username,
                'AUMENTO',
                f"{texto_valor} | {count} casas | {target} | desde {mes_desde}/{anio_desde}"
            )

            db.session.commit()
            _anotar_txt(detalles, mes_desde)

            flash(f"✅ Precios actualizados en {count} propiedades a partir de {mes_desde}/{anio_desde}.", "success")
            if country_id == "personalizado":
                return redirect(url_for("casas.detalle_aumento", id=log.id))
        else:
            flash("⚠️ No se encontraron propiedades con abono mayor a $0 para aumentar.", "warning")
            
        return redirect(url_for("casas.listar_casas"))

    ultimos_aumentos = HistorialAumento.query.order_by(HistorialAumento.fecha.desc()).limit(15).all()
    zonas = {}
    for casa in sorted(Casa.query.filter_by(activo=True).options(joinedload(Casa.country), joinedload(Casa.barrio)).all(), key=natural_sort_key):
        barrio = casa.barrio.nombre if casa.barrio else ''
        zonas.setdefault(casa.country.nombre, {}).setdefault(barrio, []).append(casa)
    zonas = sorted(zonas.items(), key=lambda z: z[0].lower())

    return render_template("casas/aumento.html", ultimos_aumentos=ultimos_aumentos, zonas=zonas)

# ==========================================
# DETALLE DE UN AUMENTO
# ==========================================
@casa_bp.route("/aumento/<int:id>")
@login_required
@admin_required
def detalle_aumento(id):
    aumento = HistorialAumento.query.get_or_404(id)
    detalles = sorted(aumento.detalles, key=lambda d: [
        int(p) if p.isdigit() else p.lower() for p in re.split(r"(\d+)", d.casa_nombre)
    ])
    return render_template("casas/aumento_detalle.html", aumento=aumento, detalles=detalles)

# ==========================================
# REVERTIR UNO O VARIOS AUMENTOS ELEGIDOS
# ==========================================
@casa_bp.route("/aumento/revertir", methods=["POST"])
@login_required
@admin_required
@cobros.en_fila
def revertir_aumentos():
    ids = request.form.getlist("aumento_ids", type=int)
    # Del más nuevo al más viejo, para desarmarlos en orden inverso
    aumentos = HistorialAumento.query.filter(HistorialAumento.id.in_(ids)).order_by(HistorialAumento.id.desc()).all()
    if not aumentos:
        flash("Marcá al menos un aumento para revertir.", "warning")
        return redirect(url_for("casas.herramienta_aumento"))

    casas_tocadas = set()
    error = None
    for aumento in aumentos:
        if not aumento.detalles or not aumento.mes_desde:
            error = f"'{aumento.descripcion}' no se puede revertir porque no tiene detalle."
            break
        for d in aumento.detalles:
            casa = db.session.get(Casa, d.casa_id)
            viejo, nuevo = float(d.precio_viejo), float(d.precio_nuevo)
            if casa is None:
                error = f"{d.casa_nombre} ya no existe."
                break
            if (precios.posterior(casa, aumento.mes_desde, aumento.anio_desde)
                    or abs(precios.en(casa, aumento.mes_desde, aumento.anio_desde) - nuevo) >= 0.01):
                error = (f"El precio de {d.casa_nombre} cambió después de '{aumento.descripcion}'. "
                         "Incluí también los cambios posteriores.")
                break
            try:
                precios.cambiar(casa, viejo, aumento.mes_desde, aumento.anio_desde, con_parciales=True)
            except precios.ErrorPrecio as e:
                error = str(e)
                break
            casas_tocadas.add(casa.id)
        if error:
            break

    if error:
        db.session.rollback()  # todo o nada
        flash(f"No se revirtió nada. {error}", "error")
        return redirect(url_for("casas.herramienta_aumento"))

    resumen = " / ".join(f"{a.descripcion} ({a.fecha.strftime('%d/%m/%Y %H:%M')})" for a in aumentos)
    for aumento in aumentos:
        db.session.delete(aumento)
    registrar_auditoria(current_user.username, "DESHACER_AUMENTO",
                        f"Revertidos {len(aumentos)} aumentos en {len(casas_tocadas)} casas: {resumen}")
    db.session.commit()
    flash(f"Se revirtieron {len(aumentos)} aumentos en {len(casas_tocadas)} casas.", "success")
    return redirect(url_for("casas.herramienta_aumento"))

# ==========================================
# EDITAR CLIENTE
# ==========================================
def _cobrar_meses_cerrados(casa):
    """Crea los cobros de una casa cuya fecha de alta cae en meses ya cerrados: el del alta, el siguiente (ahí va el
    proporcional si arrancó del 15 en adelante) y el actual."""
    from app.models.cierre_mes import CierreMes
    hoy = datetime.now()
    alta = (casa.fecha_creacion.month, casa.fecha_creacion.year)
    for mes, anio in dict.fromkeys((alta, fact.mes_siguiente(*alta), (hoy.month, hoy.year))):
        if (anio, mes) < alta[::-1] or fact.historial(casa, mes, anio):
            continue
        if CierreMes.query.filter_by(mes=mes, anio=anio).first():
            monto, prop = fact.monto_a_facturar(casa, mes, anio)
            casa.historial_abonos.append(AbonoHistorico(mes=mes, anio=anio, monto=monto, proporcional_anterior=prop,
                                                        pagado=False, monto_pagado=0))


def _meses_precio():
    hoy = datetime.now()
    sm, sa = fact.mes_siguiente(hoy.month, hoy.year)
    return f"{nombre_mes(hoy.month, largo=True)} {hoy.year}", f"{nombre_mes(sm, largo=True)} {sa}"


@casa_bp.route("/edit/<int:id>", methods=["GET", "POST"])
@login_required
@admin_required 
@cobros.en_fila
def editar_casa(id):
    casa = Casa.query.get_or_404(id)

    if request.method == "POST":
        # --- LOGICA DEL S/N ---
        sin_numero = request.form.get("sin_numero")
        if sin_numero:
            numero = "S/N"
        else:
            numero = request.form.get("numero", "").strip()
            
        nombre_cliente = nombre_propio(request.form.get("nombre_cliente", "").strip())
        telefono = request.form.get("telefono", "").strip()
        email = request.form.get("email", "").strip()
        fecha_creacion_str = request.form.get("fecha_creacion", "").strip()
        try:
            nueva_fecha_creacion = datetime.strptime(fecha_creacion_str, '%Y-%m-%d') if fecha_creacion_str else casa.fecha_creacion
        except ValueError:
            nueva_fecha_creacion = casa.fecha_creacion

        country_id = request.form.get("country_id")
        barrio_id = request.form.get("barrio_id") or None
        nuevo_precio = precios.leer_monto(request.form.get("precio_base"))
        if nuevo_precio is None:
            flash("El abono mensual no es un número válido.", "error")
            return redirect(url_for("casas.editar_casa", id=id))

        if not numero or not country_id or not telefono or nuevo_precio < 0:
            flash("Datos inválidos. Asegurate de completar el Teléfono y el Número.", "error")
            return redirect(url_for("casas.editar_casa", id=id))

        country, barrio, error_ubicacion = _country_y_barrio(country_id, barrio_id, casa)
        if error_ubicacion:
            flash(error_ubicacion, "error")
            return redirect(url_for("casas.editar_casa", id=id))

        error_lote = _validar_lote_greenville(country, numero)
        if error_lote:
            flash(error_lote, "error")
            return redirect(url_for("casas.editar_casa", id=id))

        query = Casa.query.filter(Casa.id != id, Casa.eliminada.is_(False)).filter_by(numero=numero, country_id=country_id)
        if barrio_id:
            query = query.filter_by(barrio_id=barrio_id)
        else:
            query = query.filter_by(barrio_id=None)
            
        if query.first():
            flash("Ya existe otra casa con esa dirección.", "error")
            return redirect(url_for("casas.editar_casa", id=id))

        precio_actual_db = float(casa.precio_base) if casa.precio_base else 0.0
        ubicacion_anterior = casa.nombre_formateado()
        ubicacion_cambio = (
            casa.numero != numero
            or casa.country_id != country.id
            or casa.barrio_id != (barrio.id if barrio else None)
        )

        ahora = datetime.now()
        mes_desde, anio_desde = ahora.month, ahora.year
        if request.form.get("precio_desde") == "siguiente":
            mes_desde, anio_desde = fact.mes_siguiente(mes_desde, anio_desde)
        cambio_precio = abs(precio_actual_db - nuevo_precio) > 0.01

        casa.numero = numero
        casa.country = country
        casa.barrio = barrio
        casa.nombre_cliente = nombre_cliente
        casa.telefono = telefono
        casa.email = email if email else None
        cambio_alta = (casa.fecha_creacion.date() if casa.fecha_creacion else None) != (
            nueva_fecha_creacion.date() if nueva_fecha_creacion else None)
        dias_edit = request.form.getlist("dia_visita")
        casa.dia_visita = ','.join(sorted(dias_edit, key=int)) if dias_edit else None
        if cambio_alta and not casa.activo:
            db.session.rollback()
            flash("No se guardó nada: está dada de baja. Restaurala primero para cambiar la fecha de alta.", "error")
            return redirect(url_for("casas.editar_casa", id=id))
        if cambio_alta and nueva_fecha_creacion:
            corte = (nueva_fecha_creacion.year, nueva_fecha_creacion.month)
            fa = casa.fecha_creacion
            hasta = max(corte, (fa.year, fa.month) if fa else corte)
            hasta = fact.mes_siguiente(hasta[1], hasta[0])[::-1]  # el proporcional puede haberse cobrado el mes siguiente
            pago = next((h for h in fact.en_orden(casa) if (h.anio, h.mes) <= hasta and float(h.monto_pagado or 0) > 0.01), None)
            venta = next((v.fecha for v in casa.visitas if (v.fecha.year, v.fecha.month) < corte and (v.productos or v.servicios or v.promo)), None)
            if pago or venta:
                texto = (f"cambiar la fecha de alta cambia lo cobrado en {nombre_mes(pago.mes)} {pago.anio}, que ya tiene un pago. Deshacelo primero."
                         if pago else f"hay productos cargados en {nombre_mes(venta.month)} {venta.year}, antes de esa fecha de alta.")
                db.session.rollback()
                flash(f"No se guardó nada: {texto}", "error")
                return redirect(url_for("casas.editar_casa", id=id))
        if cambio_alta:
            casa.fecha_creacion = nueva_fecha_creacion
            casa.dia_visita_alta = casa.dia_visita or ''
        casa.no_usa_producto = "no_usa_producto" in request.form
        casa.notas_empleado = request.form.get("notas_empleado", "").strip() or None

        if cambio_alta:
            precios.recalcular_impagos(casa, 1, 2000, con_parciales=True)
            if casa.activo and casa.fecha_creacion:
                _cobrar_meses_cerrados(casa)
        if cambio_precio:
            try:
                precios.cambiar(casa, nuevo_precio, mes_desde, anio_desde, con_parciales=True)
            except precios.ErrorPrecio as e:
                db.session.rollback()
                flash(f"No se guardó nada. {e}", "error")
                return redirect(url_for("casas.editar_casa", id=id))
            texto = f"{casa.nombre_formateado()} — ${format_money(precio_actual_db)} → ${format_money(nuevo_precio)}"
            registrar_auditoria(current_user.username, 'CAMBIO_PRECIO', f"{texto} (desde {mes_desde}/{anio_desde})")
            db.session.add(HistorialAumento(
                fecha=ahora, casas_afectadas=1, mes_desde=mes_desde, anio_desde=anio_desde,
                descripcion=f"Cambio de precio: {texto}"[:255],
                detalles=[HistorialAumentoDetalle.de_casa(casa, precio_actual_db, nuevo_precio)]))

        if ubicacion_cambio:
            registrar_auditoria(
                current_user.username,
                "CAMBIO_UBICACION_CLIENTE",
                f"Casa ID {casa.id}: {ubicacion_anterior} → {casa.nombre_formateado()}",
            )

        db.session.commit()
        flash("Cliente actualizado.", "success")
        return redirect(url_for("casas.listar_casas"))

    countries = Country.query.filter(db.or_(Country.activo.is_(True), Country.id == casa.country_id)).order_by(Country.nombre).all()
    barrios = Barrio.query.filter(Barrio.country_id == casa.country_id, db.or_(Barrio.activo.is_(True), Barrio.id == casa.barrio_id)).order_by(Barrio.nombre).all()
    nombres_barrios = {
        barrio.id: (
            codigo_barrio_greenville(barrio.nombre) or barrio.nombre
            if es_greenville(casa.country.nombre)
            else barrio.nombre
        )
        for barrio in barrios
    }

    return render_template(
        "casas/edit.html",
        meses_precio=_meses_precio(), programado=precios.programado(casa),
        guias=[g.como_dict() for g in CasaGuia.query.filter_by(casa_id=casa.id).order_by(CasaGuia.id)],
        casa=casa,
        countries=countries,
        barrios=barrios,
        nombres_barrios=nombres_barrios,
    )

# ==========================================
# CREAR (CON CARGA MÚLTIPLE)
# ==========================================
@casa_bp.route("/create", methods=["GET", "POST"])
@login_required
@admin_required 
@cobros.en_fila
def crear_casa():
    if request.method == "POST":
        # --- LOGICA DEL S/N ---
        sin_numero = request.form.get("sin_numero")
        if sin_numero:
            numeros_input = "S/N"
        else:
            numeros_input = request.form.get("numero", "").strip()
            
        precio_base = request.form.get("precio_base", "").strip()
        country_id = request.form.get("country_id")
        barrio_id = request.form.get("barrio_id") or None
        nombre_cliente = nombre_propio(request.form.get("nombre_cliente", "").strip())
        telefono = request.form.get("telefono", "").strip()
        email = request.form.get("email", "").strip()
        notas_empleado = request.form.get("notas_empleado", "").strip()[:1000] or None
        fecha_creacion_str = request.form.get("fecha_creacion", "").strip()
        try:
            fecha_creacion_obj = datetime.strptime(fecha_creacion_str, '%Y-%m-%d') if fecha_creacion_str else datetime.now()
        except ValueError:
            fecha_creacion_obj = datetime.now()
        dias_sel = request.form.getlist("dia_visita")
        dia_visita = ','.join(sorted(dias_sel, key=int)) if dias_sel else None

        if not numeros_input or not precio_base or not country_id or not telefono:
            flash("Faltan datos obligatorios (incluyendo el Teléfono).", "error")
            return redirect(url_for("casas.crear_casa"))
        precio_base = precios.leer_monto(precio_base)
        if precio_base is None:
            flash("El abono mensual no es un número válido.", "error")
            return redirect(url_for("casas.crear_casa"))

        country, barrio, error_ubicacion = _country_y_barrio(country_id, barrio_id)
        if error_ubicacion:
            flash(error_ubicacion, "error")
            return redirect(url_for("casas.crear_casa"))

        numeros_lista = [n.strip() for n in numeros_input.split(",") if n.strip()]

        for numero in numeros_lista:
            error_lote = _validar_lote_greenville(country, numero)
            if error_lote:
                flash(error_lote, "error")
                return redirect(url_for("casas.crear_casa"))

        def _misma_ubicacion(num):
            q = Casa.query.filter_by(numero=num, country_id=country.id)
            return q.filter_by(barrio_id=barrio.id) if barrio else q.filter_by(barrio_id=None)

        decision = request.form.get("decision_eliminadas")
        eliminadas = [c for n in numeros_lista for c in _misma_ubicacion(n).filter_by(eliminada=False, activo=False).all()]
        if eliminadas and decision not in ("restaurar", "nueva"):
            return render_template(
                "casas/confirmar_eliminadas.html",
                eliminadas=eliminadas,
                campos=list(request.form.items(multi=True)),
            )

        restauradas = []
        if decision == "restaurar":
            for c in eliminadas:
                precios.reiniciar(c, precio_base)
                c.telefono = telefono
                if nombre_cliente:
                    c.nombre_cliente = nombre_cliente
                if email:
                    c.email = email
                c.no_usa_producto = "no_usa_producto" in request.form
                if notas_empleado:
                    c.notas_empleado = notas_empleado
                _reactivar(c, dias_sel)
                restauradas.append(c.numero)
            db.session.flush()
        elif decision == "nueva":
            for c in eliminadas:
                c.eliminada = True
                registrar_auditoria(current_user.username, 'ARCHIVAR_CLIENTE', f"{c.nombre_formateado()} (se cargó de nuevo desde cero)")
            db.session.flush()

        creados = 0
        omitidos = 0
        casas_creadas = []
        
        for num in numeros_lista:
            if num in restauradas:
                continue
            if _misma_ubicacion(num).filter_by(eliminada=False).first():
                omitidos += 1
                continue

            nueva_casa = Casa(
                numero=num,
                precio_base=precio_base,
                country_id=country.id,
                barrio_id=barrio.id if barrio else None,
                nombre_cliente=nombre_cliente,
                telefono=telefono,
                email=email if email else None,
                fecha_creacion=fecha_creacion_obj,
                dia_visita=dia_visita,
                dia_visita_alta=dia_visita or '',
                no_usa_producto="no_usa_producto" in request.form,
                notas_empleado=notas_empleado,
            )
            db.session.add(nueva_casa)
            casas_creadas.append(nueva_casa)
            creados += 1

        db.session.flush()

        for nueva_casa in casas_creadas:
            _cobrar_meses_cerrados(nueva_casa)

        from app.services import guia as guia_svc
        con_guia = casas_creadas + (eliminadas if decision == "restaurar" else [])
        copiados, usados, sin_archivo = [], [], 0
        try:
            if con_guia:
                copiados, usados, sin_archivo = guia_svc.asignar(con_guia, request.form.getlist("guia"), current_user.username)
            db.session.commit()
        except Exception:
            db.session.rollback()
            guia_svc.borrar_archivos(copiados)
            raise
        guia_svc.borrar_archivos(usados)
        if sin_archivo:
            flash("Algunos archivos de la guía no se guardaron. Cargalos de nuevo desde Editar.", "warning")

        # --- AUDITORÍA ---
        if creados > 0:
            nombres_creados = ", ".join(c.nombre_formateado() for c in casas_creadas[:5])
            if creados > 5:
                nombres_creados += f" y {creados - 5} más"
            registrar_auditoria(
                current_user.username,
                'CREAR_CLIENTE',
                nombres_creados + (f" — {nombre_cliente}" if nombre_cliente else "")
            )
            db.session.commit()

        if creados > 0 and omitidos == 0:
            flash(f"✅ Se crearon {creados} clientes correctamente.", "success")
        elif creados > 0 and omitidos > 0:
            flash(f"⚠️ Se crearon {creados} clientes. {omitidos} se omitieron porque ya existían.", "warning")
        elif creados == 0 and omitidos > 0:
            flash(f"❌ No se creó ningún cliente. Los {omitidos} ingresados ya existían.", "error")

        if restauradas:
            db.session.commit()
            flash(f"♻️ Restaurado con su historial: {', '.join(restauradas)}.", "success")

        return redirect(url_for("casas.listar_casas"))

    countries = Country.query.filter_by(activo=True).order_by(Country.nombre).all()
    barrios = Barrio.query.filter_by(activo=True).order_by(Barrio.nombre).all()
    return render_template("casas/create.html", countries=countries, barrios=barrios)

# ==========================================
# EXTRAS MANUALES
# ==========================================
@casa_bp.route("/perfil/<int:id>/agregar_extra", methods=["POST"])
@login_required
@cobros.en_fila
def agregar_extra(id):
    casa = Casa.query.get_or_404(id)
    product_id = request.form.get("product_id")
    cantidad = cobros.monto_valido(request.form.get("cantidad"))
    mes = int(request.form.get("mes"))
    anio = int(request.form.get("anio"))

    motivo = "La cantidad tiene que ser mayor a cero." if cantidad is None else cobros.bloqueo_extra(casa, mes, anio)
    if motivo:
        flash(f"❌ {motivo}", "error")
        return redirect(url_for('casas.perfil', id=casa.id, _anchor='extras'))

    if product_id:
        producto = Product.query.get(product_id)
        
        ultimo_dia = calendar.monthrange(anio, mes)[1]
        fecha_fantasma = datetime(anio, mes, ultimo_dia, 12, 0, 0)

        nueva_visita = Visit(
            casa_id=casa.id,
            usuario_id=current_user.id,
            fecha=fecha_fantasma,
            observaciones="[EXTRA_MANUAL]"
        )
        db.session.add(nueva_visita)
        db.session.flush()

        nuevo_vp = VisitProduct(
            visit_id=nueva_visita.id,
            product_id=producto.id,
            cantidad=float(cantidad),
            precio_unitario=producto.precio
        )
        db.session.add(nuevo_vp)

        mover_stock(producto.id, -float(cantidad), 'visita', current_user.username, visit_id=nueva_visita.id, motivo='extra manual')

        hist = AbonoHistorico.query.filter_by(casa_id=casa.id, mes=mes, anio=anio).first()
        if hist and cobros.es_auto(hist):
            cobros.desmarcar_auto(hist)
        db.session.flush()
        db.session.expire(casa, ['visitas'])
        fact.completar_de_baja(casa)
        registrar_auditoria(current_user.username, 'CARGAR_EXTRA', f"{casa.nombre_formateado()} — {nombre_mes(mes)} {anio}: {producto.nombre} x {cantidad:g}")

        db.session.commit()
        flash("Producto extra cargado exitosamente.", "success")
        
    return redirect(url_for('casas.perfil', id=casa.id, _anchor='extras'))

@casa_bp.route("/eliminar_extra/<int:visit_id>", methods=["POST"])
@login_required
@admin_required
@cobros.en_fila
def eliminar_extra(visit_id):
    visita = Visit.query.get_or_404(visit_id)
    casa_id = visita.casa_id
    if visita.observaciones == "[EXTRA_MANUAL]":
        motivo = cobros.bloqueo_extra(visita.casa, visita.fecha.month, visita.fecha.year)
        if motivo:
            flash(f"❌ {motivo}", "error")
            return redirect(url_for('casas.perfil', id=casa_id, _anchor='extras'))
        for vp in visita.productos:
            mover_stock(vp.product_id, float(vp.cantidad), 'ajuste', current_user.username, motivo='extra eliminado')

        registrar_auditoria(current_user.username, 'ELIMINAR_EXTRA', f"{visita.casa.nombre_formateado()} — {nombre_mes(visita.fecha.month)} {visita.fecha.year}: "
                            + ', '.join(f"{vp.product.nombre} x {vp.cantidad:g}" for vp in visita.productos))
        from app.models.movimiento_stock import MovimientoStock
        MovimientoStock.query.filter_by(visit_id=visita.id).update({'visit_id': None})
        VisitProduct.query.filter_by(visit_id=visita.id).delete()
        db.session.delete(visita)
        db.session.commit()
        flash("Producto extra eliminado.", "info")
    return redirect(url_for('casas.perfil', id=casa_id, _anchor='extras'))

# ==========================================
# PERFIL DEL CLIENTE
# ==========================================
@casa_bp.route("/perfil/<int:id>")
@login_required
def perfil(id):
    casa = Casa.query.options(
        joinedload(Casa.country),
        joinedload(Casa.barrio),
        joinedload(Casa.grupo),
        selectinload(Casa.historial_abonos),
        selectinload(Casa.historial_pausas),
        selectinload(Casa.visitas).selectinload(Visit.productos).joinedload(VisitProduct.product),
        selectinload(Casa.visitas).joinedload(Visit.promo),
        selectinload(Casa.visitas).selectinload(Visit.servicios)
    ).get_or_404(id)

    visitas = sorted(casa.visitas, key=lambda v: v.fecha, reverse=True)
    visitas_mes = []
    for v in visitas:
        if v.observaciones == '[EXTRA_MANUAL]':
            continue
        if not visitas_mes or (visitas_mes[-1]['anio'], visitas_mes[-1]['mes']) != (v.fecha.year, v.fecha.month):
            visitas_mes.append({'anio': v.fecha.year, 'mes': v.fecha.month, 'items': [], 'total': 0.0})
        t = v.calcular_total()
        visitas_mes[-1]['items'].append((v, t))
        visitas_mes[-1]['total'] += t
    extras = [(v, vp) for v in visitas if v.observaciones == '[EXTRA_MANUAL]' for vp in v.productos]
    historial_asc = sorted(casa.historial_abonos, key=lambda h: (h.anio, h.mes))

    q_prod = Product.query.filter_by(activo=True)
    if current_user.username != 'root':
        q_prod = q_prod.filter(db.func.lower(Product.nombre) != 'deuda')
    _trim = db.func.trim(Product.nombre)
    _priority = case(
        (_trim.ilike('pastilla de cloro'), 0),
        (_trim.ilike('clarificador'), 1),
        (_trim.ilike('granulado lento'), 2),
        (_trim.ilike('granulado rapido'), 3),
        else_=4
    )
    productos = q_prod.order_by(_priority, Product.nombre).all()

    detalles_pagos = []
    saldo_acumulado = 0.0

    # Filtrar meses anteriores a la fecha de alta del cliente en el sistema
    if casa.fecha_creacion:
        _fc = casa.fecha_creacion
        historial_asc = [h for h in historial_asc if (h.anio, h.mes) >= (_fc.year, _fc.month)]

    _cfg_prop = fact.cfg_proporcional()
    for h in historial_asc if current_user.ve_montos() else []:
        _d = fact.desglose(casa, h.mes, h.anio, hist=h, cfg=_cfg_prop)
        total_mes = _d['total']
        gastos = {'abono': round(_d['total'] - _d['productos'] - _d['productos_ant'], 2), 'extras': _d['productos']}
        pagado_real = float(getattr(h, 'monto_pagado', 0) or 0)
        pausada = _d['pausado']


        saldo_anterior_iter = saldo_acumulado
        saldo_acumulado += total_mes
        saldo_acumulado -= pagado_real

        if getattr(h, 'pagado', False) and pagado_real == 0 and total_mes == 0 and saldo_acumulado > 0.01 and not pausada:
            pagado_simulado = saldo_acumulado
            saldo_acumulado = 0.0
            dinero_mostrado = pagado_simulado
        else:
            dinero_mostrado = pagado_real

        baja = getattr(h, 'cobrado_por', None) == 'BAJA'

        es_prop_diferido = _d['alta_diferida']
        prop_pend = fact.proporcional_diferido(casa, _d['fecha_alta']) if es_prop_diferido else 0.0


        detalles_pagos.append({
            "periodo": f"{nombre_mes(h.mes)} {h.anio}",
            "mes": h.mes,
            "anio": h.anio,
            "saldo_anterior": saldo_anterior_iter,
            "costo_mes": total_mes,
            "abono": gastos['abono'],
            "producto": gastos['extras'],
            "producto_anterior": _d['productos_ant'],
            "pagado": dinero_mostrado,
            "saldo": saldo_acumulado,
            "historial": h,
            "pausada": pausada,
            "baja": baja,
            "prop_pendiente": prop_pend,
            "es_prop_diferido": es_prop_diferido,
            "proporcional_anterior": float(getattr(h, 'proporcional_anterior', 0) or 0),
        })
        
    detalles_pagos.reverse()
    
    tiene_historial = _tiene_historial(casa)
    puede_borrar = casa.activo or not tiene_historial
    return render_template("casas/perfil.html", casa=casa, visitas=visitas, visitas_mes=visitas_mes, extras=extras, detalles_pagos=detalles_pagos, productos=productos, now=datetime.now(), DIAS_SEMANA=DIAS_SEMANA, puede_borrar=puede_borrar, tiene_historial=tiene_historial, pausa_vigente=_pausas_svc.vigente(casa), ultima_reanudada=_ultima_reanudada(casa), proporcional_a_cobrar=fact.proporcional_a_cobrar(casa), precio_programado=precios.programado(casa))

@casa_bp.route("/barrios/<int:country_id>")
@login_required
def barrios_por_country(country_id):
    barrios = Barrio.query.filter_by(country_id=country_id, activo=True).order_by(Barrio.nombre).all()
    country = Country.query.get(country_id)
    greenville = bool(country and es_greenville(country.nombre))
    return jsonify([
        {
            "id": barrio.id,
            "nombre": codigo_barrio_greenville(barrio.nombre) or barrio.nombre
            if greenville
            else barrio.nombre,
        }
        for barrio in barrios
    ])

def _dar_de_baja(casa):
    # Una pausa que ya empezó queda como está: si se cerrara hoy, los días de baja contarían como trabajados
    _pausas_svc.quitar_futura(casa)
    casa.activo = False
    casa.inactivado_por = current_user.username
    casa.fecha_inactivacion = datetime.now()
    casa.pausado = False
    db.session.flush()
    hoy = casa.fecha_inactivacion
    precios.recalcular_impagos(casa, hoy.month, hoy.year)
    h = fact.historial(casa, hoy.month, hoy.year)
    if h is not None and h.recalcular:
        debia = fact.monto_a_facturar(casa, hoy.month, hoy.year, h)[0]
        if abs(debia - float(h.monto or 0)) > 0.01:
            flash(f"{casa.nombre_formateado()}: {nombre_mes(hoy.month)} ya tiene pagos y no se tocó. Se cobró ${format_money(float(h.monto or 0))} "
                  f"y por lo trabajado serían ${format_money(debia)}. Para corregirlo, deshacé el pago.", "warning")
    registrar_auditoria(
        current_user.username,
        'INACTIVAR_CLIENTE',
        casa.nombre_formateado()
    )


def _reactivar(casa, dias_sel):
    previa = casa.fecha_reactivacion
    if previa and not any(v[0][:10] == previa.date().isoformat() for v in casa.vueltas or []):
        casa.vueltas = (casa.vueltas or []) + [[previa.isoformat(), casa.dia_visita or '']]
    if dias_sel:
        casa.dia_visita = ','.join(sorted(dias_sel, key=int))
    fecha_reac = datetime.now()
    fecha_inac = casa.fecha_inactivacion
    if fecha_inac and (fecha_inac.year, fecha_inac.month) == (fecha_reac.year, fecha_reac.month):
        # Volvió el mismo mes: cuenta como una pausa, así se cobra lo trabajado antes y después
        casa.activo = True
        casa.inactivado_por = None
        casa.fecha_inactivacion = None
        _pausas_svc.volver_de_baja(casa, fecha_inac.date(), fecha_reac.date(), current_user.username)
        precios.recalcular_impagos(casa, fecha_reac.month, fecha_reac.year)
    else:
        _pausas_svc.volver_de_baja(casa, None, fecha_reac.date())
        casa.fecha_reactivacion = fecha_reac
        casa.activo = True
        casa.inactivado_por = None
        casa.fecha_inactivacion = None
        casa.vueltas = (casa.vueltas or []) + [[fecha_reac.isoformat(), casa.dia_visita or '']]
        if fecha_inac:
            casa.bajas = (casa.bajas or []) + [[fecha_inac.date().isoformat(), fecha_reac.date().isoformat()]]
        precios.recalcular_impagos(casa, fecha_reac.month, fecha_reac.year)
        h = fact.historial(casa, fecha_reac.month, fecha_reac.year)
        if h is not None and h.recalcular:
            # Pagó productos estando de baja y volvió ese mes: lo que falta del servicio se suma
            fact.recalcular(casa, h)
            if fact.desglose(casa, h.mes, h.anio, hist=h)['total'] > float(h.monto_pagado or 0) + 0.01:
                h.pagado = False
                h.mensaje_enviado = False
    from app.models.cierre_mes import CierreMes
    # Crear registros BAJA para los meses inactivos
    if fecha_inac:
        m, y = fecha_inac.month, fecha_inac.year
        while (y, m) < (fecha_reac.year, fecha_reac.month):
            existe = AbonoHistorico.query.filter_by(casa_id=casa.id, mes=m, anio=y).first()
            if not existe:
                # El mes en que se fue se cobra al cerrarlo; si ya estaba cerrado sin registro, es de antes de esta regla
                trabajo = (y, m) == (fecha_inac.year, fecha_inac.month) and not CierreMes.query.filter_by(mes=m, anio=y).first()
                queda, prop = fact.monto_a_facturar(casa, m, y) if trabajo else (0.0, None)
                debe = queda > 0.01 or fact.productos_mes(casa, m, y, True)[0] > 0
                db.session.add(AbonoHistorico(
                    casa_id=casa.id, mes=m, anio=y,
                    monto=queda, proporcional_anterior=prop, monto_pagado=0.0, sin_servicio=not trabajo,
                    pagado=not debe, cobrado_por=None if debe else cobros.BAJA
                ))
            m += 1
            if m > 12:
                m = 1
                y += 1
    registrar_auditoria(
        current_user.username,
        'ACTIVAR_CLIENTE',
        casa.nombre_formateado()
    )

    mes_reac = fecha_reac.month
    anio_reac = fecha_reac.year
    if CierreMes.query.filter_by(mes=mes_reac, anio=anio_reac).first():
        ya_existe = AbonoHistorico.query.filter_by(
            casa_id=casa.id, mes=mes_reac, anio=anio_reac
        ).first()
        if not ya_existe:
            db.session.flush()
            db.session.expire(casa, ['historial_abonos'])
            monto_reac, prop_reac = fact.monto_a_facturar(casa, mes_reac, anio_reac)
            db.session.add(AbonoHistorico(
                casa_id=casa.id, mes=mes_reac, anio=anio_reac,
                monto=monto_reac, proporcional_anterior=prop_reac, pagado=False, monto_pagado=0,
            ))


@casa_bp.route("/toggle/<int:id>", methods=["POST"])
@login_required
@admin_required
@cobros.en_fila
def toggle_casa(id):
    casa = Casa.query.get_or_404(id)
    if casa.activo:
        _dar_de_baja(casa)
    else:
        if casa.eliminada:
            if _duplicada_viva(casa):
                flash(f"Ya existe otra casa {casa.nombre_formateado()} activa. No se puede restaurar esta.", "error")
                return redirect(_volver())
            if not casa.country.activo or (casa.barrio and not casa.barrio.activo):
                flash(f"Primero restaurá el country/barrio de {casa.nombre_formateado()}.", "error")
                return redirect(_volver())
            casa.eliminada = False
        _reactivar(casa, request.form.getlist("dia_visita"))
        flash(f"{casa.nombre_formateado()} restaurado con su historial.", "success")
    db.session.commit()
    return redirect(_volver())


def _volver():
    nxt = request.form.get("next") or ""
    return nxt if nxt.startswith("/") and not nxt.startswith("//") else url_for("casas.listar_casas")


def _duplicada_viva(casa):
    return Casa.query.filter(
        Casa.id != casa.id, Casa.eliminada.is_(False),
        Casa.numero == casa.numero, Casa.country_id == casa.country_id,
        Casa.barrio_id.is_(None) if casa.barrio_id is None else Casa.barrio_id == casa.barrio_id,
    ).first()

def _tiene_historial(casa):
    return bool(
        AbonoHistorico.query.filter_by(casa_id=casa.id).first()
        or Visit.query.filter_by(casa_id=casa.id).first()
    )


def _deuda_casa(casa):
    hoy = datetime.now()
    ms, as_ = fact.mes_siguiente(hoy.month, hoy.year)
    return float(fact.saldo_anterior(casa, ms, as_) or 0)


@casa_bp.route("/delete/<int:id>", methods=["POST"])
@login_required
@admin_required
@cobros.en_fila
def eliminar_casa(id):
    casa = Casa.query.get_or_404(id)
    nombre_casa = casa.nombre_formateado()
    if not _tiene_historial(casa):
        try:
            with db.session.begin_nested():
                db.session.delete(casa)
            registrar_auditoria(
                current_user.username,
                'ELIMINAR_CLIENTE',
                f"{nombre_casa} — sin historial, borrado definitivo. Precio base: ${format_money(float(casa.precio_base or 0))}"
            )
            db.session.commit()
            flash(f"{nombre_casa} eliminado.", "success")
            return redirect(url_for("casas.listar_casas"))
        except IntegrityError:
            casa = Casa.query.get_or_404(id)

    if not casa.activo:
        flash(f"{nombre_casa} ya estaba dado de baja.", "info")
        return redirect(_volver())

    deuda = _deuda_casa(casa)
    _dar_de_baja(casa)
    db.session.commit()
    msg = f"{nombre_casa} dado de baja. Su historial se conserva y se puede restaurar desde Dados de baja."
    if deuda >= 1:
        msg += f" Quedó con una deuda de ${format_money(deuda)}."
    flash(msg, "warning" if deuda >= 1 else "success")
    return redirect(_volver())

#==============================================================================================
# AUMENTO PERSONALIZADO (Individual)
#==============================================================================================
@casa_bp.route("/aumento-individual/<int:id>", methods=["POST"])
@login_required
@admin_required
@cobros.en_fila
def aumento_individual(id):
    casa = Casa.query.get_or_404(id)
    volver = redirect(request.referrer or url_for('casas.listar_casas'))
    tipo = request.form.get("tipo_aumento")
    try:
        valor, mes_desde, anio_desde = _datos_aumento(tipo, "valor_aumento")
        if _con_mismo_aumento([casa], tipo, valor, mes_desde, anio_desde):
            raise precios.ErrorPrecio(f"{casa.nombre_formateado()} ya tiene ese mismo aumento desde {mes_desde}/{anio_desde}. No se aplicó de nuevo.")
        detalles = _aplicar_aumento([casa], tipo, valor, mes_desde, anio_desde)
    except precios.ErrorPrecio as e:
        db.session.rollback()
        flash(str(e), "error")
        return volver
    if not detalles:
        flash("El cliente debe tener un abono mayor a $0 para aplicarle un aumento.", "warning")
        return volver

    viejo, nuevo = float(detalles[0].precio_viejo), float(detalles[0].precio_nuevo)
    texto_valor = f"{valor}%" if tipo == "porcentaje" else f"${format_money(valor)}"
    db.session.add(HistorialAumento(
        fecha=datetime.now(), descripcion=f"Aumento Indiv. ({texto_valor}) a {casa.nombre_formateado()}"[:255],
        casas_afectadas=1, mes_desde=mes_desde, anio_desde=anio_desde, detalles=detalles))
    registrar_auditoria(
        current_user.username,
        'AUMENTO',
        f"{casa.nombre_formateado()} — Antes: ${format_money(viejo)} → +${format_money(nuevo - viejo)} → Nuevo: ${format_money(nuevo)} (desde {mes_desde}/{anio_desde})"
    )
    db.session.commit()
    _anotar_txt(detalles, mes_desde)
    flash(f"Aumento aplicado correctamente a {casa.nombre_formateado()} a partir de {mes_desde}/{anio_desde}", "success")
    return volver


@casa_bp.route("/create_form", methods=["GET"])
@login_required
@admin_required
def form_crear_casa():
    return crear_casa()


def _ultima_reanudada(casa):
    from datetime import date
    ps = [p for p in _pausas_svc.pausas(casa) if p.hasta and p.hasta <= date.today()]
    if not ps:
        return None
    p = ps[-1]
    fr = casa.fecha_reactivacion
    return p if not fr or p.hasta >= fr.date() else None


@casa_bp.route("/<int:id>/pausa-preview")
@login_required
@admin_required
def pausa_preview(id):
    from app.services import pausas
    casa = Casa.query.get_or_404(id)
    modo = request.args.get("modo", "pausar")
    dv = request.args.getlist("dia_visita")
    if dv:
        casa.dia_visita = ",".join(sorted(dv, key=int))
    try:
        reanuda = pausas.fecha_form(request.args)
        excluir = None
        if modo == "pausar":
            desde = pausas.fecha_form(request.args, "desde")
            if not desde:
                return jsonify(ok=False, lineas=[])
            v = pausas.vigente(casa)
            if v:
                raise pausas.ErrorPausa(f"Ya está pausada desde el {v.desde.strftime('%d/%m/%Y')}.")
        else:
            ps = [p for p in pausas.pausas(casa) if p.hasta is not None] if modo == "corregir" else []
            excluir = ps[-1] if ps else pausas.vigente(casa)
            if not excluir:
                raise pausas.ErrorPausa("El cliente no está pausado.")
            desde = excluir.desde
            if not reanuda:
                return jsonify(ok=False, lineas=[])
        lineas = pausas.resumen(casa, desde, reanuda, excluir=excluir)
    except pausas.ErrorPausa as e:
        db.session.rollback()
        return jsonify(ok=False, error=str(e), lineas=[])
    db.session.rollback()
    return jsonify(ok=True, lineas=lineas)


def _volver_pausa(id):
    if request.form.get("_next") == "lista":
        return redirect(url_for("casas.listar_casas"))
    return redirect(url_for("casas.perfil", id=id))


@casa_bp.route("/<int:id>/pausar", methods=["POST"])
@login_required
@admin_required
@cobros.en_fila
def pausar_casa(id):
    from app.services import pausas
    from datetime import date
    casa = Casa.query.get_or_404(id)
    try:
        desde = pausas.fecha_form(request.form, "desde") or date.today()
        p = pausas.pausar(casa, desde, pausas.fecha_form(request.form), current_user.username)
    except pausas.ErrorPausa as e:
        db.session.rollback()
        flash(str(e), "danger")
        return _volver_pausa(id)
    registrar_auditoria(current_user.username, "PAUSAR",
                        f"{casa.nombre_formateado()} — desde {p.desde}" + (f", reanuda {p.hasta}" if p.hasta else ""))
    db.session.commit()
    flash("Servicio pausado.", "warning")
    return _volver_pausa(id)


@casa_bp.route("/<int:id>/reanudar", methods=["POST"])
@login_required
@admin_required
@cobros.en_fila
def reanudar_casa(id):
    from app.services import pausas
    from datetime import date
    casa = Casa.query.get_or_404(id)
    try:
        fecha = pausas.fecha_form(request.form) or date.today()
        p = pausas.reanudar(casa, fecha, request.form.getlist("dia_visita"))
    except pausas.ErrorPausa as e:
        db.session.rollback()
        flash(str(e), "danger")
        return _volver_pausa(id)
    registrar_auditoria(current_user.username, "REANUDAR",
                        f"{casa.nombre_formateado()} — reanuda {fecha.strftime('%d/%m/%Y')} (pausa desde {p.desde})")
    db.session.commit()
    flash("Servicio reanudado.", "success")
    return _volver_pausa(id)


@casa_bp.route("/<int:id>/deshacer-pausa", methods=["POST"])
@login_required
@admin_required
@cobros.en_fila
def deshacer_pausa(id):
    from app.services import pausas
    from datetime import date
    casa = Casa.query.get_or_404(id)
    solo_mes = request.form.get("tipo", "completa") == "este_mes"
    hoy = date.today()
    mes = request.form.get("mes", type=int) or hoy.month
    anio = request.form.get("anio", type=int) or hoy.year
    try:
        pausas.deshacer(casa, anio, mes, solo_este_mes=solo_mes)
    except pausas.ErrorPausa as e:
        db.session.rollback()
        flash(str(e), "danger")
        return redirect(request.referrer or url_for("casas.perfil", id=id))
    if solo_mes:
        registrar_auditoria(current_user.username, "DESHACER_PAUSA_MES", f"{casa.nombre_formateado()} — mes {mes}/{anio}")
        flash("Pausa deshecha para este mes.", "info")
    else:
        registrar_auditoria(current_user.username, "DESHACER_PAUSA_COMPLETA", f"{casa.nombre_formateado()} — mes {mes}/{anio}")
        flash("Pausa eliminada completamente.", "info")
    db.session.commit()
    return redirect(request.referrer or url_for("casas.perfil", id=id))


@casa_bp.route("/<int:id>/corregir-hasta-pausa", methods=["POST"])
@login_required
@root_required
@cobros.en_fila
def corregir_hasta_pausa(id):
    from app.services import pausas
    casa = Casa.query.get_or_404(id)
    try:
        fecha = pausas.fecha_form(request.form)
        if not fecha:
            raise pausas.ErrorPausa("Fecha inválida.")
        anterior, nueva = pausas.corregir_reanudacion(casa, fecha)
    except pausas.ErrorPausa as e:
        db.session.rollback()
        flash(str(e), "danger")
        return redirect(url_for("casas.perfil", id=id))
    registrar_auditoria(current_user.username, "CORREGIR_HASTA_PAUSA",
                        f"{casa.nombre_formateado()} — reanuda {anterior} → {nueva}")
    db.session.commit()
    flash(f"Reanudación corregida al {fecha.strftime('%d/%m/%Y')}.", "success")
    return redirect(url_for("casas.perfil", id=id))


@casa_bp.route("/<int:id>/eliminar-pausa/<int:pausa_id>", methods=["POST"])
@login_required
@root_required
@cobros.en_fila
def eliminar_pausa(id, pausa_id):
    from app.services import pausas
    casa = Casa.query.get_or_404(id)
    try:
        detalle = pausas.eliminar(casa, pausa_id)
    except pausas.ErrorPausa as e:
        db.session.rollback()
        flash(str(e), "warning")
        return redirect(url_for("casas.perfil", id=id))
    registrar_auditoria(current_user.username, "ELIMINAR_PAUSA", f"{casa.nombre_formateado()} — {detalle}")
    db.session.commit()
    flash(f"Pausa eliminada ({detalle}).", "success")
    return redirect(url_for("casas.perfil", id=id))

from flask import Blueprint, render_template, request, redirect, url_for, flash, jsonify, Response
import io
import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment
from flask_login import login_required, current_user
from app.decorators import admin_required, root_required
from app import db
from app.models import Casa, Country, Barrio
from app.models.visit import Visit
from app.models.visit_product import VisitProduct
from app.models.products import Product
from app.models.abono_historico import AbonoHistorico
from sqlalchemy.exc import IntegrityError
from sqlalchemy import or_, and_, case
from sqlalchemy.orm import joinedload, selectinload
from app.utils import nombre_mes, registrar_auditoria, mover_stock, natural_sort_key
from app.services import facturacion as fact
from app.greenville import (
    codigo_barrio_greenville,
    es_greenville,
    lote_tiene_sector,
    separar_sector_lote,
)
import re
import calendar
import string

DIAS_SEMANA = ['Lunes', 'Martes', 'Miércoles', 'Jueves', 'Viernes', 'Sábado', 'Domingo']

def _parse_dias(dia_visita_str):
    if not dia_visita_str:
        return []
    return [int(d) for d in dia_visita_str.split(',') if d.strip().isdigit()]

def _calcular_proporcional(fecha_alta, dia_visita_str, precio_base):
    return fact.calcular_proporcional(fecha_alta, dia_visita_str, precio_base)

from datetime import datetime
from app.models.casa import HistorialAumento
import os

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
    entero = int(round(valor))
    resto = entero % 1000
    if resto < 500:
        return float(entero - resto)       
    elif resto == 500:
        return float(entero)               
    else:
        return float(entero + (1000 - resto)) 

def asegurar_historial_pasado(casa, precio_viejo, mes_desde, anio_desde):
    from datetime import datetime
    limite_inferior = datetime(2026, 1, 1)

    fecha_inicio = max(casa.fecha_creacion or limite_inferior, limite_inferior)

    m_curr = fecha_inicio.month
    y_curr = fecha_inicio.year
    m_end = mes_desde - 1
    y_end = anio_desde
    if m_end == 0:
        m_end = 12
        y_end -= 1

    while (y_curr < y_end) or (y_curr == y_end and m_curr <= m_end):
        hist = AbonoHistorico.query.filter_by(casa_id=casa.id, mes=m_curr, anio=y_curr).first()
        if not hist:
            from app.routers.dashboard_router import _casa_pausada_en_mes
            monto = 0.0 if _casa_pausada_en_mes(casa, m_curr, y_curr) else precio_viejo
            nuevo_hist = AbonoHistorico(
                casa_id=casa.id,
                mes=m_curr,
                anio=y_curr,
                monto=monto,
                pagado=True,
                monto_pagado=monto,
                cobrado_por="SISTEMA (Historial Congelado)"
            )
            db.session.add(nuevo_hist)
        m_curr += 1
        if m_curr > 12:
            m_curr = 1
            y_curr += 1

def actualizar_historial_futuro(casa, nuevo_precio, mes_desde, anio_desde, precio_viejo=None):
    futuros = AbonoHistorico.query.filter(
        AbonoHistorico.casa_id == casa.id,
        or_(
            AbonoHistorico.anio > anio_desde,
            and_(AbonoHistorico.anio == anio_desde, AbonoHistorico.mes >= mes_desde)
        ),
        AbonoHistorico.pagado == False,
        AbonoHistorico.monto_pagado == 0  # No tocar meses con pagos ya registrados
    ).all()
    _fref = fact.fecha_alta(casa)
    for f in futuros:
        es_mes_alta = bool(_fref and _fref.month == f.mes and _fref.year == f.anio)
        if es_mes_alta and _fref.day > 14:
            f.monto = 0.0
            continue
        elif es_mes_alta and _fref.day <= 14:
            if precio_viejo and precio_viejo > 0:
                f.monto = round(float(f.monto) * nuevo_precio / precio_viejo, 2)
            else:
                f.monto = _calcular_proporcional(_fref, casa.dia_visita, nuevo_precio)
            continue

        prop_ant = float(f.proporcional_anterior or 0)
        if prop_ant > 0 and precio_viejo and precio_viejo > 0:
            new_prop = round(prop_ant * nuevo_precio / precio_viejo)
            extras = float(f.monto) - precio_viejo - prop_ant
            f.monto = nuevo_precio + new_prop + extras
            f.proporcional_anterior = new_prop
        else:
            f.monto = nuevo_precio

    if casa.proporcional_pendiente and precio_viejo and precio_viejo > 0:
        casa.proporcional_pendiente = round(float(casa.proporcional_pendiente) * nuevo_precio / precio_viejo, 2)

# ==========================================
# LISTADO
# ==========================================
@casa_bp.route("/", methods=["GET"])
@login_required
@admin_required
def listar_casas():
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

    headers = ["Dirección", "Cliente", "Teléfono", "Email", "Precio Base", "Estado"]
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


# ==========================================
# HERRAMIENTA DE AUMENTOS GLOBALES
# ==========================================
@casa_bp.route("/aumento", methods=["GET", "POST"])
@login_required
@admin_required 
def herramienta_aumento():
    if request.method == "POST":
        tipo = request.form.get("tipo")
        country_id = request.form.get("country_id")
        mes_desde = int(request.form.get("mes_desde", datetime.now().month))
        anio_desde = int(request.form.get("anio_desde", datetime.now().year))
        
        try:
            valor = float(request.form.get("valor", 0).replace(',', '.'))
        except ValueError:
            flash("El valor ingresado no es válido.", "error")
            return redirect(url_for("casas.herramienta_aumento"))

        if valor <= 0:
            flash("El aumento debe ser mayor a 0.", "error")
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
        count = 0

        db.session.query(Casa).update({Casa.precio_anterior: None})

        for casa in casas_afectadas:
            precio_actual = float(casa.precio_base) if casa.precio_base else 0.0
            if precio_actual > 0:
                casa.precio_anterior = precio_actual
                if tipo == "porcentaje":
                    nuevo_bruto = precio_actual * (1 + (valor / 100))
                else:
                    nuevo_bruto = precio_actual + valor
                
                nuevo_precio = aplicar_redondeo(nuevo_bruto)
                casa.precio_base = nuevo_precio
                
                asegurar_historial_pasado(casa, precio_actual, mes_desde, anio_desde)
                actualizar_historial_futuro(casa, nuevo_precio, mes_desde, anio_desde, precio_viejo=precio_actual)
                count += 1

                # --- GUARDAR EN EL TXT DE AUDITORÍA ---
                diferencia = nuevo_precio - precio_actual
                log_aumento_txt(casa.nombre_formateado(), precio_actual, diferencia, nuevo_precio, mes_desde)

        db.session.commit()

        # --- REGISTRO DEL AUMENTO ---
        if count > 0:
            target = "TODOS LOS CLIENTES"
            if country_id == "personalizado":
                target = "SELECCIÓN PERSONALIZADA"
            elif country_id:
                c_obj = Country.query.get(country_id)
                if c_obj: target = f"COUNTRY {c_obj.nombre.upper()}"

            if tipo == "porcentaje":
                texto_valor = f"{valor}%"
            else:
                texto_valor = f"${format_money(valor)}"
            desc = f"Aumento Global ({texto_valor}) a {target}"

            log = HistorialAumento(fecha=datetime.now(), descripcion=desc, casas_afectadas=count, mes_desde=mes_desde, anio_desde=anio_desde)
            db.session.add(log)

            # --- AUDITORÍA: un resumen por operación ---
            registrar_auditoria(
                current_user.username,
                'AUMENTO',
                f"{texto_valor} | {count} casas | {target} | desde {mes_desde}/{anio_desde}"
            )

            db.session.commit()

            flash(f"✅ Precios actualizados en {count} propiedades a partir de {mes_desde}/{anio_desde}.", "success")
        else:
            flash("⚠️ No se encontraron propiedades con abono mayor a $0 para aumentar.", "warning")
            
        return redirect(url_for("casas.listar_casas"))

    countries = Country.query.filter_by(activo=True).order_by(Country.nombre).all()
    hay_backup = Casa.query.filter(Casa.precio_anterior.isnot(None), Casa.precio_anterior > 0).first() is not None
    ultimos_aumentos = HistorialAumento.query.order_by(HistorialAumento.fecha.desc()).limit(15).all()
    casas = sorted(Casa.query.filter_by(activo=True).all(), key=natural_sort_key)

    return render_template("casas/aumento.html", countries=countries, hay_backup=hay_backup, ultimos_aumentos=ultimos_aumentos, casas=casas)

# ==========================================
# DESHACER EL ÚLTIMO AUMENTO
# ==========================================
@casa_bp.route("/deshacer_aumento")
@login_required
@admin_required
def deshacer_aumento():
    casas_modificadas = Casa.query.filter(Casa.precio_anterior.isnot(None), Casa.precio_anterior > 0).all()
    
    if not casas_modificadas:
        flash("No hay cambios recientes válidos para deshacer.", "warning")
        return redirect(url_for("casas.listar_casas"))
    
    count = 0
    for casa in casas_modificadas:
        precio_malo = float(casa.precio_base)
        precio_bueno = float(casa.precio_anterior)
        
        historiales = AbonoHistorico.query.filter_by(casa_id=casa.id, pagado=False).all()
        for h in historiales:
            if float(h.monto) == precio_malo:
                h.monto = precio_bueno
        
        casa.precio_base = precio_bueno
        casa.precio_anterior = None 
        count += 1
        
    db.session.commit()
    
    # --- REGISTRO DEL DESHACER ---
    if count > 0:
        desc = "Reversión (Deshacer) del último aumento"
        log = HistorialAumento(fecha=datetime.now(), descripcion=desc, casas_afectadas=count)
        db.session.add(log)

        # --- AUDITORÍA ---
        registrar_auditoria(
            current_user.username,
            'DESHACER_AUMENTO',
            f"Se revirtió el último aumento en {count} propiedades"
        )

        db.session.commit()

    flash(f"⏪ Se restauraron los abonos originales en {count} propiedades.", "info")
    return redirect(url_for("casas.listar_casas"))

# ==========================================
# EDITAR CLIENTE
# ==========================================
@casa_bp.route("/edit/<int:id>", methods=["GET", "POST"])
@login_required
@admin_required 
def editar_casa(id):
    casa = Casa.query.get_or_404(id)

    if request.method == "POST":
        # --- LOGICA DEL S/N ---
        sin_numero = request.form.get("sin_numero")
        if sin_numero:
            numero = "S/N"
        else:
            numero = request.form.get("numero", "").strip()
            
        nombre_cliente = request.form.get("nombre_cliente", "").strip()
        telefono = request.form.get("telefono", "").strip()
        email = request.form.get("email", "").strip()
        fecha_creacion_str = request.form.get("fecha_creacion", "").strip()
        try:
            nueva_fecha_creacion = datetime.strptime(fecha_creacion_str, '%Y-%m-%d') if fecha_creacion_str else casa.fecha_creacion
        except ValueError:
            nueva_fecha_creacion = casa.fecha_creacion

        try:
            raw_precio = request.form.get("precio_base", "0").replace(".", "").replace(",", ".")
            nuevo_precio = float(raw_precio)
        except ValueError:
            flash("El precio debe ser un número válido.", "error")
            return redirect(url_for("casas.editar_casa", id=id))
            
        country_id = request.form.get("country_id")
        barrio_id = request.form.get("barrio_id") or None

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

        # --- EL BLINDAJE PARA LA EDICIÓN MANUAL ---
        if abs(precio_actual_db - nuevo_precio) > 0.01:
            casa.precio_anterior = precio_actual_db

            ahora = datetime.now()
            asegurar_historial_pasado(casa, precio_actual_db, ahora.month, ahora.year)

            casa.precio_base = nuevo_precio

            hist_actual = AbonoHistorico.query.filter_by(
                casa_id=casa.id, mes=ahora.month, anio=ahora.year, pagado=False
            ).first()
            if hist_actual:
                hist_actual.monto = nuevo_precio

            registrar_auditoria(
                current_user.username,
                'CAMBIO_PRECIO',
                f"{casa.nombre_formateado()} — ${format_money(precio_actual_db)} → ${format_money(nuevo_precio)}"
            )

        casa.numero = numero
        casa.country = country
        casa.barrio = barrio
        casa.nombre_cliente = nombre_cliente
        casa.telefono = telefono
        casa.email = email if email else None
        casa.fecha_creacion = nueva_fecha_creacion
        dias_edit = request.form.getlist("dia_visita")
        casa.dia_visita = ','.join(sorted(dias_edit, key=int)) if dias_edit else None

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
        nombre_cliente = request.form.get("nombre_cliente", "").strip()
        telefono = request.form.get("telefono", "").strip()
        email = request.form.get("email", "").strip()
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
                c.precio_base = precio_base
                c.telefono = telefono
                if nombre_cliente:
                    c.nombre_cliente = nombre_cliente
                if email:
                    c.email = email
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

            try:
                pb = float(precio_base.replace('.', '').replace(',', '.'))
            except Exception:
                pb = 0.0
            _prop = _calcular_proporcional(fecha_creacion_obj, dia_visita, pb)
            proporcional = _prop if _prop > 0 else None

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
                proporcional_pendiente=proporcional,
            )
            db.session.add(nueva_casa)
            casas_creadas.append(nueva_casa)
            creados += 1

        db.session.flush()

        from app.models.cierre_mes import CierreMes
        from app.utils import proporcional_aplica
        from app.models.configuracion import Configuracion
        _prop_cfg = Configuracion.get('proporcional_desde')

        for nueva_casa in casas_creadas:
            fc = fecha_creacion_obj
            mes_alta = fc.month
            anio_alta = fc.year
            mes_cerrado = CierreMes.query.filter_by(mes=mes_alta, anio=anio_alta).first()
            if not mes_cerrado:
                continue
            ya_existe = AbonoHistorico.query.filter_by(
                casa_id=nueva_casa.id, mes=mes_alta, anio=anio_alta
            ).first()
            if ya_existe:
                continue
            _aplica = proporcional_aplica(fc, _prop_cfg)
            if _aplica and fc.day <= 14:
                monto_alta = float(nueva_casa.proporcional_pendiente or 0)
                nueva_casa.proporcional_pendiente = None
            elif _aplica and fc.day > 14:
                monto_alta = 0.0
            else:
                pb_val = float(str(nueva_casa.precio_base).replace('.', '').replace(',', '.')) if nueva_casa.precio_base else 0.0
                monto_alta = pb_val
            abono_alta = AbonoHistorico(
                casa_id=nueva_casa.id,
                mes=mes_alta,
                anio=anio_alta,
                monto=monto_alta,
                pagado=False,
                monto_pagado=0,
            )
            db.session.add(abono_alta)

        db.session.commit()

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
def agregar_extra(id):
    casa = Casa.query.get_or_404(id)
    product_id = request.form.get("product_id")
    cantidad = request.form.get("cantidad")
    mes = int(request.form.get("mes"))
    anio = int(request.form.get("anio"))

    if product_id and cantidad:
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

        db.session.commit()
        flash("Producto extra cargado exitosamente.", "success")
        
    return redirect(url_for('casas.perfil', id=casa.id))

@casa_bp.route("/eliminar_extra/<int:visit_id>", methods=["POST"])
@login_required
@admin_required
def eliminar_extra(visit_id):
    visita = Visit.query.get_or_404(visit_id)
    casa_id = visita.casa_id
    if visita.observaciones == "[EXTRA_MANUAL]":
        for vp in visita.productos:
            mover_stock(vp.product_id, float(vp.cantidad), 'ajuste', current_user.username, motivo='extra eliminado')

        from app.models.movimiento_stock import MovimientoStock
        MovimientoStock.query.filter_by(visit_id=visita.id).update({'visit_id': None})
        VisitProduct.query.filter_by(visit_id=visita.id).delete()
        db.session.delete(visita)
        db.session.commit()
        flash("Producto extra eliminado.", "info")
    return redirect(url_for('casas.perfil', id=casa_id))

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
    for h in historial_asc:
        _d = fact.desglose(casa, h.mes, h.anio, hist=h, cfg=_cfg_prop)
        total_mes = _d['total']
        gastos = {'abono': round(_d['total'] - _d['productos'], 2), 'extras': _d['productos']}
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
    return render_template("casas/perfil.html", casa=casa, visitas=visitas, detalles_pagos=detalles_pagos, productos=productos, now=datetime.now(), DIAS_SEMANA=DIAS_SEMANA, puede_borrar=puede_borrar, tiene_historial=tiene_historial)

# ==========================================
# OTRAS RUTAS
# ==========================================
@casa_bp.route("/migrar-greenville", methods=["GET"])
@login_required
@root_required
def migrar_greenville():
    greenville = next(
        (country for country in Country.query.all() if es_greenville(country.nombre)),
        None,
    )
    filas = []
    if greenville:
        casas = Casa.query.filter_by(country_id=greenville.id).all()
        casas.sort(key=natural_sort_key)
        for casa in casas:
            sector_numero, lote_sugerido = separar_sector_lote(casa.numero)
            sector_barrio = codigo_barrio_greenville(casa.barrio.nombre) if casa.barrio else None
            barrio_normalizado = bool(
                casa.barrio
                and sector_barrio
                and casa.barrio.nombre.strip().upper() == sector_barrio
            )
            if casa.barrio and barrio_normalizado and not sector_numero:
                continue
            filas.append({
                "casa": casa,
                "sector": sector_barrio or sector_numero or "",
                "lote": lote_sugerido,
            })

    return render_template(
        "casas/migrar_greenville.html",
        greenville=greenville,
        filas=filas,
        sectores=list(string.ascii_uppercase),
    )


@casa_bp.route("/migrar-greenville/<int:id>", methods=["POST"])
@login_required
@root_required
def confirmar_migracion_greenville(id):
    casa = Casa.query.filter_by(id=id).with_for_update().first_or_404()
    if not es_greenville(casa.country.nombre):
        flash("La casa seleccionada no pertenece a Greenville.", "error")
        return redirect(url_for("casas.migrar_greenville"))

    sector = request.form.get("sector", "").strip().upper()
    lote = request.form.get("lote", "").strip()
    if not re.fullmatch(r"[A-Z]", sector):
        flash("Seleccioná un barrio válido entre A y Z.", "error")
        return redirect(url_for("casas.migrar_greenville"))
    if not lote:
        flash("Ingresá el número de lote.", "error")
        return redirect(url_for("casas.migrar_greenville"))
    if lote_tiene_sector(lote):
        flash("El lote no debe incluir el barrio. Ingresá solo el número.", "error")
        return redirect(url_for("casas.migrar_greenville"))

    barrios = Barrio.query.filter_by(country_id=casa.country_id).with_for_update().all()
    barrio = next((b for b in barrios if b.nombre.strip().upper() == sector), None)
    if not barrio:
        barrio = next((b for b in barrios if codigo_barrio_greenville(b.nombre) == sector), None)
        if barrio:
            nombre_barrio_anterior = barrio.nombre
            barrio.nombre = sector
            barrio.activo = True
            registrar_auditoria(
                current_user.username,
                "NORMALIZAR_BARRIO_GREENVILLE",
                f"Barrio ID {barrio.id}: {nombre_barrio_anterior} → {sector}.",
            )
        else:
            barrio = Barrio(nombre=sector, country_id=casa.country_id, activo=True)
            db.session.add(barrio)
            db.session.flush()
            registrar_auditoria(
                current_user.username,
                "CREAR_BARRIO_GREENVILLE",
                f"Barrio ID {barrio.id}: se creó el sector {sector} en Greenville.",
            )

    duplicada = Casa.query.filter(
        Casa.id != casa.id,
        Casa.eliminada.is_(False),
        Casa.country_id == casa.country_id,
        Casa.barrio_id == barrio.id,
        Casa.numero == lote,
    ).first()
    if duplicada:
        db.session.rollback()
        flash(f"Ya existe Greenville {sector} {lote}.", "error")
        return redirect(url_for("casas.migrar_greenville"))

    barrio_anterior = casa.barrio.nombre if casa.barrio else "sin barrio"
    lote_anterior = casa.numero
    casa.barrio = barrio
    casa.numero = lote
    registrar_auditoria(
        current_user.username,
        "MIGRAR_CASA_GREENVILLE",
        (
            f"Casa ID {casa.id}: Greenville | barrio {barrio_anterior} | lote {lote_anterior} "
            f"→ Greenville {sector} {lote}. Se conservaron casa, historial, pagos y visitas."
        ),
    )

    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        flash("No se pudo migrar porque la dirección ya existe.", "error")
        return redirect(url_for("casas.migrar_greenville"))

    flash(f"Casa ID {casa.id} migrada a Greenville {sector} {lote}.", "success")
    return redirect(url_for("casas.migrar_greenville"))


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
    casa.activo = False
    casa.inactivado_por = current_user.username
    casa.fecha_inactivacion = datetime.now()
    casa.proporcional_pendiente = None
    # Si estaba pausada, cerrar la pausa al dar de baja
    if casa.pausado:
        from app.models.pausa import Pausa
        from datetime import date
        pausa = Pausa.query.filter_by(casa_id=casa.id, hasta=None).order_by(Pausa.desde.desc()).first()
        if pausa:
            pausa.hasta = date.today()
        casa.pausado = False
    registrar_auditoria(
        current_user.username,
        'INACTIVAR_CLIENTE',
        casa.nombre_formateado()
    )


def _reactivar(casa, dias_sel):
    if dias_sel:
        casa.dia_visita = ','.join(sorted(dias_sel, key=int))
    fecha_reac = datetime.now()
    fecha_inac = casa.fecha_inactivacion
    casa.fecha_reactivacion = fecha_reac
    casa.cobro_alta_inmediato = False
    casa.activo = True
    casa.inactivado_por = None
    casa.fecha_inactivacion = None
    try:
        pb = float(casa.precio_base or 0)
    except Exception:
        pb = 0.0
    _prop = _calcular_proporcional(fecha_reac, casa.dia_visita, pb)
    casa.proporcional_pendiente = _prop if _prop > 0 else None
    # Crear registros BAJA para los meses inactivos
    if fecha_inac:
        m, y = fecha_inac.month, fecha_inac.year
        while (y, m) < (fecha_reac.year, fecha_reac.month):
            existe = AbonoHistorico.query.filter_by(casa_id=casa.id, mes=m, anio=y).first()
            if not existe:
                db.session.add(AbonoHistorico(
                    casa_id=casa.id, mes=m, anio=y,
                    monto=0.0, monto_pagado=0.0, pagado=True,
                    cobrado_por='BAJA'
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

    from app.models.cierre_mes import CierreMes
    from app.utils import proporcional_aplica
    from app.models.configuracion import Configuracion
    _prop_cfg = Configuracion.get('proporcional_desde')
    mes_reac = fecha_reac.month
    anio_reac = fecha_reac.year
    if CierreMes.query.filter_by(mes=mes_reac, anio=anio_reac).first():
        ya_existe = AbonoHistorico.query.filter_by(
            casa_id=casa.id, mes=mes_reac, anio=anio_reac
        ).first()
        if not ya_existe:
            _aplica = proporcional_aplica(fecha_reac, _prop_cfg)
            if _aplica and fecha_reac.day <= 14:
                monto_reac = float(casa.proporcional_pendiente or 0)
                casa.proporcional_pendiente = None
            elif _aplica and fecha_reac.day > 14:
                monto_reac = 0.0
            else:
                monto_reac = float(casa.precio_base or 0)
            db.session.add(AbonoHistorico(
                casa_id=casa.id, mes=mes_reac, anio=anio_reac,
                monto=monto_reac, pagado=False, monto_pagado=0,
            ))


@casa_bp.route("/toggle/<int:id>", methods=["GET", "POST"])
@login_required
@admin_required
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
        flash(f"{nombre_casa} ya estaba eliminado.", "info")
        return redirect(_volver())

    deuda = _deuda_casa(casa)
    _dar_de_baja(casa)
    db.session.commit()
    msg = f"{nombre_casa} eliminado. Su historial se conserva y se puede restaurar desde Eliminados."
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
def aumento_individual(id):
    casa = Casa.query.get_or_404(id)
    tipo = request.form.get("tipo_aumento")
    mes_desde = int(request.form.get("mes_desde", datetime.now().month))
    anio_desde = int(request.form.get("anio_desde", datetime.now().year))
    
    try:
        valor = float(request.form.get("valor_aumento", 0).replace(',', '.'))
    except ValueError:
        flash("Valor inválido", "error")
        return redirect(request.referrer or url_for('casas.listar_casas'))
    
    precio_actual = float(casa.precio_base) if casa.precio_base else 0.0

    if valor > 0 and precio_actual > 0:
        db.session.query(Casa).update({Casa.precio_anterior: None})
        
        casa.precio_anterior = precio_actual
        if tipo == "porcentaje":
            nuevo_bruto = precio_actual * (1 + (valor / 100))
        else:
            nuevo_bruto = precio_actual + valor
            
        nuevo_precio = aplicar_redondeo(nuevo_bruto)
        casa.precio_base = nuevo_precio
        
        asegurar_historial_pasado(casa, precio_actual, mes_desde, anio_desde)
        actualizar_historial_futuro(casa, nuevo_precio, mes_desde, anio_desde, precio_viejo=precio_actual)

        db.session.commit()
        
        # --- GUARDAR EN EL TXT DE AUDITORÍA ---
        diferencia = nuevo_precio - precio_actual
        log_aumento_txt(casa.nombre_formateado(), precio_actual, diferencia, nuevo_precio, mes_desde)

        # --- REGISTRO DEL AUMENTO ---
        if tipo == "porcentaje":
            texto_valor = f"{valor}%"
        else:
            texto_valor = f"${format_money(valor)}"
        desc = f"Aumento Indiv. ({texto_valor}) a {casa.nombre_formateado()}"
        log = HistorialAumento(fecha=datetime.now(), descripcion=desc, casas_afectadas=1, mes_desde=mes_desde, anio_desde=anio_desde)
        db.session.add(log)

        # --- AUDITORÍA ---
        diferencia_indiv = nuevo_precio - precio_actual
        registrar_auditoria(
            current_user.username,
            'AUMENTO',
            f"{casa.nombre_formateado()} — Antes: ${format_money(precio_actual)} → +${format_money(diferencia_indiv)} → Nuevo: ${format_money(nuevo_precio)} (desde {mes_desde}/{anio_desde})"
        )

        db.session.commit()
        
        flash(f"Aumento aplicado correctamente a {casa.nombre_formateado()} a partir de {mes_desde}/{anio_desde}", "success")
    else:
        flash("El cliente debe tener un abono mayor a $0 para aplicarle un aumento.", "warning")
        
    return redirect(request.referrer or url_for('casas.listar_casas'))

@casa_bp.route("/create_form", methods=["GET"])
@login_required
@admin_required
def form_crear_casa():
    return crear_casa()


@casa_bp.route("/<int:id>/pausar", methods=["POST"])
@login_required
@admin_required
def pausar_casa(id):
    from app.models.pausa import Pausa
    from datetime import date
    casa = Casa.query.get_or_404(id)
    if not casa.activo:
        flash("No se puede pausar un cliente dado de baja.", "danger")
        return redirect(url_for("casas.perfil", id=id))
    hoy = date.today()
    desde_mes = request.form.get("desde_mes", type=int) or hoy.month
    desde_anio = request.form.get("desde_anio", type=int) or hoy.year
    desde = date(desde_anio, desde_mes, 1)
    hasta_mes = request.form.get("hasta_mes", type=int)
    hasta_anio = request.form.get("hasta_anio", type=int)
    hasta = date(hasta_anio, hasta_mes, 1) if hasta_mes and hasta_anio else None

    casa.pausado = True
    db.session.add(Pausa(casa_id=casa.id, desde=desde, hasta=hasta, pausado_por=current_user.username))
    detalle_audit = f"{casa.nombre_formateado()} — desde {desde}" + (f" hasta {hasta}" if hasta else "")
    registrar_auditoria(current_user.username, "PAUSAR", detalle_audit)
    db.session.commit()

    flash("Servicio pausado.", "warning")
    if request.form.get("_next") == "lista":
        return redirect(url_for("casas.listar_casas"))
    return redirect(url_for("casas.perfil", id=id))


@casa_bp.route("/<int:id>/reanudar", methods=["POST"])
@login_required
@admin_required
def reanudar_casa(id):
    from app.models.pausa import Pausa
    from datetime import date
    casa = Casa.query.get_or_404(id)
    hoy = date.today()
    hasta_mes = request.form.get("hasta_mes", type=int)
    hasta_anio = request.form.get("hasta_anio", type=int)
    hasta_dia = request.form.get("hasta_dia", type=int)
    if hasta_mes and hasta_anio:
        max_dia = calendar.monthrange(hasta_anio, hasta_mes)[1]
        dia = min(hasta_dia, max_dia) if hasta_dia else 1
        hasta = date(hasta_anio, hasta_mes, dia)
        # día 1 = usuario eligió "primer mes activo" → guardar mes anterior
        if dia == 1:
            if hasta_mes == 1:
                hasta = date(hasta_anio - 1, 12, 1)
            else:
                hasta = date(hasta_anio, hasta_mes - 1, 1)
    else:
        hasta = date(hoy.year, hoy.month, hoy.day)
    pausa = Pausa.query.filter_by(casa_id=casa.id, hasta=None).order_by(Pausa.desde.desc()).first()
    if not pausa:
        pausa = Pausa.query.filter_by(casa_id=casa.id).order_by(Pausa.desde.desc()).first()
    if pausa:
        pausa.hasta = hasta
    casa.pausado = False

    dias_sel = request.form.getlist("dia_visita")
    if dias_sel:
        casa.dia_visita = ','.join(sorted(dias_sel, key=int))
    _now = datetime.now()
    fecha_reac = datetime(hasta.year, hasta.month, hasta.day, _now.hour, _now.minute)
    casa.fecha_reactivacion = fecha_reac
    casa.cobro_alta_inmediato = False
    try:
        pb = float(casa.precio_base or 0)
    except Exception:
        pb = 0.0
    _prop = _calcular_proporcional(fecha_reac, casa.dia_visita, pb)
    casa.proporcional_pendiente = _prop if _prop > 0 else None

    hists_cero = AbonoHistorico.query.filter_by(
        casa_id=casa.id, pagado=False
    ).filter(
        AbonoHistorico.monto == 0,
        AbonoHistorico.monto_pagado == 0
    ).all()
    for h in hists_cero:
        sigue_pausado = fact.pausado_en_mes(casa, h.mes, h.anio)
        if not sigue_pausado and casa.activo:
            h.monto = float(casa.precio_base or 0)

    registrar_auditoria(current_user.username, "REANUDAR", f"{casa.nombre_formateado()} — hasta {hasta}")
    db.session.commit()
    flash("Servicio reanudado.", "success")
    if request.form.get("_next") == "lista":
        return redirect(url_for("casas.listar_casas"))
    return redirect(url_for("casas.perfil", id=id))


@casa_bp.route("/<int:id>/deshacer-pausa", methods=["POST"])
@login_required
@admin_required
def deshacer_pausa(id):
    from app.models.pausa import Pausa
    from datetime import date
    import calendar as cal
    casa = Casa.query.get_or_404(id)
    tipo = request.form.get("tipo", "completa")  # "completa" o "este_mes"

    try:
        mes_ctx = int(request.form.get("mes", date.today().month))
        anio_ctx = int(request.form.get("anio", date.today().year))
    except (TypeError, ValueError):
        mes_ctx = date.today().month
        anio_ctx = date.today().year

    # Buscar la pausa que cubre el mes solicitado (activa o con hasta)
    pausa = None
    for p in Pausa.query.filter_by(casa_id=casa.id).all():
        inicio = (p.desde.year, p.desde.month)
        fin = (p.hasta.year, p.hasta.month) if p.hasta else None
        if inicio <= (anio_ctx, mes_ctx) and (fin is None or fin >= (anio_ctx, mes_ctx)):
            pausa = p
            break

    if tipo == "este_mes":
        # Avanzar desde al primer día del mes siguiente al mes solicitado
        if mes_ctx == 12:
            nuevo_desde = date(anio_ctx + 1, 1, 1)
        else:
            nuevo_desde = date(anio_ctx, mes_ctx + 1, 1)

        if pausa:
            fin = (pausa.hasta.year, pausa.hasta.month) if pausa.hasta else None
            if fin and fin <= (anio_ctx, mes_ctx):
                db.session.delete(pausa)
                casa.pausado = False
            else:
                pausa.desde = nuevo_desde
                if pausa.hasta and pausa.desde > pausa.hasta:
                    db.session.delete(pausa)
                    casa.pausado = False
        registrar_auditoria(current_user.username, "DESHACER_PAUSA_MES",
                            f"{casa.nombre_formateado()} — mes {mes_ctx}/{anio_ctx}")
        flash("Pausa deshecha para este mes.", "info")
    else:
        if pausa:
            db.session.delete(pausa)
        casa.pausado = False
        registrar_auditoria(current_user.username, "DESHACER_PAUSA_COMPLETA", f"{casa.nombre_formateado()}")
        flash("Pausa eliminada completamente.", "info")

    # Restaurar abonos en $0 que ya no estén pausados
    db.session.flush()
    pausas_post = Pausa.query.filter_by(casa_id=casa.id).all()
    hists_cero = AbonoHistorico.query.filter_by(
        casa_id=casa.id, pagado=False
    ).filter(AbonoHistorico.monto == 0, AbonoHistorico.monto_pagado == 0).all()
    for h in hists_cero:
        mes_h = (h.anio, h.mes)
        sigue_pausado = False
        for p in pausas_post:
            inicio = (p.desde.year, p.desde.month)
            if p.hasta:
                fin = (p.hasta.year, p.hasta.month)
                cond_fin = fin >= mes_h if p.hasta.day == 1 else fin > mes_h
            else:
                cond_fin = True
            if inicio <= mes_h and cond_fin:
                sigue_pausado = True
                break
        if not sigue_pausado and casa.activo:
            h.monto = float(casa.precio_base or 0)

    db.session.commit()
    next_url = request.referrer or url_for("casas.perfil", id=id)
    return redirect(next_url)


@casa_bp.route("/<int:id>/corregir-hasta-pausa", methods=["POST"])
@login_required
@root_required
def corregir_hasta_pausa(id):
    from app.models.pausa import Pausa
    from datetime import date
    casa = Casa.query.get_or_404(id)
    hasta_mes = request.form.get("hasta_mes", type=int)
    hasta_anio = request.form.get("hasta_anio", type=int)
    hasta_dia = request.form.get("hasta_dia", type=int)
    if not (hasta_mes and hasta_anio):
        flash("Fecha inválida.", "danger")
        return redirect(url_for("casas.perfil", id=id))
    max_dia = calendar.monthrange(hasta_anio, hasta_mes)[1]
    dia = min(hasta_dia, max_dia) if hasta_dia else 1
    nueva_hasta = date(hasta_anio, hasta_mes, dia)
    if dia == 1:
        if hasta_mes == 1:
            nueva_hasta = date(hasta_anio - 1, 12, 1)
        else:
            nueva_hasta = date(hasta_anio, hasta_mes - 1, 1)
    pausa = Pausa.query.filter_by(casa_id=casa.id).order_by(Pausa.desde.desc()).first()
    if not pausa:
        flash("No hay pausas para corregir.", "warning")
        return redirect(url_for("casas.perfil", id=id))
    anterior = pausa.hasta
    pausa.hasta = nueva_hasta
    # Restaurar abonos en $0 que ya no estén pausados
    pausas_post = Pausa.query.filter_by(casa_id=casa.id).all()
    hists_cero = AbonoHistorico.query.filter_by(
        casa_id=casa.id, pagado=False
    ).filter(AbonoHistorico.monto == 0, AbonoHistorico.monto_pagado == 0).all()
    for h in hists_cero:
        mes_h = (h.anio, h.mes)
        sigue_pausado = False
        for p in pausas_post:
            inicio = (p.desde.year, p.desde.month)
            if p.hasta:
                fin = (p.hasta.year, p.hasta.month)
                cond_fin = fin >= mes_h if p.hasta.day == 1 else fin > mes_h
            else:
                cond_fin = True
            if inicio <= mes_h and cond_fin:
                sigue_pausado = True
                break
        if not sigue_pausado and casa.activo:
            h.monto = float(casa.precio_base or 0)
    registrar_auditoria(current_user.username, "CORREGIR_HASTA_PAUSA",
                        f"{casa.nombre_formateado()} — hasta {anterior} → {nueva_hasta}")
    db.session.commit()
    flash(f"Reanudación corregida a {nueva_hasta.strftime('%d/%m/%Y')}.", "success")
    return redirect(url_for("casas.perfil", id=id))


@casa_bp.route("/<int:id>/eliminar-ultima-pausa", methods=["POST"])
@login_required
@root_required
def eliminar_ultima_pausa(id):
    from app.models.pausa import Pausa
    casa = Casa.query.get_or_404(id)
    pausa = Pausa.query.filter_by(casa_id=casa.id).order_by(Pausa.desde.desc()).first()
    if not pausa:
        flash("No hay pausas para eliminar.", "warning")
        return redirect(url_for("casas.perfil", id=id))
    detalle = f"desde {pausa.desde}" + (f" hasta {pausa.hasta}" if pausa.hasta else " (abierta)")
    db.session.delete(pausa)
    pausas_restantes = Pausa.query.filter_by(casa_id=casa.id).all()
    if not pausas_restantes:
        casa.pausado = False
    registrar_auditoria(current_user.username, "ELIMINAR_ULTIMA_PAUSA", f"{casa.nombre_formateado()} — {detalle}")
    db.session.commit()
    flash(f"Última pausa eliminada ({detalle}).", "success")
    return redirect(url_for("casas.perfil", id=id))

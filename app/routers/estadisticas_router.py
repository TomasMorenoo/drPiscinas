from flask import Blueprint, abort, render_template, request, jsonify
from flask_login import current_user, login_required
from app.decorators import admin_required
from app.models.casa import Casa
from app.models.abono_historico import AbonoHistorico
from app.models.visit import Visit
from app.models.country import Country
from app.models.visit_product import VisitProduct
from app.models.configuracion import Configuracion
from app.services.promos import cobertura, precio as precio_promo
from app import db
from sqlalchemy import extract, func, distinct
from sqlalchemy.orm import selectinload, joinedload
from datetime import datetime
import json

estadisticas_bp = Blueprint("estadisticas", __name__, url_prefix="/estadisticas")

# =======================================================
# RUTA: Guarda la preferencia de meses en la base de datos
# =======================================================
@estadisticas_bp.route("/guardar-prefs", methods=["POST"])
@login_required
@admin_required
def guardar_prefs():
    data = request.get_json(silent=True) or {}
    if 'productos_ocultos' in data:
        Configuracion.set('productos_ocultos', data['productos_ocultos'])
    db.session.commit()
    return jsonify({"success": True})


@estadisticas_bp.route("/")
@login_required
@admin_required
def index():
    anio_actual = request.args.get('anio', datetime.now().year, type=int)
    anio_anterior = anio_actual - 1

    years_abonos = [r[0] for r in db.session.query(distinct(AbonoHistorico.anio)).all()]
    years_visits  = [int(r[0]) for r in db.session.query(distinct(extract('year', Visit.fecha))).all()]
    available_years = sorted(set(years_abonos + years_visits), reverse=True)
    
    # 1. KPI Clientes (Solo los activos)
    kpi_clientes = Casa.query.filter_by(activo=True).count()
    
    # 2. KPI Countries y Barrios
    kpi_countries = Country.query.filter_by(activo=True).count()
    
    # Buscamos los countries y contamos cuántos barrios distintos y casas totales tienen
    countries_con_barrios = db.session.query(
        Country.nombre, 
        func.count(func.distinct(Casa.barrio_id)),
        func.count(Casa.id)
    ).join(Casa, Country.id == Casa.country_id).filter(
        Casa.activo.is_(True)
    ).group_by(Country.id, Country.nombre).all()
    
    lista_countries = [{"nombre": c[0], "barrios": c[1], "casas": c[2]} for c in countries_con_barrios]
    
    # 3. Estadísticas Anuales de Dinero ($ Abonos y $ Productos del año actual)
    meses_abonos = [0.0] * 12
    meses_productos = [0.0] * 12
    meses_proyectados = [False] * 12   # True = sin cierre oficial, valor estimado

    # Solo consideramos "cerrados" los meses con registro en CierreMes
    from app.models.cierre_mes import CierreMes
    meses_cerrados = set(
        row[0] for row in db.session.query(CierreMes.mes).filter(CierreMes.anio == anio_actual).all()
    )

    abonos_db = db.session.query(AbonoHistorico.mes, func.sum(AbonoHistorico.monto)).filter(
        AbonoHistorico.anio == anio_actual,
        AbonoHistorico.mes.in_(meses_cerrados)
    ).group_by(AbonoHistorico.mes).all()

    meses_con_datos = set()
    for mes, total in abonos_db:
        meses_abonos[mes - 1] = float(total)
        meses_con_datos.add(mes)

    # Para los meses sin cierre oficial, estimar desde precio_base de clientes activos
    from app.services.precios import en as precio_en
    casas_activas = Casa.query.filter_by(activo=True).all()
    for i in range(12):
        mes = i + 1
        if mes not in meses_con_datos:
            estimado = sum(
                precio_en(c, mes, anio_actual)
                for c in casas_activas
                if not c.fecha_creacion or
                   (c.fecha_creacion.year, c.fecha_creacion.month) <= (anio_actual, mes)
            )
            meses_abonos[i] = estimado
            meses_proyectados[i] = True

    total_anual_abonos = sum(meses_abonos)

    # Nov-Dic del año anterior (para modo temporada)
    meses_cerrados_anterior = set(
        row[0] for row in db.session.query(CierreMes.mes).filter(CierreMes.anio == anio_anterior).all()
    )
    abonos_nov_dic = db.session.query(AbonoHistorico.mes, func.sum(AbonoHistorico.monto)).filter(
        AbonoHistorico.anio == anio_anterior,
        AbonoHistorico.mes.in_([11, 12]),
        AbonoHistorico.mes.in_(meses_cerrados_anterior)
    ).group_by(AbonoHistorico.mes).all()
    abono_temporada_anterior = {mes: float(total) for mes, total in abonos_nov_dic}

    # 4. Eager Loading
    visitas_rango = Visit.query.options(
        selectinload(Visit.promo),
        selectinload(Visit.productos).joinedload(VisitProduct.product)
    ).filter(extract('year', Visit.fecha).in_([anio_actual, anio_anterior])).all()
    
    uso_productos_mes = {}
    meses_productos_anterior = {11: 0.0, 12: 0.0}

    for v in visitas_rango:
        v_anio = v.fecha.year
        v_mes = v.fecha.month
        llave_mes = f"{v_anio}-{v_mes:02d}"

        if llave_mes not in uso_productos_mes:
            uso_productos_mes[llave_mes] = {}

        total_v_dinero = 0.0

        if v_anio == anio_actual and v.promo and v.promo.precio:
            total_v_dinero += precio_promo(v) * (v.promo_cantidad or 1)
        elif v_anio == anio_anterior and v_mes in (11, 12) and v.promo and v.promo.precio:
            total_v_dinero += precio_promo(v) * (v.promo_cantidad or 1)

        _cub = cobertura(v)
        for vp in v.productos:
            nombre_prod = vp.product.nombre
            unidad_prod = vp.product.unidad if vp.product.unidad else "unidades"
            cantidad = float(vp.cantidad)
            precio = vp.precio_unitario if vp.precio_unitario else vp.product.precio
            _usado = min(cantidad, _cub.get(vp.product_id, 0.0))
            if _usado:
                _cub[vp.product_id] -= _usado
            cobrable = cantidad - _usado

            if v_anio == anio_actual:
                total_v_dinero += cobrable * float(precio)
            elif v_anio == anio_anterior and v_mes in (11, 12):
                total_v_dinero += cobrable * float(precio)

            if nombre_prod not in uso_productos_mes[llave_mes]:
                uso_productos_mes[llave_mes][nombre_prod] = {"cantidad": 0.0, "unidad": unidad_prod}
            uso_productos_mes[llave_mes][nombre_prod]["cantidad"] += cantidad

        if v_anio == anio_actual:
            meses_productos[v_mes - 1] += total_v_dinero
        elif v_anio == anio_anterior and v_mes in (11, 12):
            meses_productos_anterior[v_mes] += total_v_dinero
            
    total_anual_productos = sum(meses_productos)

    # --- LEEMOS LAS PREFERENCIAS GUARDADAS EN LA BASE DE DATOS ---
    productos_ocultos_guardados = Configuracion.get('productos_ocultos', None)

    return render_template(
        "estadisticas/index.html",
        anio_actual=anio_actual,
        anio_anterior=anio_anterior,
        kpi_clientes=kpi_clientes,
        kpi_countries=kpi_countries,
        lista_countries=json.dumps(lista_countries),
        meses_abonos=json.dumps(meses_abonos),
        meses_productos=json.dumps(meses_productos),
        meses_proyectados=json.dumps(meses_proyectados),
        total_anual_abonos=total_anual_abonos,
        total_anual_productos=total_anual_productos,
        uso_productos_mes=json.dumps(uso_productos_mes),
        productos_ocultos_session=json.dumps(productos_ocultos_guardados) if productos_ocultos_guardados is not None else "null",
        abono_temporada_anterior=json.dumps(abono_temporada_anterior),
        meses_productos_anterior=json.dumps(meses_productos_anterior),
        anio_seleccionado=anio_actual,
        available_years=available_years,
    )


def _periodo_pedido():
    hoy = datetime.now()
    primero = db.session.query(func.min(Visit.fecha)).scalar()
    anios = list(range(hoy.year, min(primero.year if primero else hoy.year, hoy.year) - 1, -1))
    anio = request.args.get('anio', hoy.year, type=int)
    if anio not in anios:
        anio = hoy.year
    mes = request.args.get('mes', hoy.month, type=int)
    if mes not in range(13):
        mes = hoy.month
    return anio, mes, anios


@estadisticas_bp.route("/equipos")
@login_required
def equipos():
    from app.services import equipos as svc
    anio, mes, anios = _periodo_pedido()
    lista = svc.estadisticas(*svc.periodo(anio, mes or None))
    return render_template("estadisticas/equipos.html", equipos=lista, minimo=svc.MINIMO // 60, anio=anio, mes=mes, anios=anios,
                           maximo=max([e['casas'] for e in lista] + [1]), hay_equipos=any(e['id'] for e in lista))


@estadisticas_bp.route("/equipos/empleado/<int:id>")
@login_required
def empleado(id):
    from app.models.equipo import Equipo
    from app.models.user import User
    from app.services import equipos as svc, ficha, semana
    if not current_user.is_admin() and current_user.id != id:
        abort(403)
    persona = User.query.get_or_404(id)
    anio, mes, anios = _periodo_pedido()
    return render_template("estadisticas/empleado.html", persona=persona, f=ficha.de(id, *svc.periodo(anio, mes or None)),
                           equipo=db.session.get(Equipo, persona.equipo_id) if persona.equipo_id else None,
                           color=semana.colores().get(id, '#6c757d'), dias=semana.DIAS, minimo=svc.MINIMO // 60, anio=anio, mes=mes, anios=anios)

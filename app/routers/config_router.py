from flask import Blueprint, render_template, request, redirect, url_for, flash, jsonify, abort
from flask_login import login_required, current_user
from datetime import datetime
import calendar
from app import db
from app.decorators import admin_required, root_required
from app.models.plantilla_mensaje import PlantillaMensaje, DEFAULT_TEMPLATE_INDIVIDUAL, DEFAULT_TEMPLATE_GRUPO, DEFAULT_TEMPLATE_RECORDATORIO
from app.models.configuracion import Configuracion
from app.models.casa import Casa
from app.models.products import Product
from app.models.visit import Visit
from app.models.visit_product import VisitProduct
from app.services import cobros, facturacion as fact
from app.utils import mover_stock, natural_sort_key, nombre_mes, registrar_auditoria

config_bp = Blueprint("config", __name__, url_prefix="/config")


@config_bp.route("/mensajes")
@login_required
@admin_required
def listar_plantillas():
    plantillas = PlantillaMensaje.query.order_by(PlantillaMensaje.activa.desc(), PlantillaMensaje.creada_en.desc()).all()
    return render_template("config/mensajes.html", plantillas=plantillas)


def _render_form(p, accion):
    from app.services import mora
    return render_template("config/mensajes_form.html", plantilla=p,
                           default_individual=DEFAULT_TEMPLATE_INDIVIDUAL,
                           default_grupo=DEFAULT_TEMPLATE_GRUPO,
                           default_recordatorio=DEFAULT_TEMPLATE_RECORDATORIO, accion=accion,
                           mora=mora.config())


@config_bp.route("/mora", methods=["GET", "POST"])
@login_required
@admin_required
def mora():
    from app.services import mora as mora_svc
    from app.utils import registrar_auditoria
    cfg = mora_svc.config()
    if request.method == "POST":
        try:
            pct = min(max(float(request.form.get("pct", "15").replace(",", ".")), 0), 100)
            dia = min(max(int(request.form.get("dia", "11")), 2), 28)
        except ValueError:
            flash("Valores inválidos.", "error")
            return redirect(url_for("config.mora"))
        activa = request.form.get("activa") == "1"
        mora_svc.guardar_config(activa, pct, dia)
        registrar_auditoria(current_user.username, 'CONFIG_MORA',
                            f"{'Activa' if activa else 'Inactiva'} — {('%g' % pct).replace('.', ',')}% desde el día {dia}")
        db.session.commit()
        flash("Intereses por mora guardados.", "success")
        return redirect(url_for("config.mora"))
    from app.models.abono_historico import AbonoHistorico
    ultimos = (AbonoHistorico.query.filter(AbonoHistorico.recargo.isnot(None))
               .order_by(AbonoHistorico.recargo_fecha.desc()).limit(30).all())
    return render_template("config/mora.html", cfg=cfg, ultimos=ultimos)


@config_bp.route("/comprobante", methods=["GET", "POST"])
@login_required
@admin_required
def comprobante_emisor():
    from app.services import comprobante as comp
    from app.utils import registrar_auditoria
    if request.method == "POST":
        comp.guardar_emisor(request.form)
        registrar_auditoria(current_user.username, 'CONFIG_EMISOR', request.form.get("nombre", "").strip())
        db.session.commit()
        flash("Datos del emisor guardados.", "success")
        return redirect(url_for("config.comprobante_emisor"))
    return render_template("config/comprobante.html", e=comp.emisor(), condiciones=comp.CONDICIONES_IVA)


def _casa_ejemplo():
    from app.services import facturacion as fact
    hoy = datetime.now()
    mes, anio = (12, hoy.year - 1) if hoy.month == 1 else (hoy.month - 1, hoy.year)
    mejor = None
    for c in Casa.query.filter_by(activo=True).all():
        h = fact.historial(c, mes, anio)
        if h is None or h.pagado:
            continue
        d = fact.desglose(c, mes, anio, hist=h)
        puntos = len(d['detalle_productos']) + len(d['detalle_servicios'])
        if mejor is None or puntos > mejor[0]:
            mejor = (puntos, c)
    if mejor is None:
        c = Casa.query.filter_by(activo=True).first()
        mejor = (0, c) if c else None
    return (mejor[1], anio, mes) if mejor else (None, anio, mes)


@config_bp.route("/comprobante/ejemplo")
@login_required
@admin_required
def comprobante_ejemplo():
    casa, anio, mes = _casa_ejemplo()
    if not casa:
        flash("No hay clientes para armar un ejemplo.", "warning")
        return redirect(url_for("config.comprobante_emisor"))
    return redirect(url_for("config.comprobante_ver", casa_id=casa.id, anio=anio, mes=mes,
                            volver=url_for("config.comprobante_emisor")))


@config_bp.route("/comprobante/<int:casa_id>/<int:anio>/<int:mes>")
@login_required
@admin_required
def comprobante_ver(casa_id, anio, mes):
    from app.services import comprobante as comp
    if not 1 <= mes <= 12:
        abort(404)
    casa = Casa.query.get_or_404(casa_id)
    volver = request.args.get("volver") or ""
    if not volver.startswith("/") or volver.startswith("//"):
        volver = None
    return render_template("comprobantes/comprobante.html", c=comp.datos(casa, anio, mes), volver=volver,
                           pdf_url=url_for("config.comprobante_pdf", casa_id=casa.id, anio=anio, mes=mes))


@config_bp.route("/comprobante/<int:casa_id>/<int:anio>/<int:mes>/pdf")
@login_required
@admin_required
def comprobante_pdf(casa_id, anio, mes):
    from app.services import comprobante as comp
    if not 1 <= mes <= 12:
        abort(404)
    casa = Casa.query.get_or_404(casa_id)
    try:
        pdf = comp.pdf(casa, anio, mes)
    except ImportError:
        flash("No se pudo generar el PDF en este servidor.", "error")
        return redirect(url_for("config.comprobante_ver", casa_id=casa_id, anio=anio, mes=mes))
    from flask import Response
    from urllib.parse import quote
    nombre = comp.nombre_archivo(casa, anio, mes)
    return Response(pdf, mimetype="application/pdf", headers={
        "Content-Disposition": f"attachment; filename=\"comprobante.pdf\"; filename*=UTF-8''{quote(nombre)}"})


@config_bp.route("/mensajes/nueva", methods=["GET", "POST"])
@login_required
@admin_required
def crear_plantilla():
    if request.method == "POST":
        p = PlantillaMensaje(
            nombre                = request.form.get("nombre", "").strip(),
            template_individual   = request.form.get("template_individual", "").strip() or None,
            template_grupo        = request.form.get("template_grupo", "").strip() or None,
            template_recordatorio = request.form.get("template_recordatorio", "").strip() or None,
        )
        if not p.nombre:
            flash("El nombre es obligatorio.", "error")
            return _render_form(p, "nueva")
        db.session.add(p)
        db.session.commit()
        flash(f"Plantilla '{p.nombre}' creada.", "success")
        return redirect(url_for("config.listar_plantillas"))

    return _render_form(PlantillaMensaje(), "nueva")


@config_bp.route("/mensajes/<int:id>/editar", methods=["GET", "POST"])
@login_required
@admin_required
def editar_plantilla(id):
    p = PlantillaMensaje.query.get_or_404(id)

    if request.method == "POST":
        p.nombre                = request.form.get("nombre", "").strip()
        p.template_individual   = request.form.get("template_individual", "").strip() or None
        p.template_grupo        = request.form.get("template_grupo", "").strip() or None
        p.template_recordatorio = request.form.get("template_recordatorio", "").strip() or None

        if not p.nombre:
            flash("El nombre es obligatorio.", "error")
            return _render_form(p, "editar")
        db.session.commit()
        flash(f"Plantilla '{p.nombre}' guardada.", "success")
        return redirect(url_for("config.listar_plantillas"))

    return _render_form(p, "editar")


@config_bp.route("/mensajes/<int:id>/activar", methods=["POST"])
@login_required
@admin_required
def activar_plantilla(id):
    p = PlantillaMensaje.query.get_or_404(id)
    p.activar()
    db.session.commit()
    flash(f"Plantilla '{p.nombre}' activada.", "success")
    return redirect(url_for("config.listar_plantillas"))


@config_bp.route("/mensajes/<int:id>/eliminar", methods=["POST"])
@login_required
@admin_required
def eliminar_plantilla(id):
    p = PlantillaMensaje.query.get_or_404(id)
    if p.activa:
        flash("No podés eliminar la plantilla activa.", "error")
        return redirect(url_for("config.listar_plantillas"))
    nombre = p.nombre
    db.session.delete(p)
    db.session.commit()
    flash(f"Plantilla '{nombre}' eliminada.", "success")
    return redirect(url_for("config.listar_plantillas"))


@config_bp.route("/extras-masivos", methods=["GET", "POST"])
@login_required
@admin_required
@cobros.en_fila
def extras_masivos():
    _trim = db.func.trim(Product.nombre)
    _priority = db.case(
        (_trim.ilike('pastilla de cloro'), 0),
        (_trim.ilike('clarificador'), 1),
        (_trim.ilike('granulado lento'), 2),
        (_trim.ilike('granulado rapido'), 3),
        else_=4
    )
    productos = Product.query.filter(
        Product.activo == True,
        db.func.lower(Product.nombre) != 'deuda'
    ).order_by(_priority, Product.nombre).all()
    casas = sorted(Casa.query.filter_by(activo=True).all(), key=natural_sort_key)
    now = datetime.now()

    if request.method == "POST":
        product_ids = request.form.getlist("product_id", type=int)
        cantidad = cobros.monto_valido(request.form.get("cantidad"))
        mes = request.form.get("mes", type=int)
        anio = request.form.get("anio", type=int)
        casa_ids = request.form.getlist("casa_ids", type=int)

        if not product_ids or not cantidad or not mes or not anio or not casa_ids:
            flash("Completá todos los campos y seleccioná al menos una casa y un producto.", "error")
            return render_template("config/extras_masivos.html", productos=productos, casas=casas, now=now)

        ultimo_dia = calendar.monthrange(anio, mes)[1]
        fecha_fantasma = datetime(anio, mes, ultimo_dia, 12, 0, 0)
        productos_obj = {p.id: p for p in Product.query.filter(Product.id.in_(product_ids)).all()}

        ya_tienen = []
        bloqueadas = []
        agregadas = 0

        for casa_id in casa_ids:
            casa = db.session.get(Casa, casa_id)
            motivo = cobros.bloqueo_extra(casa, mes, anio) if casa else None
            if motivo or not casa:
                if casa:
                    bloqueadas.append(f"{casa.nombre_formateado()}: {motivo}")
                continue
            antes = agregadas
            for product_id in product_ids:
                existente = (
                    Visit.query
                    .join(VisitProduct)
                    .filter(
                        Visit.casa_id == casa_id,
                        Visit.observaciones == "[EXTRA_MANUAL]",
                        db.extract("month", Visit.fecha) == mes,
                        db.extract("year", Visit.fecha) == anio,
                        VisitProduct.product_id == product_id,
                    )
                    .first()
                )
                if existente:
                    producto = productos_obj[product_id]
                    ya_tienen.append(f"{casa.nombre_formateado()} ({producto.nombre})")
                    continue

                producto = productos_obj[product_id]
                nueva_visita = Visit(
                    casa_id=casa_id,
                    usuario_id=current_user.id,
                    fecha=fecha_fantasma,
                    observaciones="[EXTRA_MANUAL]"
                )
                db.session.add(nueva_visita)
                db.session.flush()

                nuevo_vp = VisitProduct(
                    visit_id=nueva_visita.id,
                    product_id=product_id,
                    cantidad=cantidad,
                    precio_unitario=producto.precio
                )
                db.session.add(nuevo_vp)
                mover_stock(product_id, -cantidad, 'visita', current_user.username, visit_id=nueva_visita.id, motivo='extra masivo')
                registrar_auditoria(current_user.username, 'CARGAR_EXTRA', f"{casa.nombre_formateado()} — {nombre_mes(mes)} {anio}: {producto.nombre} x {cantidad:g}")
                agregadas += 1

            if agregadas > antes:
                hist = fact.historial(casa, mes, anio)
                if hist and cobros.es_auto(hist):
                    cobros.desmarcar_auto(hist)
                db.session.flush()
                db.session.expire(casa, ['visitas'])
                fact.completar_de_baja(casa)

        db.session.commit()

        if agregadas:
            flash(f"{agregadas} extra(s) agregado(s) correctamente.", "success")
        if ya_tienen:
            flash(f"Ya existían: {', '.join(ya_tienen)}.", "warning")

        if bloqueadas:
            flash(f"No se cargó en {len(bloqueadas)} casa(s). " + ' '.join(bloqueadas), "error")

        return redirect(url_for("config.extras_masivos"))

    return render_template("config/extras_masivos.html", productos=productos, casas=casas, now=now)


@config_bp.route("/extras-masivos/check")
@login_required
@admin_required
def extras_masivos_check():
    casa_id = request.args.get("casa_id", type=int)
    mes = request.args.get("mes", type=int)
    anio = request.args.get("anio", type=int)
    product_ids = request.args.getlist("product_ids", type=int)

    if not casa_id or not mes or not anio or not product_ids:
        return jsonify([])

    conflictos = []
    for product_id in product_ids:
        existente = (
            Visit.query
            .join(VisitProduct)
            .filter(
                Visit.casa_id == casa_id,
                Visit.observaciones == "[EXTRA_MANUAL]",
                db.extract("month", Visit.fecha) == mes,
                db.extract("year", Visit.fecha) == anio,
                VisitProduct.product_id == product_id,
            )
            .first()
        )
        if existente:
            producto = Product.query.get(product_id)
            conflictos.append(producto.nombre if producto else str(product_id))

    return jsonify(conflictos)

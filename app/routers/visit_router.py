from flask import Blueprint, render_template, request, redirect, url_for, flash, jsonify
from flask_login import login_required, current_user
from app import db, csrf
from app.models.visit import Visit
from app.models.visit_product import VisitProduct
from app.utils import registrar_auditoria, mover_stock, natural_sort_key
from app.models.casa import Casa
from app.models.products import Product
from app.models.promo import Promo
from app.models.abono_historico import AbonoHistorico 
from app.models.cierre_mes import CierreMes  # <-- IMPORTAMOS EL CANDADO
from app.models.movimiento_stock import MovimientoStock
from app.models.visit_media import VisitMedia
from app.models.auditoria import AuditoriaLog
from app.models.servicio import VisitServicio
from app.services import servicios as serv_svc
from app.services import promos as promo_svc
from app.services import acompanantes as acomp_svc
from sqlalchemy import extract, func, case
from sqlalchemy.orm import selectinload, joinedload
from datetime import datetime, timedelta
import time
import json

_PROCESSED_OFFLINE_UUIDS = {}   # {client_uuid: visit_id}
_PROCESSED_OFFLINE_RECENT = {}  # {(user_id, casa_id, fecha_str): timestamp}

visit_bp = Blueprint(
    "visits",
    __name__,
    url_prefix="/visits"
)

def _pares_productos(ids, cants):
    return [(int(p), float(c)) for p, c in zip(ids, cants) if p and c and float(c) > 0]


def _resolver_promo(pares, promo_id):
    promo, n, faltantes = promo_svc.resolver(promo_svc.cantidades(pares), promo_id)
    return promo, n, pares + list(faltantes.items())


def _cargar_productos(visit_id, pares, usuario):
    for p_id, cant in pares:
        prod = Product.query.get(p_id)
        if prod:
            db.session.add(VisitProduct(visit_id=visit_id, product_id=p_id, cantidad=cant, precio_unitario=prod.precio))
            mover_stock(prod.id, -cant, 'visita', usuario, visit_id=visit_id)


def productos_ordenados(user):
    q = Product.query.filter_by(activo=True)
    if user.username != 'root':
        q = q.filter(db.func.lower(Product.nombre) != 'deuda')
    _trim = db.func.trim(Product.nombre)
    _priority = case(
        (db.or_(_trim.ilike('pastilla de cloro'), _trim.ilike('pastillas de cloro')), 0),
        (_trim.ilike('clarificador'), 1),
        (_trim.ilike('granulado'), 2),
        (_trim.ilike('granulado lento'), 3),
        (_trim.ilike('granulado rapido'), 4),
        else_=5
    )
    return q.order_by(_priority, Product.nombre).all()


def _visita_duplicada(casa_id, fecha, product_ids, excluir_id=None):
    """Visita del mismo día que choca: comparten algún producto, o ninguna de las dos tiene productos."""
    nuevos = {int(p) for p in product_ids if str(p).isdigit()}
    q = Visit.query.filter_by(casa_id=casa_id, fecha=fecha).filter(
        db.or_(Visit.observaciones == None, ~Visit.observaciones.in_(['[EXTRA_MANUAL]', '[DEUDA_ANTERIOR]']))
    )
    if excluir_id:
        q = q.filter(Visit.id != excluir_id)
    for v in q.options(joinedload(Visit.usuario), selectinload(Visit.productos).joinedload(VisitProduct.product)).all():
        previos = {vp.product_id for vp in v.productos}
        if (not previos and not nuevos) or (previos & nuevos):
            return v
    return None


def is_mes_cerrado(mes, anio):
    # AHORA MIRA EL CANDADO NUEVO
    return CierreMes.query.filter_by(mes=mes, anio=anio).first() is not None

@visit_bp.route("/")
@login_required
def listar_visits():
    ahora = datetime.now()
    mes_sel = request.args.get('mes', ahora.month, type=int)
    anio_sel = request.args.get('anio', ahora.year, type=int)

    mes_congelado = is_mes_cerrado(mes_sel, anio_sel)

    # --- 1. OCULTAMOS LOS EXTRAS DE LA LISTA PRINCIPAL ---
    visits = Visit.query.options(
        joinedload(Visit.usuario), joinedload(Visit.promo),
        joinedload(Visit.casa).options(joinedload(Casa.country), joinedload(Casa.barrio)),
        selectinload(Visit.parada), selectinload(Visit.servicios), selectinload(Visit.productos).joinedload(VisitProduct.product)
    ).filter(
        extract('month', Visit.fecha) == mes_sel,
        extract('year', Visit.fecha) == anio_sel,
        db.or_(Visit.observaciones != '[EXTRA_MANUAL]', Visit.observaciones.is_(None))
    ).order_by(Visit.id.desc()).all()

    con_abonos = AbonoHistorico.query.filter_by(mes=mes_sel, anio=anio_sel).first() is not None
    total_mes = sum(v.calcular_total(con_abonos) for v in visits)
    total_visitas = len(visits)

    from collections import defaultdict, Counter
    _vpd = defaultdict(int)
    _con_productos = defaultdict(set)
    for v in visits:
        _vpd[v.fecha.day] += 1
        if v.productos or v.promo:
            _con_productos[v.fecha.day].add(v.casa_id)
    visitas_por_dia = [(dia, n, len(_con_productos[dia])) for dia, n in sorted(_vpd.items())]
    max_vpd = max(_vpd.values()) if _vpd else 1

    conteos_casa_dia = Counter((v.casa_id, v.fecha) for v in visits)
    duplicadas_ids = {v.id for v in visits if conteos_casa_dia[(v.casa_id, v.fecha)] > 1}

    # --- 2. OCULTAMOS LOS EXTRAS DEL TOP PRODUCTOS ---
    top_productos = db.session.query(
        Product.nombre, 
        Product.unidad,
        func.sum(VisitProduct.cantidad).label('total_cantidad')
    ).join(VisitProduct, Product.id == VisitProduct.product_id)\
     .join(Visit, Visit.id == VisitProduct.visit_id)\
     .filter(extract('month', Visit.fecha) == mes_sel)\
     .filter(extract('year', Visit.fecha) == anio_sel)\
     .filter(db.or_(Visit.observaciones != '[EXTRA_MANUAL]', Visit.observaciones.is_(None)))\
     .group_by(Product.nombre, Product.unidad)\
     .order_by(func.sum(VisitProduct.cantidad).desc())\
     .limit(5).all()

    return render_template(
        "visits/list.html",
        visits=visits,
        total_mes=total_mes,
        total_visitas=total_visitas,
        visitas_por_dia=visitas_por_dia,
        max_vpd=max_vpd,
        top_productos=top_productos,
        mes_sel=mes_sel,
        anio_sel=anio_sel,
        mes_congelado=mes_congelado,
        duplicadas_ids=duplicadas_ids
    )
    
    
@visit_bp.route("/novedades")
@login_required
def historial_novedades():
    from datetime import date
    desde_fecha = date(2026, 3, 1)
    page = request.args.get('page', 1, type=int)
    per_page = 50

    paginacion = Visit.query.filter(
        Visit.observaciones != None,
        Visit.observaciones != '',
        ~Visit.observaciones.in_(['[EXTRA_MANUAL]', '[DEUDA_ANTERIOR]']),
        Visit.fecha >= desde_fecha
    ).order_by(Visit.fecha.desc()).paginate(page=page, per_page=per_page, error_out=False)

    return render_template("visits/novedades.html", paginacion=paginacion)


@visit_bp.route("/create", methods=["GET", "POST"])
@login_required
def crear_visit():
    if request.method == "POST":
        fecha_str = request.form.get("fecha")
        fecha_obj = datetime.strptime(fecha_str, '%Y-%m-%d')

        # Verificación de seguridad: No cargar visitas en meses ya cerrados
        if is_mes_cerrado(fecha_obj.month, fecha_obj.year):
            flash("❌ No podés cargar una visita en un mes que ya está cerrado y facturado. Descongelalo desde el Dashboard primero.", "error")
            return redirect(url_for("visits.listar_visits"))

        casa_id = request.form.get("casa_id")
        promo_id = request.form.get("promo_id")
        product_ids = request.form.getlist("product_id[]")
        cantidades = request.form.getlist("cantidad[]")

        if not casa_id or not fecha_str:
            flash("Casa y fecha son obligatorios", "error")
            return redirect(url_for("visits.crear_visit"))

        # Validar que la visita no sea anterior al inicio del cliente
        if casa_id:
            casa_check = Casa.query.get(casa_id)
            if casa_check and casa_check.fecha_creacion:
                inicio = casa_check.fecha_creacion.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
                visita_inicio_mes = fecha_obj.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
                if visita_inicio_mes < inicio:
                    meses = ['enero','febrero','marzo','abril','mayo','junio',
                             'julio','agosto','septiembre','octubre','noviembre','diciembre']
                    desde = f"{meses[casa_check.fecha_creacion.month-1].capitalize()} {casa_check.fecha_creacion.year}"
                    flash(f"❌ No podés cargar visitas anteriores al inicio del cliente ({desde}).", "error")
                    return redirect(url_for("visits.crear_visit"))

        items_serv = serv_svc.items_desde_form(request.form)
        errores_serv = serv_svc.validar(items_serv)
        if errores_serv:
            for e in errores_serv:
                flash(e, "error")
            return redirect(url_for("visits.crear_visit"))

        pares = _pares_productos(product_ids, cantidades)
        promo, n_promo, pares = _resolver_promo(pares, promo_id)

        existente_previa = _visita_duplicada(casa_id, fecha_obj.date(), [p for p, _ in pares])
        es_doble_visita = existente_previa is not None

        # Crear la visita principal
        visit = Visit(
            casa_id=casa_id,
            fecha=fecha_obj,
            observaciones=request.form.get("observaciones", "").strip(),
            promo_id=promo.id if promo else None,
            promo_cantidad=n_promo if promo else 1,
            usuario_id=current_user.id 
        )
        db.session.add(visit)
        db.session.commit()

        _cargar_productos(visit.id, pares, current_user.username)
        serv_svc.guardar_en_visita(visit, items_serv)

        if es_doble_visita:
            if existente_previa.usuario_id == current_user.id:
                msg_usuario = f"cargada 2 veces por {current_user.visible}"
                push_detalle = f"Cargada 2 veces por {current_user.visible}."
            else:
                otro_nombre = existente_previa.usuario.visible if (existente_previa.usuario and existente_previa.usuario.visible) else "otro empleado"
                msg_usuario = f"cargada por {current_user.visible} (ya visitada hoy por {otro_nombre})"
                push_detalle = f"Cargada por {current_user.visible}. Ya existía visita de {otro_nombre}."

            registrar_auditoria(
                current_user.username, 'DOBLE_VISITA_REGISTRADA',
                f"Doble visita en {visit.casa.nombre_formateado()} el {fecha_obj.strftime('%d/%m/%Y')}: {msg_usuario}"
            )
            from app.push_utils import enviar_push_novedades
            enviar_push_novedades(
                f"⚠️ Doble visita: {visit.casa.nombre_formateado()}",
                push_detalle
            )
        else:
            registrar_auditoria(
                current_user.username, 'CREAR_VISITA',
                f"{visit.casa.nombre_formateado()} — {fecha_obj.strftime('%d/%m/%Y')}"
            )
        db.session.commit()

        archivos_subidos = [f for f in request.files.getlist('archivos') if f and f.filename]
        _guardar_media_visita(visit.id, archivos_subidos, current_user.username)

        if visit.observaciones:
            from app.push_utils import enviar_push_novedades
            fotos = [f for f in archivos_subidos if f.content_type and f.content_type.startswith('image/')]
            videos = [f for f in archivos_subidos if f.content_type and f.content_type.startswith('video/')]
            sufijo = ""
            if fotos and videos:
                sufijo = " [foto · video]"
            elif fotos:
                sufijo = " [foto]"
            elif videos:
                sufijo = " [video]"
            enviar_push_novedades(
                f"Nueva novedad: {visit.casa.nombre_formateado()}",
                visit.observaciones + sufijo
            )

        flash("Visita registrada correctamente", "success")
        return redirect(url_for("visits.listar_visits"))
        
    # --- MÉTODO GET: CARGA DE FORMULARIO ---
    # Mostramos todas las casas activas. El POST ya valida que la fecha de visita
    # no sea anterior al inicio del cliente (fecha_creacion).
    casas = Casa.query.filter_by(activo=True).options(
        selectinload(Casa.historial_pausas)
    ).all()
    casas.sort(key=natural_sort_key)

    products = productos_ordenados(current_user)
    promos = Promo.query.filter_by(activo=True).order_by(Promo.nombre).all()

    ultima_visita = Visit.query.filter_by(usuario_id=current_user.id).order_by(Visit.id.desc()).first()

    # Precarga de visitas recientes (hoy y últimos 2 días) para caché offline y chequeo rápido
    desde_recientes = datetime.now() - timedelta(days=2)
    visitas_recientes = Visit.query.filter(
        Visit.fecha >= desde_recientes.date()
    ).filter(
        db.or_(Visit.observaciones == None, ~Visit.observaciones.in_(['[EXTRA_MANUAL]', '[DEUDA_ANTERIOR]']))
    ).options(
        joinedload(Visit.usuario),
        joinedload(Visit.casa),
        selectinload(Visit.productos).joinedload(VisitProduct.product)
    ).order_by(Visit.fecha.desc(), Visit.id.desc()).all()

    visitas_cache_data = []
    for v in visitas_recientes:
        detalles_prod = ", ".join([f"{vp.cantidad:g} {vp.product.nombre}" for vp in v.productos if vp.product])
        usuario_nom = v.usuario.visible if (v.usuario and v.usuario.visible) else "otro empleado"
        visitas_cache_data.append({
            "id": v.id,
            "casa_id": str(v.casa_id),
            "casa_nombre": v.casa.nombre_formateado() if v.casa else f"Casa #{v.casa_id}",
            "fecha": v.fecha.strftime("%Y-%m-%d"),
            "usuario": usuario_nom,
            "productos": detalles_prod or "Sin productos",
            "product_ids": [str(vp.product_id) for vp in v.productos],
            "observaciones": v.observaciones or ""
        })

    return render_template(
        "visits/create.html",
        casas=casas,
        products=products,
        promos=promos,
        ultima_visita=ultima_visita,
        visitas_recientes_json=json.dumps(visitas_cache_data),
        servicios=serv_svc.catalogo_activo(),
        promos_auto=promo_svc.promos_auto()
    )

MOTIVOS_FOTO = {
    'consigna': 'No cumple con la consigna',
    'equivocada': 'La foto está equivocada',
    'mal': 'Se ve mal (borrosa, oscura o cortada)',
    'otro': 'Otro',
}


def _ajena():
    flash("Solo podés modificar las visitas que cargaste vos.", "error")
    return redirect(url_for("visits.listar_visits"))


def _borrar_archivo(visit_id, nombre):
    import os
    from flask import current_app
    ruta = os.path.join(current_app.static_folder, 'uploads', 'visits', str(visit_id), nombre)
    if os.path.exists(ruta):
        os.remove(ruta)


@visit_bp.route("/delete/<int:id>", methods=["POST"])
@login_required
def eliminar_visit(id):
    visit = Visit.query.get_or_404(id)
    if not current_user.puede_editar(visit):
        return _ajena()
    
    if is_mes_cerrado(visit.fecha.month, visit.fecha.year):
        flash("❌ No podés eliminar una visita de un mes cerrado.", "error")
        return redirect(url_for("visits.listar_visits"))

    detalle_elim = f"{visit.casa.nombre_formateado()} — {visit.fecha.strftime('%d/%m/%Y')}"
    vps_elim = VisitProduct.query.filter_by(visit_id=id).all()
    for vp in vps_elim:
        mover_stock(vp.product_id, float(vp.cantidad), 'ajuste', current_user.username, motivo='visita eliminada')
        db.session.delete(vp)
    MovimientoStock.query.filter_by(visit_id=id).delete()
    archivos = [m.filename for m in VisitMedia.query.filter_by(visit_id=id)]
    VisitMedia.query.filter_by(visit_id=id).delete()
    db.session.delete(visit)
    registrar_auditoria(current_user.username, 'ELIMINAR_VISITA', detalle_elim)
    db.session.commit()
    for nombre in archivos:
        _borrar_archivo(id, nombre)
    flash("Visita eliminada", "success")
    return redirect(url_for("visits.listar_visits"))

@visit_bp.route("/edit/<int:id>", methods=["GET", "POST"])
@login_required
def editar_visit(id):
    visit = Visit.query.get_or_404(id)
    if not current_user.puede_editar(visit):
        return _ajena()
    
    if is_mes_cerrado(visit.fecha.month, visit.fecha.year):
        flash("🔒 Este mes está cerrado. No se puede editar la visita.", "warning")
        return redirect(url_for("visits.listar_visits"))

    if request.method == "POST":
        nueva_fecha = datetime.strptime(request.form.get("fecha"), '%Y-%m-%d')
        
        if is_mes_cerrado(nueva_fecha.month, nueva_fecha.year):
            flash("❌ No podés mover la visita a un mes que ya está cerrado.", "error")
            return redirect(url_for("visits.listar_visits"))

        nueva_casa_id = request.form.get("casa_id")
        casa_edit = Casa.query.get(nueva_casa_id) if nueva_casa_id else None
        if casa_edit and casa_edit.fecha_creacion:
            inicio_e = casa_edit.fecha_creacion.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
            visita_inicio_mes_e = nueva_fecha.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
            if visita_inicio_mes_e < inicio_e:
                meses_e = ['enero','febrero','marzo','abril','mayo','junio',
                           'julio','agosto','septiembre','octubre','noviembre','diciembre']
                desde_e = f"{meses_e[casa_edit.fecha_creacion.month-1].capitalize()} {casa_edit.fecha_creacion.year}"
                flash(f"❌ No podés mover la visita a antes del inicio del cliente ({desde_e}).", "error")
                return redirect(url_for("visits.listar_visits"))

        previos = {vs.id: float(vs.precio or 0) for vs in visit.servicios}
        items_serv = serv_svc.items_desde_form(request.form)
        errores_serv = serv_svc.validar(items_serv, previos)
        if errores_serv:
            for e in errores_serv:
                flash(e, "error")
            return redirect(url_for("visits.editar_visit", id=id))

        pares = _pares_productos(request.form.getlist("product_id[]"), request.form.getlist("cantidad[]"))
        promo, n_promo, pares = _resolver_promo(pares, request.form.get("promo_id"))

        visit.casa_id = nueva_casa_id
        visit.fecha = nueva_fecha
        visit.observaciones = request.form.get("observaciones", "").strip()
        if visit.promo_id != (promo.id if promo else None):
            visit.promo_foto = None
        visit.promo_id = promo.id if promo else None
        visit.promo_cantidad = n_promo if promo else 1
        
        vps_old = VisitProduct.query.filter_by(visit_id=id).all()
        for vp in vps_old:
            mover_stock(vp.product_id, float(vp.cantidad), 'ajuste', current_user.username, motivo='edición visita')
            db.session.delete(vp)

        _cargar_productos(id, pares, current_user.username)

        for vs in list(visit.servicios):
            visit.servicios.remove(vs)
        db.session.flush()
        serv_svc.guardar_en_visita(visit, items_serv, previos)
        if 'con_ok' in request.form:
            acomp_svc.guardar(visit, request.form.getlist('con'))

        registrar_auditoria(
            current_user.username, 'EDITAR_VISITA',
            f"{visit.casa.nombre_formateado()} — {nueva_fecha.strftime('%d/%m/%Y')}"
        )
        db.session.commit()
        _guardar_media_visita(id, request.files.getlist('archivos'), current_user.username)
        flash("Visita actualizada", "success")
        return redirect(url_for("visits.listar_visits"))
        
    casas = Casa.query.filter_by(activo=True).all()
    casas.sort(key=natural_sort_key)
    q_edit = Product.query.filter_by(activo=True)
    if current_user.username != 'root':
        q_edit = q_edit.filter(db.func.lower(Product.nombre) != 'deuda')
    products = q_edit.all()
    promos = Promo.query.filter_by(activo=True).all()
    return render_template("visits/edit.html", visit=visit, motivos_foto=MOTIVOS_FOTO, casas=casas, products=products, promos=promos,
                           equipos=acomp_svc.opciones(visit.usuario_id, visit.equipo_id),
                           acompanantes=[a.user_id for a in visit.acompanantes],
                           servicios=serv_svc.catalogo_activo())

@visit_bp.route("/detalle/<int:id>")
@login_required
def detalle_visit(id):
    visit = Visit.query.get_or_404(id)
    from app.services.fotos import numeros
    return render_template("visits/detalle.html", visit=visit, motivos_foto=MOTIVOS_FOTO, numero_foto=numeros(visit.media))


ALLOWED_FOTO = {'jpg', 'jpeg', 'png', 'gif', 'webp', 'heic'}
ALLOWED_VIDEO = {'mp4', 'mov', 'avi', 'webm', 'mkv'}

def _ext(filename):
    return filename.rsplit('.', 1)[-1].lower() if '.' in filename else ''

def _guardar_media_visita(visit_id, files, username):
    import uuid, os
    from flask import current_app
    from app.models.visit_media import VisitMedia
    for f in files:
        if not f or not f.filename:
            continue
        ext = _ext(f.filename)
        if ext in ALLOWED_FOTO:
            tipo = 'foto'
        elif ext in ALLOWED_VIDEO:
            tipo = 'video'
        else:
            continue
        upload_dir = os.path.join(current_app.static_folder, 'uploads', 'visits', str(visit_id))
        os.makedirs(upload_dir, exist_ok=True)
        filename = f"{uuid.uuid4().hex}.{ext}"
        f.save(os.path.join(upload_dir, filename))
        db.session.add(VisitMedia(visit_id=visit_id, filename=filename, tipo=tipo, subido_por=username))
    db.session.commit()

@visit_bp.route("/detalle/<int:id>/media/upload", methods=["POST"])
@login_required
def upload_media(id):
    if not current_user.puede_editar(Visit.query.get_or_404(id)):
        return _ajena()
    _guardar_media_visita(id, request.files.getlist('archivos'), current_user.username)
    return redirect(url_for("visits.detalle_visit", id=id))


@visit_bp.route("/detalle/<int:visit_id>/media/<int:media_id>/delete", methods=["POST"])
@login_required
def delete_media(visit_id, media_id):
    media = VisitMedia.query.filter_by(id=media_id, visit_id=visit_id).first()
    if not media:
        return jsonify(ok=False, mensaje="Esa foto ya no está. Recargá la página."), 404
    visit = media.visit
    if not current_user.puede_editar(visit):
        return jsonify(ok=False, mensaje="Solo podés borrar fotos de las visitas que cargaste vos."), 403
    d = request.get_json(silent=True) or {}
    motivo = MOTIVOS_FOTO.get(d.get('motivo'))
    if d.get('motivo') == 'otro':
        motivo = ' '.join(str(d.get('detalle') or '').split())[:200]
    if not motivo:
        return jsonify(ok=False, mensaje="Falta el motivo."), 400

    momento = {'antes': 'de antes', 'despues': 'de después', 'motor': 'del motor'}.get(media.momento, '')
    que = 'Video' if media.tipo == 'video' else f"Foto {momento}".strip()
    registrar_auditoria(
        current_user.username, 'BORRAR_FOTO',
        f"{visit.casa.nombre_formateado()} — {visit.fecha.strftime('%d/%m/%Y')}: {que}"
        f"{f', subida por {media.subido_por}' if media.subido_por else ''}. Motivo: {motivo}"
    )
    nombre = media.filename
    db.session.delete(media)
    db.session.commit()
    _borrar_archivo(visit_id, nombre)
    return jsonify(ok=True)

@visit_bp.route("/sync-offline", methods=["POST"])
@csrf.exempt
@login_required
def sync_offline():
    data = request.get_json(silent=True)  # sin force: exigir JSON impide que otra página mande visitas
    if not data:
        return jsonify({"ok": False, "error": "no data"}), 400

    fecha_str = data.get("fecha")
    casa_id = data.get("casa_id")
    if not fecha_str or not casa_id:
        return jsonify({"ok": False, "error": "missing fields"}), 400

    try:
        fecha_obj = datetime.strptime(fecha_str, '%Y-%m-%d')
    except ValueError:
        return jsonify({"ok": False, "error": "invalid date"}), 400

    if is_mes_cerrado(fecha_obj.month, fecha_obj.year):
        return jsonify({"ok": False, "error": "mes_cerrado"}), 409

    client_uuid = data.get("client_uuid")
    if client_uuid:
        if client_uuid in _PROCESSED_OFFLINE_UUIDS:
            return jsonify({"ok": True, "visit_id": _PROCESSED_OFFLINE_UUIDS[client_uuid], "already_synced": True})
        audit = AuditoriaLog.query.filter(
            AuditoriaLog.detalle.contains(f"[uuid:{client_uuid}]")
        ).first()
        if audit:
            return jsonify({"ok": True, "already_synced": True})

    # Deduplicación contra ráfagas o reintentos rápidos (< 30 segundos)
    ahora_ts = time.time()
    key_reciente = (current_user.id, int(casa_id), fecha_str)
    if key_reciente in _PROCESSED_OFFLINE_RECENT:
        if ahora_ts - _PROCESSED_OFFLINE_RECENT[key_reciente] < 30:
            return jsonify({"ok": True, "already_synced": True})

    # Reservamos el timestamp inmediatamente para evitar condiciones de carrera concurrentes
    _PROCESSED_OFFLINE_RECENT[key_reciente] = ahora_ts

    items_serv = data.get("servicios") or []
    if serv_svc.validar(items_serv):
        _PROCESSED_OFFLINE_RECENT.pop(key_reciente, None)
        return jsonify({"ok": False, "error": "servicio_sin_precio"}), 400

    prods_data = data.get("productos") or []
    pares = _pares_productos([p.get("product_id") for p in prods_data], [p.get("cantidad") for p in prods_data])
    promo, n_promo, pares = _resolver_promo(pares, data.get("promo_id"))

    existente_previa = _visita_duplicada(casa_id, fecha_obj.date(), [p for p, _ in pares])
    es_doble_visita = existente_previa is not None

    visit = Visit(
        casa_id=casa_id,
        fecha=fecha_obj,
        observaciones=data.get("observaciones", "").strip(),
        promo_id=promo.id if promo else None,
        promo_cantidad=n_promo if promo else 1,
        usuario_id=current_user.id
    )
    db.session.add(visit)
    db.session.commit()

    _cargar_productos(visit.id, pares, current_user.username)
    serv_svc.guardar_en_visita(visit, items_serv)
    db.session.commit()

    _PROCESSED_OFFLINE_RECENT[key_reciente] = ahora_ts
    if client_uuid:
        _PROCESSED_OFFLINE_UUIDS[client_uuid] = visit.id

    uuid_tag = f" [uuid:{client_uuid}]" if client_uuid else ""
    if es_doble_visita:
        if existente_previa.usuario_id == current_user.id:
            msg_usuario = f"cargada 2 veces por {current_user.visible}"
            push_detalle = f"Cargada 2 veces por {current_user.visible}."
        else:
            otro_user_nombre = existente_previa.usuario.visible if (existente_previa.usuario and existente_previa.usuario.visible) else "otro empleado"
            msg_usuario = f"cargada por {current_user.visible} (ya visitada hoy por {otro_user_nombre})"
            push_detalle = f"Cargada por {current_user.visible}. Ya existía visita de {otro_user_nombre}."

        registrar_auditoria(
            current_user.username,
            'DOBLE_VISITA_REGISTRADA',
            f"Doble visita en {visit.casa.nombre_formateado()} el {fecha_obj.strftime('%d/%m/%Y')}: {msg_usuario}{uuid_tag}"
        )
        from app.push_utils import enviar_push_novedades
        enviar_push_novedades(
            f"⚠️ Doble visita: {visit.casa.nombre_formateado()}",
            push_detalle
        )
    else:
        registrar_auditoria(current_user.username, 'CREAR_VISITA_OFFLINE',
            f"{visit.casa.nombre_formateado()} — {fecha_obj.strftime('%d/%m/%Y')}{uuid_tag}")

    if visit.observaciones and not es_doble_visita:
        from app.push_utils import enviar_push_novedades
        enviar_push_novedades(
            f"Nueva novedad: {visit.casa.nombre_formateado()}",
            visit.observaciones
        )

    return jsonify({"ok": True, "visit_id": visit.id, "doble_visita": es_doble_visita})


@visit_bp.route("/check_duplicate")
@login_required
def check_duplicate():
    casa_id = request.args.get('casa_id')
    fecha = request.args.get('fecha')
    
    if not casa_id or not fecha:
        return jsonify({"exists": False})

    # Buscamos si existe una visita para esa casa en esa fecha exacta
    # Nota: Filtramos para que NO tome como duplicado un [EXTRA_MANUAL] o [DEUDA_ANTERIOR] 
    # ya que eso sí podría convivir con una visita real.
    ids = [p for p in (request.args.get('product_ids') or '').split(',') if p]
    existente = _visita_duplicada(casa_id, fecha, ids)

    if existente:
        detalles_prod = ", ".join([f"{vp.cantidad:g} {vp.product.nombre}" for vp in existente.productos if vp.product])
        usuario_nom = existente.usuario.visible if (existente.usuario and existente.usuario.visible) else "otro empleado"
        detalles_txt = f"Cargada por: {usuario_nom}\nProductos: {detalles_prod or 'Sin productos'}\nObservaciones: {existente.observaciones or 'Ninguna'}"
        return jsonify({
            "exists": True,
            "detalles": detalles_txt,
            "usuario": usuario_nom,
            "productos": detalles_prod or "Sin productos",
            "product_ids": [str(vp.product_id) for vp in existente.productos],
            "observaciones": existente.observaciones or ""
        })
    
    return jsonify({"exists": False})


@visit_bp.route("/api/recent-today")
@login_required
def api_recent_today():
    desde = datetime.now() - timedelta(days=2)
    visitas = Visit.query.filter(
        Visit.fecha >= desde.date()
    ).filter(
        db.or_(Visit.observaciones == None, ~Visit.observaciones.in_(['[EXTRA_MANUAL]', '[DEUDA_ANTERIOR]']))
    ).options(
        joinedload(Visit.usuario),
        joinedload(Visit.casa),
        selectinload(Visit.productos).joinedload(VisitProduct.product)
    ).order_by(Visit.fecha.desc(), Visit.id.desc()).all()

    data = []
    for v in visitas:
        detalles_prod = ", ".join([f"{vp.cantidad:g} {vp.product.nombre}" for vp in v.productos if vp.product])
        usuario_nom = v.usuario.visible if (v.usuario and v.usuario.visible) else "otro empleado"
        data.append({
            "id": v.id,
            "casa_id": str(v.casa_id),
            "casa_nombre": v.casa.nombre_formateado() if v.casa else f"Casa #{v.casa_id}",
            "fecha": v.fecha.strftime("%Y-%m-%d"),
            "usuario": usuario_nom,
            "productos": detalles_prod or "Sin productos",
            "product_ids": [str(vp.product_id) for vp in v.productos],
            "observaciones": v.observaciones or ""
        })

    return jsonify({"ok": True, "visitas": data})
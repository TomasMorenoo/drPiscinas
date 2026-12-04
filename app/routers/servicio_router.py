from flask import Blueprint, render_template, request, redirect, url_for, flash
from flask_login import login_required, current_user
from app.decorators import admin_required
from app import db
from app.models.servicio import Servicio
from app.services.servicios import _parse, buscar_similar
from app.utils import registrar_auditoria

servicio_bp = Blueprint("servicios", __name__, url_prefix="/servicios")


@servicio_bp.route("/")
@login_required
@admin_required
def listar_servicios():
    servicios = Servicio.query.filter_by(eliminado=False).order_by(Servicio.activo.desc(), Servicio.nombre).all()
    return render_template("servicios/list.html", servicios=servicios)


@servicio_bp.route("/create", methods=["POST"])
@login_required
@admin_required
def crear_servicio():
    nombre = request.form.get("nombre", "").strip()
    if not nombre:
        flash("El nombre es obligatorio", "error")
        return redirect(url_for("servicios.listar_servicios"))
    existente = buscar_similar(nombre)
    if existente:
        flash(f"Ya existe un servicio llamado {existente.nombre}.", "error")
        return redirect(url_for("servicios.listar_servicios"))
    s = Servicio(nombre=nombre, precio=_parse(request.form.get("precio")))
    db.session.add(s)
    registrar_auditoria(current_user.username, 'CREAR_SERVICIO', nombre)
    db.session.commit()
    flash("Servicio creado", "success")
    return redirect(url_for("servicios.listar_servicios"))


@servicio_bp.route("/edit/<int:id>", methods=["POST"])
@login_required
@admin_required
def editar_servicio(id):
    s = Servicio.query.get_or_404(id)
    nombre = request.form.get("nombre", "").strip()
    if not nombre:
        flash("El nombre es obligatorio", "error")
        return redirect(url_for("servicios.listar_servicios"))
    existente = buscar_similar(nombre)
    if existente and existente.id != s.id:
        flash(f"Ya existe un servicio llamado {existente.nombre}.", "error")
        return redirect(url_for("servicios.listar_servicios"))
    s.nombre = nombre
    s.precio = _parse(request.form.get("precio"))
    registrar_auditoria(current_user.username, 'EDITAR_SERVICIO', nombre)
    db.session.commit()
    flash("Servicio actualizado", "success")
    return redirect(url_for("servicios.listar_servicios"))


@servicio_bp.route("/toggle/<int:id>", methods=["POST"])
@login_required
@admin_required
def toggle_servicio(id):
    s = Servicio.query.get_or_404(id)
    s.activo = not s.activo
    db.session.commit()
    return redirect(url_for("servicios.listar_servicios"))


@servicio_bp.route("/delete/<int:id>", methods=["POST"])
@login_required
@admin_required
def eliminar_servicio(id):
    s = Servicio.query.get_or_404(id)
    s.eliminado = True
    s.activo = False
    registrar_auditoria(current_user.username, 'ELIMINAR_SERVICIO', s.nombre)
    db.session.commit()
    flash("Servicio quitado. El historial de visitas se conserva.", "success")
    return redirect(url_for("servicios.listar_servicios"))

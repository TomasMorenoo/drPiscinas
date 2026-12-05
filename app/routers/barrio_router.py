from flask import Blueprint, render_template, request, redirect, url_for, flash
from flask_login import login_required, current_user
from app.decorators import admin_required
from app import db
from app.models.barrio import Barrio
from app.models.country import Country
from app.models.configuracion import Configuracion
from app.greenville import es_greenville
from app.utils import registrar_auditoria
import re

barrio_bp = Blueprint("barrio", __name__, url_prefix="/barrios")


def _nombre_barrio(nombre, country):
    nombre = (nombre or "").strip()
    if es_greenville(country.nombre):
        nombre = nombre.upper()
        if not re.fullmatch(r"[A-Z]", nombre):
            return None, "En Greenville el barrio debe ser una sola letra, por ejemplo A."
    return nombre, None

@barrio_bp.route("/")
@login_required
@admin_required
def listar_barrios():
    ver_eliminados = request.args.get("eliminados") == "1"
    barrios = Barrio.query.join(Country).filter(Barrio.activo.is_(not ver_eliminados)).order_by(Country.nombre, Barrio.nombre).all()
    n_eliminados = Barrio.query.filter_by(activo=False).count()
    return render_template("barrios/list.html", barrios=barrios, ver_eliminados=ver_eliminados, n_eliminados=n_eliminados)

@barrio_bp.route("/create", methods=["GET", "POST"])
@login_required
@admin_required
def crear_barrio():
    if request.method == "POST":
        nombre = request.form.get("nombre")
        country_id = request.form.get("country_id")
        
        if not nombre or not country_id:
            flash("Todos los campos son obligatorios", "error")
            return redirect(url_for("barrio.crear_barrio"))
            
        country = Country.query.get(country_id)
        if not country:
            flash("El country seleccionado no es válido.", "error")
            return redirect(url_for("barrio.crear_barrio"))

        nombre, error = _nombre_barrio(nombre, country)
        if error:
            flash(error, "error")
            return redirect(url_for("barrio.crear_barrio"))

        existente = Barrio.query.filter_by(nombre=nombre, country_id=country.id).first()
        if existente:
            if not existente.activo:
                existente.activo = True
                registrar_auditoria(current_user.username, "RESTAURAR_BARRIO", f"Barrio ID {existente.id}: {country.nombre} {nombre}.")
                db.session.commit()
                flash(f"El barrio {nombre} estaba eliminado y se restauró.", "success")
                return redirect(url_for("barrio.listar_barrios"))
            flash("Ese barrio ya existe en el country seleccionado.", "error")
            return redirect(url_for("barrio.crear_barrio"))

        nuevo = Barrio(nombre=nombre, country_id=country.id)
        db.session.add(nuevo)
        db.session.flush()
        registrar_auditoria(
            current_user.username,
            "CREAR_BARRIO",
            f"Barrio ID {nuevo.id}: {country.nombre} {nombre}.",
        )
        db.session.commit()
        flash("Barrio creado exitosamente", "success")
        return redirect(url_for("barrio.listar_barrios"))
        
    countries = Country.query.filter_by(activo=True).order_by(Country.nombre).all()
    return render_template("barrios/create.html", countries=countries)

@barrio_bp.route("/edit/<int:id>", methods=["GET", "POST"])
@login_required
@admin_required
def editar_barrio(id):
    barrio = Barrio.query.get_or_404(id)
    if request.method == "POST":
        country = Country.query.get(request.form.get("country_id"))
        if not country:
            flash("El country seleccionado no es válido.", "error")
            return redirect(url_for("barrio.editar_barrio", id=id))

        nombre, error = _nombre_barrio(request.form.get("nombre"), country)
        if error:
            flash(error, "error")
            return redirect(url_for("barrio.editar_barrio", id=id))

        duplicado = Barrio.query.filter(
            Barrio.id != barrio.id,
            Barrio.nombre == nombre,
            Barrio.country_id == country.id,
        ).first()
        if duplicado:
            flash("Ese barrio ya existe en el country seleccionado.", "error")
            return redirect(url_for("barrio.editar_barrio", id=id))

        anterior = f"{barrio.country.nombre} {barrio.nombre}"
        barrio.nombre = nombre
        barrio.country = country
        registrar_auditoria(
            current_user.username,
            "EDITAR_BARRIO",
            f"Barrio ID {barrio.id}: {anterior} → {country.nombre} {nombre}.",
        )
        db.session.commit()
        flash("Barrio actualizado", "success")
        return redirect(url_for("barrio.listar_barrios"))
        
    countries = Country.query.filter_by(activo=True).order_by(Country.nombre).all()
    return render_template("barrios/create.html", barrio=barrio, countries=countries)

@barrio_bp.route("/restaurar/<int:id>", methods=["POST"])
@login_required
@admin_required
def restaurar_barrio(id):
    barrio = Barrio.query.get_or_404(id)
    if not barrio.country.activo:
        flash(f"Primero restaurá el country {barrio.country.nombre}.", "error")
        return redirect(url_for("barrio.listar_barrios", eliminados=1))
    barrio.activo = True
    registrar_auditoria(current_user.username, "RESTAURAR_BARRIO", f"Barrio ID {barrio.id}: {barrio.country.nombre} {barrio.nombre}.")
    db.session.commit()
    flash(f"Barrio {barrio.nombre} restaurado.", "success")
    return redirect(url_for("barrio.listar_barrios"))

@barrio_bp.route("/delete/<int:id>", methods=["POST"])
@login_required
@admin_required
def eliminar_barrio(id):
    barrio = Barrio.query.get_or_404(id)
    next_url = request.form.get("next") or url_for("barrio.listar_barrios")
    desc = f"Barrio ID {barrio.id}: {barrio.country.nombre} {barrio.nombre}"
    activas = sum(1 for c in barrio.casas if c.activo)
    if activas:
        flash(f"No se puede eliminar el barrio {barrio.nombre}: tiene {activas} cliente(s) activo(s). Dalos de baja primero.", "error")
        return redirect(next_url)
    if barrio.casas:
        barrio.activo = False
        registrar_auditoria(current_user.username, "ELIMINAR_BARRIO", f"{desc} (oculto, conserva historial).")
        db.session.commit()
        flash(f"Barrio {barrio.nombre} eliminado. Su historial se conserva.", "success")
        return redirect(next_url)
    registrar_auditoria(current_user.username, "ELIMINAR_BARRIO", f"{desc}.")
    db.session.delete(barrio)
    db.session.commit()
    flash(f"Barrio {barrio.nombre} eliminado.", "success")
    return redirect(next_url)

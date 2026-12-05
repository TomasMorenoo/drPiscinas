from flask import Blueprint, render_template, request, redirect, url_for, flash
from flask_login import login_required, current_user
from app.decorators import admin_required
from app import db
from app.models.country import Country
from app.models.configuracion import Configuracion
from app.utils import registrar_auditoria

country_bp = Blueprint("country", __name__, url_prefix="/countries")

@country_bp.route("/")
@login_required
@admin_required
def listar_countries():
    ver_eliminados = request.args.get("eliminados") == "1"
    countries = Country.query.filter_by(activo=not ver_eliminados).order_by(Country.nombre).all()
    n_eliminados = Country.query.filter_by(activo=False).count()
    return render_template("countries/list.html", countries=countries, ver_eliminados=ver_eliminados, n_eliminados=n_eliminados)


@country_bp.route("/create", methods=["GET", "POST"])
@login_required
@admin_required
def crear_country():
    if request.method == "POST":
        nombre = request.form.get("nombre")
        if not nombre:
            flash("El nombre es obligatorio", "error")
            return redirect(url_for("country.crear_country"))
        
        existente = Country.query.filter(db.func.lower(Country.nombre) == nombre.strip().lower()).first()
        if existente:
            if not existente.activo:
                existente.activo = True
                registrar_auditoria(current_user.username, 'RESTAURAR_COUNTRY', f"{existente.nombre}")
                db.session.commit()
                flash(f"{existente.nombre} estaba eliminado y se restauró.", "success")
            else:
                flash("Ese country ya existe.", "error")
            return redirect(url_for("country.listar_countries"))
        nuevo = Country(nombre=nombre)
        db.session.add(nuevo)
        db.session.commit()
        registrar_auditoria(current_user.username, 'CREAR_COUNTRY', f"{nombre}")
        db.session.commit()
        flash("Country creado exitosamente", "success")
        return redirect(url_for("country.listar_countries"))
    return render_template("countries/create.html")

@country_bp.route("/edit/<int:id>", methods=["GET", "POST"])
@login_required
@admin_required
def editar_country(id):
    country = Country.query.get_or_404(id)
    if request.method == "POST":
        nombre = request.form.get("nombre")
        if nombre:
            nombre_anterior = country.nombre
            country.nombre = nombre
            db.session.commit()
            registrar_auditoria(current_user.username, 'EDITAR_COUNTRY', f"{nombre_anterior} → {nombre}")
            db.session.commit()
            flash("Country actualizado", "success")
            return redirect(url_for("country.listar_countries"))
    return render_template("countries/create.html", country=country)

@country_bp.route("/restaurar/<int:id>", methods=["POST"])
@login_required
@admin_required
def restaurar_country(id):
    country = Country.query.get_or_404(id)
    country.activo = True
    registrar_auditoria(current_user.username, 'RESTAURAR_COUNTRY', f"{country.nombre}")
    db.session.commit()
    flash(f"{country.nombre} restaurado.", "success")
    return redirect(url_for("country.listar_countries"))

@country_bp.route("/delete/<int:id>", methods=["POST"])
@login_required
@admin_required
def eliminar_country(id):
    country = Country.query.get_or_404(id)
    nombre = country.nombre
    activas = sum(1 for c in country.casas if c.activo)
    if activas:
        flash(f"No se puede eliminar {nombre}: tiene {activas} cliente(s) activo(s). Dalos de baja primero.", "error")
        return redirect(url_for("country.listar_countries"))
    if country.casas or country.barrios:
        country.activo = False
        for b in country.barrios:
            b.activo = False
        registrar_auditoria(current_user.username, 'ELIMINAR_COUNTRY', f"{nombre} (oculto, conserva historial)")
        db.session.commit()
        flash(f"{nombre} eliminado. Su historial se conserva.", "success")
        return redirect(url_for("country.listar_countries"))
    db.session.delete(country)
    registrar_auditoria(current_user.username, 'ELIMINAR_COUNTRY', f"{nombre}")
    db.session.commit()
    flash(f"{nombre} eliminado.", "success")
    return redirect(url_for("country.listar_countries"))

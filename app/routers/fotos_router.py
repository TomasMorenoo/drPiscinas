from datetime import date
from flask import Blueprint, abort, flash, redirect, render_template, request, send_file, url_for
from flask_login import login_required
from app.decorators import fotos_required
from app.models.casa import Casa
from app.services import fotos as svc

fotos_bp = Blueprint("fotos", __name__, url_prefix="/fotos")


def _dia():
    try:
        return date.fromisoformat(request.args["dia"]) if request.args.get("dia") else None
    except ValueError:
        abort(404)


@fotos_bp.route("/")
@login_required
@fotos_required
def index():
    dias = svc.dias()
    dia = _dia() or (dias[0][0] if dias else None)
    fotos = svc.lista(fecha=dia) if dia else []
    return render_template("fotos/index.html", vista='dia', dias=dias, dia=dia, grupos=svc.agrupar(fotos, 'casa'),
                           n_antes_despues=len(svc.antes_y_despues(fotos)))


@fotos_bp.route("/piletas")
@login_required
@fotos_required
def piletas():
    return render_template("fotos/index.html", vista='piletas', piletas=svc.piletas())


@fotos_bp.route("/piletas/<int:casa_id>")
@login_required
@fotos_required
def pileta(casa_id):
    casa = Casa.query.get_or_404(casa_id)
    return render_template("fotos/index.html", vista='pileta', casa=casa, grupos=svc.agrupar(svc.lista(casa_id=casa_id), 'fecha'))


@fotos_bp.route("/descargar")
@login_required
@fotos_required
def descargar():
    dia, casa_id = _dia(), request.args.get("casa", type=int)
    if not dia and not casa_id:
        abort(404)
    fotos = svc.lista(fecha=dia, casa_id=casa_id)
    solo = request.args.get("solo") == "antes-despues"
    if solo:
        fotos = svc.antes_y_despues(fotos)
    archivo = svc.comprimir(fotos, None if dia and casa_id else 'casa' if dia else 'fecha')
    if not archivo:
        flash("Esas fotos ya no están.", "error")
        return redirect(url_for("fotos.index"))
    partes = ["Fotos antes y después" if solo else "Fotos"] + ([svc._limpio(fotos[0]['casa'])] if casa_id else []) + ([dia.strftime('%d-%m-%Y')] if dia else [])
    return send_file(archivo, mimetype="application/zip", as_attachment=True, download_name=" ".join(partes) + ".zip")

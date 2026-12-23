import json
from flask import Blueprint, current_app, jsonify, render_template, request
from flask_login import current_user, login_required
from flask_wtf.csrf import generate_csrf
from app import db
from app.services import recorrido as svc

recorrido_bp = Blueprint("recorrido", __name__, url_prefix="/recorrido")


@recorrido_bp.route("/")
@login_required
def index():
    return render_template("recorrido/index.html", datos=svc.datos(current_user))


@recorrido_bp.route("/estado")
@login_required
def estado():
    return jsonify(ok=True, csrf=generate_csrf(), user_id=current_user.id, datos=svc.datos(current_user))


@recorrido_bp.route("/parada", methods=["POST"])
@login_required
def parada():
    try:
        d = json.loads(request.form['datos'])
        if int(d['user_id']) != current_user.id:
            return jsonify(ok=False, mensaje="Esta visita es de otro usuario."), 409
        fotos = {m: request.files[m].read() for m in ('antes', 'despues') if m in request.files}
        p, nueva = svc.guardar(d, fotos, current_user)
    except svc.ErrorRecorrido as e:
        return jsonify(ok=False, mensaje=str(e)), 409
    except (KeyError, TypeError, ValueError, AttributeError):
        db.session.rollback()
        return jsonify(ok=False, mensaje="La visita tiene datos inválidos."), 400
    try:
        svc.purgar_fotos()
    except Exception:
        db.session.rollback()
        current_app.logger.exception("purga de fotos del recorrido")
    return jsonify(ok=True, nueva=nueva, visit_id=p.visit_id)

import os
import uuid
from flask import Blueprint, current_app, jsonify, request
from flask_login import current_user, login_required
from app import db
from app.models.casa import Casa
from app.models.casa_guia import CasaGuia
from app.utils import registrar_auditoria

guia_bp = Blueprint("guia", __name__, url_prefix="/guia")

TIPOS = {**dict.fromkeys(('jpg', 'jpeg', 'png', 'gif', 'webp'), 'foto'),
         **dict.fromkeys(('mp4', 'mov', 'webm'), 'video'), 'pdf': 'pdf'}
MAX_MB = 100


def _error(mensaje, codigo=400):
    return jsonify(ok=False, mensaje=mensaje), codigo


@guia_bp.route("/<int:casa_id>/subir", methods=["POST"])
@login_required
def subir(casa_id):
    if not current_user.is_admin():
        return _error("Solo el administrador puede cargar la guía.", 403)
    if (request.content_length or 0) > (MAX_MB + 1) * 1024 * 1024:
        return _error(f"El archivo pesa más de {MAX_MB} MB.", 413)
    casa = db.session.get(Casa, casa_id)
    f = request.files.get('archivo')
    if not casa or casa.eliminada or not f or not f.filename:
        return _error("No se recibió ningún archivo.")
    base, ext = os.path.splitext(f.filename)
    ext = ext.lstrip('.').lower()
    if ext not in TIPOS:
        return _error("Ese tipo de archivo no se puede cargar. Usá una foto, un video (MP4 o MOV) o un PDF.")
    nombre = (request.form.get('nombre') or '').strip() or base.strip() or 'Archivo'
    g = CasaGuia(casa_id=casa.id, filename=f"{uuid.uuid4().hex}.{ext}", tipo=TIPOS[ext],
                 nombre=nombre[:150], subido_por=current_user.username)
    destino = os.path.join(current_app.static_folder, g.ruta)
    os.makedirs(os.path.dirname(destino), exist_ok=True)
    f.save(destino)
    try:
        db.session.add(g)
        registrar_auditoria(current_user.username, 'GUIA_CASA', f"{casa.nombre_formateado()}: agregó {g.nombre}")
        db.session.commit()
    except Exception:
        db.session.rollback()
        os.remove(destino)
        raise
    return jsonify(ok=True, item=g.como_dict())


@guia_bp.route("/borrar/<int:id>", methods=["POST"])
@login_required
def borrar(id):
    if not current_user.is_admin():
        return _error("Solo el administrador puede cambiar la guía.", 403)
    g = db.session.get(CasaGuia, id)
    if g:
        ruta = os.path.join(current_app.static_folder, g.ruta)
        casa = db.session.get(Casa, g.casa_id)
        registrar_auditoria(current_user.username, 'GUIA_CASA', f"{casa.nombre_formateado()}: borró {g.nombre}")
        db.session.delete(g)
        db.session.commit()
        if os.path.exists(ruta):
            os.remove(ruta)
    return jsonify(ok=True)

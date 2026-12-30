import json
from datetime import date, datetime
from flask import Blueprint, current_app, flash, jsonify, redirect, render_template, request, url_for
from flask_login import current_user, login_required
from flask_wtf.csrf import generate_csrf
from app import db
from app.decorators import admin_required
from app.models.pendiente import TipoPendiente
from app.services import motivos as motivos_svc, pendientes, recorrido as svc, semana
from app.utils import registrar_auditoria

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
        fotos = {m: request.files[m].read() for m in svc.MOMENTOS if m in request.files}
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


def _accion(f):
    try:
        aviso = f(request.get_json(silent=True) or {})
        db.session.commit()
    except semana.ErrorSemana as e:
        db.session.rollback()
        return jsonify(ok=False, mensaje=str(e), datos=svc.datos(current_user)), 409
    except (KeyError, TypeError, ValueError):
        db.session.rollback()
        return jsonify(ok=False, mensaje="Datos inválidos. Recargá la página."), 400
    return jsonify(ok=True, aviso=aviso, datos=svc.datos(current_user))


def _hoy(d):
    if d['fecha'] != date.today().isoformat():
        raise semana.ErrorSemana("La lista es de otro día. Ya la actualizamos.")
    if semana.cerrado():
        raise semana.ErrorSemana(f"El recorrido de hoy cerró a las {semana.hora_cierre()}:00.")


@recorrido_bp.route("/no-voy", methods=["POST"])
@login_required
def no_voy():
    def f(d):
        _hoy(d)
        _, _, n = semana.falto(date.today(), current_user.id)
        registrar_auditoria(current_user.username, 'FALTA_EMPLEADO',
                            f"{current_user.visible} avisó que no va el {date.today().strftime('%d/%m/%Y')}: {n} casas libres")
        db.session.commit()
        from app.push_utils import enviar_push_novedades
        enviar_push_novedades(f"{current_user.visible} no va hoy", f"{n} casa{'' if n == 1 else 's'} sin atender.")
    return _accion(f)


@recorrido_bp.route("/al-final-voy", methods=["POST"])
@login_required
def al_final_voy():
    def f(d):
        _hoy(d)
        n = semana.deshacer_falta(date.today(), current_user.id)
        registrar_auditoria(current_user.username, 'DESHACER_FALTA',
                            f"{current_user.visible} avisó que va el {date.today().strftime('%d/%m/%Y')}: {n} casas de vuelta")
        db.session.commit()
        from app.push_utils import enviar_push_novedades
        enviar_push_novedades(f"{current_user.visible} al final va hoy", f"Recuperó {n} casa{'' if n == 1 else 's'}.")
    return _accion(f)


@recorrido_bp.route("/agarrar", methods=["POST"])
@login_required
def agarrar():
    def f(d):
        _hoy(d)
        c = semana.agarrar(int(d['casa_id']), current_user, int(d['de']) if d.get('de') else None)
        registrar_auditoria(current_user.username, 'AGARRAR_CASA', f"{c.nombre_formateado()}, {date.today().strftime('%d/%m/%Y')}")
    return _accion(f)


@recorrido_bp.route("/orden", methods=["POST"])
@login_required
def orden():
    return _accion(lambda d: semana.ordenar_dia(
        datetime.strptime(d['dia'], '%Y-%m-%d').date(), current_user.id, [int(c) for c in d['casas']]))


@recorrido_bp.route("/adelantar", methods=["POST"])
@login_required
def adelantar():
    def f(d):
        _hoy(d)
        de = datetime.strptime(d['de_fecha'], '%Y-%m-%d').date()
        ids = d['casas'] if 'casas' in d else [d['casa_id']]
        casas, no = semana.adelantar([int(i) for i in ids], de, current_user)
        for c in casas:
            registrar_auditoria(current_user.username, 'ADELANTAR_CASA', f"{c.nombre_formateado()}, del {de.strftime('%d/%m/%Y')} al {date.today().strftime('%d/%m/%Y')}")
        aviso = (f"{casas[0].nombre_formateado()} pasó" if len(casas) == 1 else f"{len(casas)} casas pasaron") + " a tu recorrido de hoy."
        return aviso + (f" {no} no se {'pudo' if no == 1 else 'pudieron'} pasar: ya no {'estaba' if no == 1 else 'estaban'} ese día." if no else "")
    return _accion(f)


@recorrido_bp.route("/soltar", methods=["POST"])
@login_required
def soltar():
    def f(d):
        _hoy(d)
        c = semana.soltar(int(d['casa_id']), current_user)
        registrar_auditoria(current_user.username, 'SOLTAR_CASA', f"{c.nombre_formateado()}, {date.today().strftime('%d/%m/%Y')}")
    return _accion(f)


@recorrido_bp.route("/empece", methods=["POST"])
@login_required
def empece():
    def f(d):
        _hoy(d)
        return semana.empezar(int(d['casa_id']), current_user)
    return _accion(f)


@recorrido_bp.route("/deje", methods=["POST"])
@login_required
def deje():
    return _accion(lambda d: semana.terminar(int(d['casa_id']), current_user.id))


@recorrido_bp.route("/frenar", methods=["POST"])
@login_required
def frenar():
    def f(d):
        pendientes.frenar(int(d['id']), current_user)
    return _accion(f)


@recorrido_bp.route("/preguntas", methods=["GET", "POST"])
@recorrido_bp.route("/preguntas/<int:id>", methods=["POST"])
@login_required
@admin_required
def preguntas(id=None):
    if request.method == "POST":
        tipo = TipoPendiente.query.get_or_404(id) if id else None
        try:
            if tipo and request.form.get('quitar'):
                tipo.activo = False
                detalle = f"Quitada: {tipo.nombre}"
            else:
                tipo = pendientes.guardar_tipo(request.form.get('nombre'), request.form.get('corte'), tipo)
                detalle = f"{tipo.nombre} / {tipo.corte}"
        except semana.ErrorSemana as e:
            db.session.rollback()
            flash(str(e), "error")
            return redirect(url_for("recorrido.preguntas"))
        registrar_auditoria(current_user.username, 'PREGUNTAS_RECORRIDO', detalle)
        db.session.commit()
        flash("Guardado.", "success")
        return redirect(url_for("recorrido.preguntas"))
    return render_template("recorrido/preguntas.html", tipos=pendientes.tipos(), motivos=motivos_svc.lista())


@recorrido_bp.route("/motivos", methods=["POST"])
@login_required
@admin_required
def motivos():
    viejo, quitar = request.form.get('viejo'), bool(request.form.get('quitar'))
    try:
        if quitar and not viejo:
            raise semana.ErrorSemana("Ese motivo ya no está en la lista.")
        nombre = motivos_svc.guardar(request.form.get('nombre'), viejo, quitar)
    except semana.ErrorSemana as e:
        db.session.rollback()
        flash(str(e), "error")
    else:
        registrar_auditoria(current_user.username, 'MOTIVOS_RECORRIDO',
                            f"Quitado: {viejo}" if quitar else f"{viejo} → {nombre}" if viejo else f"Agregado: {nombre}")
        db.session.commit()
        flash("Guardado.", "success")
    return redirect(url_for("recorrido.preguntas") + "#motivos")

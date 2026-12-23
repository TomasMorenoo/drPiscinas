from datetime import date, datetime, timedelta
from flask import Blueprint, jsonify, render_template, request
from flask_login import current_user, login_required
from app import db
from app.services import semana as svc
from app.utils import registrar_auditoria

semana_bp = Blueprint("semana", __name__, url_prefix="/semana")


@semana_bp.route("/")
@login_required
def index():
    hoy = date.today()
    prox = request.args.get("prox") == "1"
    lunes = svc.lunes_de(hoy) + timedelta(days=7 if prox else 0)
    sel = request.args.get("dia", type=int)
    if sel not in range(7):
        sel = 0 if prox else hoy.weekday()

    admin = current_user.is_admin()
    dias = svc.semana(lunes, None if admin else current_user.id)
    dia = dias[sel]
    gente = svc.personas() if admin else []
    grupos = []
    if admin:
        nombres = {p.id: p.username for p in gente}
        por_user = {}
        for i in dia['items']:
            por_user.setdefault(i['user_id'] if i['user_id'] in nombres else None, []).append(i)
        orden = [None] + [p.id for p in gente]
        grupos = [{'id': u, 'nombre': nombres.get(u, 'Sin asignar'), 'items': por_user[u],
                   'pendientes': sum(not i['hecha'] for i in por_user[u])} for u in orden if u in por_user]
    else:
        nombres = {p.id: p.username for p in svc.personas()}
        if dia['items']:
            grupos = [{'id': current_user.id, 'nombre': 'Tus casas', 'items': dia['items'], 'pendientes': 0}]

    return render_template(
        "semana/index.html", dias=dias, dia=dia, sel=sel, prox=prox, hoy=hoy, lunes=lunes,
        domingo=lunes + timedelta(days=6), admin=admin, gente=gente, grupos=grupos, nombres=nombres,
        sin_dia=[c for c in svc.casas_vigentes() if not svc.dias_de(c)] if admin else [],
        dias_nombres=svc.DIAS,
        mias_hoy=dia['fecha'] == hoy and any(i['user_id'] == current_user.id and not i['hecha'] for i in dia['items']),
    )


def _accion(f):
    if not current_user.is_admin():
        return jsonify(ok=False, mensaje="Solo el administrador puede asignar."), 403
    try:
        mensaje = f(request.get_json(silent=True) or {})
        db.session.commit()
        return jsonify(ok=True, mensaje=mensaje)
    except svc.ErrorSemana as e:
        db.session.rollback()
        return jsonify(ok=False, mensaje=str(e)), 400
    except (KeyError, TypeError, ValueError):
        db.session.rollback()
        return jsonify(ok=False, mensaje="Datos inválidos. Recargá la página."), 400


def _plural(n):
    return f"{n} casa{'' if n == 1 else 's'}"


def _fecha(d):
    return datetime.strptime(d['fecha'], '%Y-%m-%d').date()


@semana_bp.route("/asignar", methods=["POST"])
@login_required
def asignar():
    def f(d):
        dia = int(d['dia'])
        casas, persona = svc.asignar([int(i) for i in d['casas']], dia, int(d['user_id']) if d.get('user_id') else None)
        quien = persona.username if persona else 'sin asignar'
        registrar_auditoria(current_user.username, 'ASIGNAR_CASAS',
                            f"{svc.DIAS[dia]} → {quien}: {', '.join(c.nombre_formateado() for c in casas)}")
        return f"{_plural(len(casas))} de los {svc.DIAS[dia].lower()}: {quien}."
    return _accion(f)


@semana_bp.route("/orden", methods=["POST"])
@login_required
def orden():
    def f(d):
        svc.ordenar(int(d['dia']), int(d['user_id']), [int(i) for i in d['casas']])
        return "Orden guardado."
    return _accion(f)


@semana_bp.route("/dias", methods=["POST"])
@login_required
def dias():
    def f(d):
        casa, persona = svc.poner_dias(int(d['casa']), [int(x) for x in d['dias']],
                                       int(d['user_id']) if d.get('user_id') else None)
        txt = ', '.join(svc.DIAS[x] for x in svc.dias_de(casa)) + (f" ({persona.username})" if persona else '')
        registrar_auditoria(current_user.username, 'DIAS_VISITA', f"{casa.nombre_formateado()}: {txt}")
        return f"{casa.nombre_formateado()}: {txt}."
    return _accion(f)


@semana_bp.route("/falto", methods=["POST"])
@login_required
def falto():
    def f(d):
        fecha = _fecha(d)
        ausente, van, n = svc.falto(fecha, int(d['user_id']), [int(x) for x in d['van']])
        nombres = ', '.join(p.username for p in van)
        registrar_auditoria(current_user.username, 'FALTA_EMPLEADO',
                            f"{ausente.username} faltó el {fecha.strftime('%d/%m/%Y')}: {_plural(n)} → {nombres}")
        return f"{_plural(n)} de {ausente.username} pasaron a {nombres}, solo por ese día."
    return _accion(f)


@semana_bp.route("/deshacer-falta", methods=["POST"])
@login_required
def deshacer_falta():
    def f(d):
        fecha = _fecha(d)
        uid = int(d['user_id'])
        n = svc.deshacer_falta(fecha, uid)
        nombre = next((p.username for p in svc.personas() if p.id == uid), str(uid))
        registrar_auditoria(current_user.username, 'DESHACER_FALTA',
                            f"{nombre}, {fecha.strftime('%d/%m/%Y')}: {_plural(n)} de vuelta")
        return f"{nombre} recuperó sus casas."
    return _accion(f)

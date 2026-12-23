from datetime import date, datetime, timedelta
from flask import Blueprint, jsonify, render_template, request
from flask_login import current_user, login_required
from app import db
from app.decorators import admin_required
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
    gente = svc.personas()
    if admin:
        grupos = _grupos(dia, gente)
    else:
        grupos = [{'id': current_user.id, 'nombre': 'Tus casas', 'items': dia['items']}] if dia['items'] else []

    return render_template(
        "semana/index.html", dias=dias, dia=dia, sel=sel, prox=prox, hoy=hoy, lunes=lunes,
        domingo=lunes + timedelta(days=6), admin=admin, grupos=grupos, nombres={p.id: p.username for p in gente},
    )


def _grupos(dia, gente):
    nombres = {p.id: p.username for p in gente}
    por_user = {}
    for i in dia['items']:
        por_user.setdefault(i['user_id'] if i['user_id'] in nombres else None, []).append(i)
    return [{'id': u, 'nombre': nombres.get(u, 'Sin asignar'), 'items': por_user[u],
             'pendientes': sum(not i['hecha'] for i in por_user[u])}
            for u in [None] + [p.id for p in gente] if u in por_user]


@semana_bp.route("/casas")
@login_required
@admin_required
def casas():
    hoy = date.today()
    gente = svc.personas()
    nombres = {p.id: p.username for p in gente}
    sel = request.args.get("dia", type=int)
    ctx = dict(gente=gente, nombres=nombres, hoy=hoy, dias_nombres=svc.DIAS, sel=None, dia=None)
    if sel in range(7):
        fecha = hoy + timedelta(days=(sel - hoy.weekday()) % 7)
        dia = svc.semana(svc.lunes_de(fecha))[sel]
        return render_template("semana/asignar.html", **{**ctx, 'sel': sel, 'dia': dia, 'grupos': _grupos(dia, gente)})

    fijas = svc.quien_va()
    zonas, total, sin_dia, sin_persona = {}, 0, 0, 0
    for casa in svc.casas_vigentes():
        dias = [(d, u if u in nombres else None) for d in svc.dias_de(casa) for u in [fijas.get((casa.id, d))]]
        falta = any(u is None for _, u in dias)
        estado = ['sindia'] if not dias else sorted({str(u) for _, u in dias if u}) + (['falta'] if falta else [])
        total += 1
        sin_dia += not dias
        sin_persona += falta
        zonas.setdefault(casa.country.nombre, []).append({
            'id': casa.id, 'nombre': casa.nombre_formateado(), 'dias': dias,
            'quien': {str(d): u for d, u in dias}, 'estado': ' '.join(estado)})
    return render_template("semana/asignar.html", zonas=[{'nombre': n, 'casas': cs} for n, cs in zonas.items()],
                           total=total, sin_dia=sin_dia, sin_persona=sin_persona, **ctx)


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


@semana_bp.route("/casa", methods=["POST"])
@login_required
def casa():
    def f(d):
        quien = {int(k): int(u) if u else None for k, u in d['dias'].items()}
        c = svc.editar_casa(int(d['casa']), quien)
        nombres = {p.id: p.username for p in svc.personas()}
        txt = ', '.join(f"{svc.DIAS[x]} ({nombres.get(quien[x], 'sin asignar')})" for x in sorted(quien)) or 'sin día'
        registrar_auditoria(current_user.username, 'DIAS_VISITA', f"{c.nombre_formateado()}: {txt}")
        return f"{c.nombre_formateado()}: {txt}."
    return _accion(f)


@semana_bp.route("/varias", methods=["POST"])
@login_required
def varias():
    def f(d):
        u = d.get('user_id')
        dias = [int(x) for x in d['dias']]
        cs, persona = svc.editar_varias([int(i) for i in d['casas']], dias, u if u == 'igual' else int(u) if u else None)
        partes = [', '.join(svc.DIAS[x] for x in sorted(set(dias)))] if dias else []
        if u != 'igual':
            partes.append(persona.username if persona else 'sin asignar')
        txt = ' → '.join(partes)
        registrar_auditoria(current_user.username, 'ASIGNAR_CASAS', f"{txt}: {', '.join(c.nombre_formateado() for c in cs)}")
        return f"{_plural(len(cs))}: {txt}."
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

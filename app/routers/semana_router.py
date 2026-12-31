from datetime import date, datetime, timedelta
from flask import Blueprint, jsonify, redirect, render_template, request, url_for
from flask_login import current_user, login_required
from app import db
from app.decorators import admin_required
from app.services import dias_libres, equipos as svc_equipos, rotacion, semana as svc, sin_hacer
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

    dias = [d for d in svc.semana(lunes) if d['dia'] < 5 or d['total']]
    dia = next((d for d in dias if d['dia'] == sel), dias[-1])
    gente = svc.personas()

    return render_template(
        "semana/index.html", dias=dias, dia=dia, sel=dia['dia'], prox=prox, hoy=hoy, lunes=lunes, gente=gente,
        hasta=dias[-1]['fecha'], grupos=_grupos(dia, gente), nombres={p.id: p.visible for p in gente},
        colores=svc.colores(), iniciales=svc.iniciales,
    )


def _grupos(dia, gente):
    nombres = {p.id: p.visible for p in gente}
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
    sel = request.args.get("dia", type=int)
    if sel in range(7):
        return redirect(url_for("semana.index", dia=sel, prox=1 if sel < date.today().weekday() else None))
    gente = svc.personas()
    nombres = {p.id: p.visible for p in gente}
    zonas, cuentas, total, sin_dia = {}, {}, 0, 0
    pedidas, ultimas = rotacion.pendientes(), rotacion.ultimas()
    equipos = [{'id': e.id, 'nombre': e.nombre, 'gente': [p for p in gente if p.equipo_id == e.id],
                'pedida': pedidas.get(e.id), 'ultima': ultimas.get(e.id)} for e in svc_equipos.activos()]
    equipos = [e for e in equipos if e['gente']]
    en_equipo = {p.id for e in equipos for p in e['gente']}
    for casa in svc.casas_vigentes():
        dias = svc.dias_de(casa)
        dueno = casa.empleado_id if casa.empleado_id in nombres else None
        cuentas[dueno] = cuentas.get(dueno, 0) + 1
        total += 1
        sin_dia += not dias
        zonas.setdefault(casa.country.nombre, []).append(
            {'id': casa.id, 'nombre': casa.nombre_formateado(), 'dias': dias, 'dueno': dueno, 'equipo': casa.equipo_id})
    return render_template("semana/asignar.html", zonas=[{'nombre': n, 'casas': cs} for n, cs in zonas.items()],
                           equipos=equipos, sueltos=[p for p in gente if p.id not in en_equipo], rotacion_texto=rotacion.texto,
                           nombres_equipos={e.id: e.nombre for e in svc_equipos.activos()}, cuentas=cuentas, total=total, sin_dia=sin_dia, sin_persona=cuentas.get(None, 0),
                           gente=gente, nombres=nombres, dias_nombres=svc.DIAS, colores=svc.colores(), iniciales=svc.iniciales)


def _accion(f):
    if not current_user.is_admin():
        return jsonify(ok=False, mensaje="Solo el administrador puede asignar."), 403
    try:
        mensaje = f(request.get_json(silent=True) or {})
        db.session.commit()
        return jsonify(ok=True, mensaje=mensaje)
    except (svc.ErrorSemana, dias_libres.ErrorDias) as e:
        db.session.rollback()
        return jsonify(ok=False, mensaje=str(e)), 400
    except (KeyError, TypeError, ValueError):
        db.session.rollback()
        return jsonify(ok=False, mensaje="Datos inválidos. Recargá la página."), 400


def _plural(n):
    return f"{n} casa{'' if n == 1 else 's'}"


def _fecha(d, clave='fecha'):
    return datetime.strptime(d[clave], '%Y-%m-%d').date()


@semana_bp.route("/libres")
@login_required
@admin_required
def libres():
    return render_template("semana/libres.html", proximos=dias_libres.proximos(), feriados=dias_libres.feriados_que_siguen(),
                           nombres=svc.DIAS, hoy=date.today())


@semana_bp.route("/libres", methods=["POST"])
@login_required
def guardar_libres():
    def f(d):
        desde, hasta = _fecha(d, 'desde'), _fecha(d, 'hasta')
        txt = desde.strftime('%d/%m') if desde == hasta else f"{desde.strftime('%d/%m')} al {hasta.strftime('%d/%m')}"
        if d['trabaja']:
            dias_libres.trabajar(desde, hasta)
            mensaje = f"Listo. Del {txt} se trabaja." if desde != hasta else f"Listo. El {txt} se trabaja."
        else:
            motivo = dias_libres.marcar(desde, hasta, d.get('motivo'))
            mensaje = f"Listo. {'El' if desde == hasta else 'Del'} {txt} no se trabaja: {motivo}."
        registrar_auditoria(current_user.username, 'DIAS_LIBRES', mensaje[7:])
        return mensaje
    return _accion(f)


@semana_bp.route("/empleado", methods=["POST"])
@login_required
def empleado():
    def f(d):
        persona, nuevas, fuera = svc.asignar(int(d['user_id']), [int(i) for i in d['agregar']], [int(i) for i in d['quitar']])
        partes = [f"{t}: {', '.join(c.nombre_formateado() for c in cs)}" for t, cs in (('suma', nuevas), ('deja', fuera)) if cs]
        if partes:
            registrar_auditoria(current_user.username, 'ASIGNAR_CASAS', f"{persona.visible} {'; '.join(partes)}")
        return f"Listo. Guardaste las casas de {persona.visible}."
    return _accion(f)


def _avisar_cambio(ids, titulo, cuerpo):
    from app.push_utils import enviar_push_novedades
    enviar_push_novedades(titulo, cuerpo, tuple(ids), False)


@semana_bp.route("/rotar", methods=["POST"])
@login_required
def rotar():
    avisos = []

    def f(d):
        pares = [[int(de), int(a)] for de, a in d['pares']]
        equipo, r = rotacion.programar(int(d['equipo_id']), pares, current_user.username)
        nombres = {p.id: p.visible for p in svc.personas()}
        registrar_auditoria(current_user.username, 'ROTAR_CASAS',
                            f"{equipo.nombre}, desde el {r.desde.strftime('%d/%m/%Y')}: {rotacion.texto(pares, nombres)}")
        avisos.extend(de for de, a in pares if de != a)
        return f"Listo. {equipo.nombre} rota desde mañana."
    res = _accion(f)
    if not isinstance(res, tuple):
        _avisar_cambio(avisos, "Desde mañana cambian tus casas", "Hoy terminá con las que tenés. Mañana vas a ver las nuevas en tu recorrido.")
    return res


@semana_bp.route("/cancelar-rotacion", methods=["POST"])
@login_required
def cancelar_rotacion():
    avisos = []

    def f(d):
        avisos.extend(rotacion.cancelar(int(d['equipo_id'])))
        if not avisos:
            raise svc.ErrorSemana("Esa rotación ya no está pendiente. Recargá la página.")
        registrar_auditoria(current_user.username, 'ROTAR_CASAS', "Rotación cancelada")
        return "Rotación cancelada. Cada uno sigue con sus casas."
    res = _accion(f)
    if not isinstance(res, tuple):
        _avisar_cambio(avisos, "Seguís con las mismas casas", "Se canceló el cambio de mañana.")
    return res


@semana_bp.route("/dias", methods=["POST"])
@login_required
def dias():
    def f(d):
        cs, ds = svc.poner_dias([int(i) for i in d['casas']], [int(x) for x in d['dias']])
        txt = ', '.join(svc.DIAS[x] for x in ds) or 'sin día'
        registrar_auditoria(current_user.username, 'DIAS_VISITA', f"{txt}: {', '.join(c.nombre_formateado() for c in cs)}")
        return f"{cs[0].nombre_formateado() if len(cs) == 1 else _plural(len(cs))}: {txt}."
    return _accion(f)


@semana_bp.route("/orden", methods=["POST"])
@login_required
def orden():
    def f(d):
        svc.ordenar_dia(_fecha(d), int(d['user_id']), [int(i) for i in d['casas']], hasta=13)
        return "Orden guardado."
    return _accion(f)


@semana_bp.route("/falto", methods=["POST"])
@login_required
def falto():
    def f(d):
        fecha = _fecha(d)
        ausente, van, n = svc.falto(fecha, int(d['user_id']), [int(x) for x in d['van']])
        nombres = ', '.join(p.visible for p in van) or 'libres'
        registrar_auditoria(current_user.username, 'FALTA_EMPLEADO',
                            f"{ausente.visible} faltó el {fecha.strftime('%d/%m/%Y')}: {_plural(n)} → {nombres}")
        if not van:
            return f"Falta de {ausente.visible} marcada. {_plural(n)} sin atender."
        return f"{_plural(n)} de {ausente.visible} pasaron a {nombres}, solo por ese día."
    return _accion(f)


@semana_bp.route("/deshacer-falta", methods=["POST"])
@login_required
def deshacer_falta():
    def f(d):
        fecha = _fecha(d)
        uid = int(d['user_id'])
        n = svc.deshacer_falta(fecha, uid)
        nombre = next((p.visible for p in svc.personas() if p.id == uid), str(uid))
        registrar_auditoria(current_user.username, 'DESHACER_FALTA',
                            f"{nombre}, {fecha.strftime('%d/%m/%Y')}: {_plural(n)} de vuelta")
        return f"{nombre} recuperó sus casas."
    return _accion(f)


@semana_bp.route("/sin-hacer", methods=["POST"])
@login_required
def resolver_sin_hacer():
    def f(d):
        fecha = _fecha(d)
        a_fecha = datetime.strptime(d['a_fecha'], '%Y-%m-%d').date() if d.get('a_fecha') else None
        casas, total = sin_hacer.resolver(fecha, [int(i) for i in d['casas']], a_fecha)
        if casas:
            txt = f"pasan al {a_fecha.strftime('%d/%m/%Y')}: {', '.join(c.nombre_formateado() for c in casas)}"
        else:
            txt = f"{_plural(total)} quedan sin hacer"
        registrar_auditoria(current_user.username, 'CASAS_SIN_HACER', f"Del {fecha.strftime('%d/%m/%Y')}, {txt}")
        return f"Listo. {_plural(len(casas))} al {a_fecha.strftime('%d/%m')}." if casas else "Listo. Quedan sin hacer hasta su próxima visita."
    return _accion(f)

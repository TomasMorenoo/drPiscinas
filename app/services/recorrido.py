"""Recorrido del día: lo que ve el empleado y el guardado de cada casa (visita, fotos y tiempos)."""
import os
import uuid as _uuid
from datetime import date, datetime, timedelta, timezone
from flask import current_app
from sqlalchemy.exc import IntegrityError
from app import db
from app.models.casa import Casa
from app.models.casa_guia import CasaGuia
from app.models.configuracion import Configuracion
from app.models.parada import Parada
from app.models.visit import Visit
from app.models.visit_media import VisitMedia
from app.services import acompanantes, motivos, pendientes, semana
from app.utils import registrar_auditoria

TZ_AR = timezone(timedelta(hours=-3))
DIAS_FOTOS = 30
DIAS_ATRASO = 7
MAX_FOTOS = 5
MOMENTOS = tuple(f"{m}{n if n > 1 else ''}" for m in ('antes', 'despues', 'motor') for n in range(1, MAX_FOTOS + 1))
PRINCIPALES = ('pastilla de cloro', 'pastillas de cloro', 'cloro', 'clarificador', 'granulado', 'boya')


class ErrorRecorrido(Exception):
    pass


def _nombres():
    return {p.id: p.visible for p in semana.personas()}


def dia_de(user):
    """(dia, mías, de otros). Si avisé que no voy, mis pendientes salen de mi lista."""
    dia = semana.del_dia(date.today())
    mias = [i for i in dia['items'] if i['user_id'] == user.id and not i['libre']]
    otras = [i for i in dia['items'] if i['user_id'] != user.id and not i['hecha']]
    return dia, mias, otras


def proximos(user, nombres, colores):
    """Las casas de los días que siguen, para verlas y adelantarlas: las suyas y, aparte, las de los demás."""
    hoy = date.today()
    fechas = [hoy + timedelta(days=n) for n in range(1, semana.DIAS_ADELANTO + 1)]
    semanas = {lunes: semana.semana(lunes) for lunes in {semana.lunes_de(f) for f in fechas}}

    def fila(i):
        return {'id': i['casa'].id, 'nombre': i['casa'].nombre_formateado(), 'hecha': i['hecha']}

    def otros(items):
        grupos = {}
        for i in items:
            if i['user_id'] != user.id and not i['hecha']:
                uid = i['user_id'] if i['user_id'] in nombres else None
                grupos.setdefault(uid, {'id': uid, 'nombre': nombres.get(uid, 'Sin empleado'), 'color': colores.get(uid, '#6c757d'),
                                        'casas': []})['casas'].append(fila(i))
        return sorted(grupos.values(), key=lambda g: (g['id'] is None, g['nombre']))

    por_dia = [(f, semanas[semana.lunes_de(f)][f.weekday()]) for f in fechas]
    return [{'fecha': f.isoformat(), 'nombre': semana.DIAS[f.weekday()], 'corta': f.strftime('%d/%m'),
             'no_se_trabaja': d['no_se_trabaja'],
             'casas': [fila(i) for i in d['items'] if i['user_id'] == user.id], 'otros': otros(d['items'])} for f, d in por_dia]


def _dia_corto(fecha):
    return f"{semana.DIAS[fecha.weekday()].lower()} {fecha.strftime('%d/%m')}"


def resumen(user):
    """Lo que muestra el inicio."""
    dia, mias, otras = dia_de(user)
    nombres = _nombres()
    libres = [i for i in otras if i['libre']]
    return {'no_se_trabaja': dia['no_se_trabaja'], 'total': len(mias), 'hechas': sum(i['hecha'] for i in mias),
            'faltan': sum(not i['hecha'] and not i['motivo'] for i in mias),
            'cerrado': semana.cerrado(), 'cierra': semana.hora_cierre(),
            'falta': user.id in dia['faltaron'], 'otras': len(otras), 'libres': len(libres),
            'ausentes': sorted({nombres.get(i['user_id'], 'otro') for i in libres})}


def datos(user):
    from app.routers.visit_router import productos_ordenados
    dia, mias, otras = dia_de(user)
    nombres = _nombres()
    ocupadas = semana.en_curso()
    colores = semana.colores()
    guias = {}
    for g in CasaGuia.query.filter(CasaGuia.casa_id.in_([i['casa'].id for i in mias])).order_by(CasaGuia.id):
        guias.setdefault(g.casa_id, []).append(g.como_dict())
    grupos = {}
    for i in otras:
        uid = i['user_id'] if i['user_id'] in nombres else None
        quien = ocupadas.get(i['casa'].id)
        grupos.setdefault(uid, {'id': uid, 'nombre': nombres.get(uid, 'Sin empleado'), 'falta': i['libre'],
                                'color': colores.get(uid, '#6c757d'), 'casas': []})['casas'].append(
            {'id': i['casa'].id, 'nombre': i['casa'].nombre_formateado(), 'motivo': i['motivo'],
             'en_curso': nombres.get(quien, 'otro') if quien not in (None, user.id) else None})
    return {
        'fecha': date.today().isoformat(),
        'user_id': user.id,
        'falta': user.id in dia['faltaron'],
        'no_se_trabaja': dia['no_se_trabaja'],
        'cierra': semana.hora_cierre(),
        'dia': semana.DIAS[date.today().weekday()],
        'proximos': proximos(user, nombres, colores),
        'casas': [{'id': i['casa'].id, 'nombre': i['casa'].nombre_formateado(), 'zona': i['casa'].country.nombre,
                   'notas': i['casa'].notas_empleado or '', 'sin_producto': i['casa'].no_usa_producto, 'guia': guias.get(i['casa'].id, []), 'hecha': i['hecha'],
                   'motivo': i['motivo'], 'minutos': i['minutos'], 'tomada': i['tomada'], 'vuelve': semana.vuelve_a_su_dia(i),
                   'de': nombres.get(i['de_user_id']) if i['cambio'] else None,
                   'viene_de': i['viene_de'].strftime('%d/%m') if i['viene_de'] else None,
                   'adelantada': _dia_corto(i['adelantada']) if i['adelantada'] else None} for i in mias],
        'otros': sorted(grupos.values(), key=lambda g: (not g['falta'], g['id'] is None, g['nombre'])),
        'pendientes': pendientes.lista(),
        'motivos': motivos.lista(),
        'tipos': [{'id': t.id, 'nombre': t.nombre} for t in pendientes.tipos()],
        'gente': [{'nombre': g['nombre'], 'gente': [{'id': p.id, 'nombre': p.visible} for p in g['gente']]}
                  for g in acompanantes.opciones(user.id, user.equipo_id)],
        'productos': [{'id': p.id, 'nombre': p.nombre, 'unidad': p.unidad or '',
                       'otro': p.nombre.strip().lower() not in PRINCIPALES} for p in productos_ordenados(user)],
    }


def _hora(ms):
    return datetime.fromtimestamp(int(ms) / 1000, TZ_AR).replace(tzinfo=None) if ms else None


def _ruta(visit_id, filename=''):
    return os.path.join(current_app.static_folder, 'uploads', 'visits', str(visit_id), filename)


def guardar(d, fotos, user):
    """fotos: {momento de MOMENTOS: bytes}. Devuelve (parada, nueva). El motor puede faltar. Cada foto de antes lleva la suya de después.
    Con sin_fotos el empleado se olvidó de sacarlas: entran las que haya y no se mide el tiempo."""
    uid = str(_uuid.UUID(str(d['uuid'])))
    previa = Parada.query.filter_by(uuid=uid).first()
    if previa:
        return previa, False

    fecha = datetime.strptime(d['fecha'], '%Y-%m-%d').date()
    hoy = date.today()
    if fecha > hoy or fecha < hoy - timedelta(days=DIAS_ATRASO):
        raise ErrorRecorrido("La fecha del recorrido no es válida o pasó más de una semana.")
    casa = db.session.get(Casa, int(d['casa_id']))
    if not casa or casa.eliminada:
        raise ErrorRecorrido("Esa casa ya no existe.")

    p = Parada(uuid=uid, casa_id=casa.id, user_id=user.id, fecha=fecha, estado=d['estado'],
               orden_plan=d.get('orden_plan'), orden_elegido=d.get('orden_elegido'),
               llegada=_hora(d.get('llegada')), inicio=_hora(d.get('inicio')), fin=_hora(d.get('fin')),
               cierre=_hora(d['cierre']), sin_senal=bool(d.get('sin_senal')),
               subida_en=datetime.now(TZ_AR).replace(tzinfo=None))
    escritos = []
    doble = None
    quedaron = []
    try:
        if d['estado'] == 'no_se_pudo':
            p.motivo = (d.get('motivo') or '').strip()[:200]
            if not p.motivo:
                raise ErrorRecorrido("Falta el motivo.")
            db.session.add(p)
            registrar_auditoria(user.username, 'VISITA_NO_REALIZADA',
                                f"{casa.nombre_formateado()} — {fecha.strftime('%d/%m/%Y')}: {p.motivo}")
        elif d['estado'] == 'hecha':
            p.sin_fotos, p.motor_propio = bool(d.get('sin_fotos')), bool(d.get('motor_propio'))
            pedidas = set() if p.sin_fotos else {'antes', 'despues', *(m.replace('antes', 'despues') for m in fotos if m.startswith('antes'))}
            if any(not (fotos.get(m) or b'').startswith(b'\xff\xd8') for m in {*pedidas, *fotos}):
                raise ErrorRecorrido("Faltan las fotos de la visita.")
            if not p.fin or not (p.inicio or p.sin_fotos):
                raise ErrorRecorrido("Faltan los horarios de la visita.")
            p.segundos = None if p.sin_fotos else max(0, int((p.fin - p.inicio).total_seconds()))
            visit, doble = _crear_visita(d, casa, fecha, user)
            p.visit_id = visit.id
            if p.sin_fotos:
                registrar_auditoria(user.username, 'VISITA_SIN_FOTOS', f"{casa.nombre_formateado()} — {fecha.strftime('%d/%m/%Y')}: se olvidó de sacar las fotos")
            acompanantes.guardar(visit, d.get('con') or [])
            db.session.add(p)
            quedaron = pendientes.dejar(casa, user, visit, [
                (int(q['tipo']), None if q.get('zona') or q.get('casa') else _hora(q['hasta']), bool(q.get('zona')), bool(q.get('casa'))) for q in d.get('quedo') or []], p.fin)
            os.makedirs(_ruta(visit.id), exist_ok=True)
            for momento in (m for m in MOMENTOS if m in fotos):
                nombre = f"{_uuid.uuid4().hex}.jpg"
                escritos.append(_ruta(visit.id, nombre))
                with open(escritos[-1], 'wb') as f:
                    f.write(fotos[momento])
                db.session.add(VisitMedia(visit_id=visit.id, filename=nombre, tipo='foto',
                                          subido_por=user.username, momento=momento.rstrip('0123456789')))
        else:
            raise ErrorRecorrido("Estado inválido.")
        semana.terminar(casa.id, user.id)
        db.session.commit()
    except Exception as e:
        db.session.rollback()
        for ruta in escritos:
            if os.path.exists(ruta):
                os.remove(ruta)
        if isinstance(e, IntegrityError):
            previa = Parada.query.filter_by(uuid=uid).first()
            if previa:
                return previa, False
        raise
    _avisar(p, casa, doble, quedaron)
    return p, True


def _crear_visita(d, casa, fecha, user):
    from app.routers.visit_router import (
        _cargar_productos, _pares_productos, _resolver_promo, _visita_duplicada, is_mes_cerrado)
    if is_mes_cerrado(fecha.month, fecha.year):
        raise ErrorRecorrido("Ese mes ya está cerrado. Avisale al administrador.")
    prods = d.get('productos') or []
    pares = _pares_productos([x['id'] for x in prods], [x['cantidad'] for x in prods])
    promo, n_promo, pares = _resolver_promo(pares, None)
    doble = _visita_duplicada(casa.id, fecha, [pid for pid, _ in pares])
    visit = Visit(casa_id=casa.id, fecha=fecha, usuario_id=user.id,
                  observaciones=(d.get('observaciones') or '').strip()[:255],
                  promo_id=promo.id if promo else None, promo_cantidad=n_promo if promo else 1)
    db.session.add(visit)
    db.session.flush()
    _cargar_productos(visit.id, pares, user.username)
    detalle = f"{casa.nombre_formateado()} — {fecha.strftime('%d/%m/%Y')}"
    registrar_auditoria(user.username, 'DOBLE_VISITA_REGISTRADA' if doble else 'CREAR_VISITA', f"{detalle} (recorrido)")
    return visit, bool(doble)


def _avisar(p, casa, doble, quedaron=()):
    from app.push_utils import enviar_push_novedades
    try:
        pendientes.avisar_nuevos(quedaron)
        pendientes.avisar_zonas()
        if doble:
            enviar_push_novedades(f"⚠️ Doble visita: {casa.nombre_formateado()}", "Cargada desde el recorrido.")
        if p.visit and p.visit.observaciones:
            enviar_push_novedades(f"Nueva novedad: {casa.nombre_formateado()}", p.visit.observaciones + " [foto]")
        elif p.motivo:
            enviar_push_novedades(f"No se pudo hacer: {casa.nombre_formateado()}", p.motivo)
    except Exception:
        current_app.logger.exception("push recorrido")


def purgar_fotos():
    """Una vez por día borra las fotos viejas de las visitas, también las subidas a mano."""
    hoy = date.today().isoformat()
    if Configuracion.get('recorrido_purga') == hoy:
        return 0
    viejas = VisitMedia.query.filter(VisitMedia.tipo == 'foto',
                                     VisitMedia.fecha < datetime.utcnow() - timedelta(days=DIAS_FOTOS)).all()
    rutas = [_ruta(m.visit_id, m.filename) for m in viejas]
    for m in viejas:
        db.session.delete(m)
    Configuracion.set('recorrido_purga', hoy)
    db.session.commit()
    for ruta in rutas:
        if os.path.exists(ruta):
            os.remove(ruta)
    return len(rutas)

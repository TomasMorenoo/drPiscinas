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
from app.services import semana
from app.utils import registrar_auditoria

TZ_AR = timezone(timedelta(hours=-3))
DIAS_FOTOS = 90
DIAS_ATRASO = 7


class ErrorRecorrido(Exception):
    pass


def datos(user):
    from app.routers.visit_router import productos_ordenados
    hoy = date.today()
    items = semana.del_dia(hoy, user.id)['items']
    guias = {}
    for g in CasaGuia.query.filter(CasaGuia.casa_id.in_([i['casa'].id for i in items])).order_by(CasaGuia.id):
        guias.setdefault(g.casa_id, []).append(g.como_dict())
    return {
        'fecha': hoy.isoformat(),
        'user_id': user.id,
        'casas': [{'id': i['casa'].id, 'nombre': i['casa'].nombre_formateado(),
                   'notas': i['casa'].notas_empleado or '', 'sin_producto': i['casa'].no_usa_producto, 'guia': guias.get(i['casa'].id, []), 'hecha': i['hecha'],
                   'motivo': i['motivo'], 'minutos': i['minutos']} for i in items],
        'productos': [{'id': p.id, 'nombre': p.nombre, 'unidad': p.unidad or ''} for p in productos_ordenados(user)],
    }


def _hora(ms):
    return datetime.fromtimestamp(int(ms) / 1000, TZ_AR).replace(tzinfo=None) if ms else None


def _ruta(visit_id, filename=''):
    return os.path.join(current_app.static_folder, 'uploads', 'visits', str(visit_id), filename)


def guardar(d, fotos, user):
    """fotos: {'antes': bytes, 'despues': bytes}. Devuelve (parada, nueva)."""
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
    try:
        if d['estado'] == 'no_se_pudo':
            p.motivo = (d.get('motivo') or '').strip()[:200]
            if not p.motivo:
                raise ErrorRecorrido("Falta el motivo.")
            db.session.add(p)
            registrar_auditoria(user.username, 'VISITA_NO_REALIZADA',
                                f"{casa.nombre_formateado()} — {fecha.strftime('%d/%m/%Y')}: {p.motivo}")
        elif d['estado'] == 'hecha':
            if any(not (fotos.get(m) or b'').startswith(b'\xff\xd8') for m in ('antes', 'despues')):
                raise ErrorRecorrido("Faltan las fotos de la visita.")
            if not p.inicio or not p.fin:
                raise ErrorRecorrido("Faltan los horarios de la visita.")
            p.segundos = max(0, int((p.fin - p.inicio).total_seconds()))
            visit, doble = _crear_visita(d, casa, fecha, user)
            p.visit_id = visit.id
            db.session.add(p)
            os.makedirs(_ruta(visit.id), exist_ok=True)
            for momento in ('antes', 'despues'):
                nombre = f"{_uuid.uuid4().hex}.jpg"
                escritos.append(_ruta(visit.id, nombre))
                with open(escritos[-1], 'wb') as f:
                    f.write(fotos[momento])
                db.session.add(VisitMedia(visit_id=visit.id, filename=nombre, tipo='foto',
                                          subido_por=user.username, momento=momento))
        else:
            raise ErrorRecorrido("Estado inválido.")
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
    _avisar(p, casa, doble)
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


def _avisar(p, casa, doble):
    from app.push_utils import enviar_push_novedades
    try:
        if doble:
            enviar_push_novedades(f"⚠️ Doble visita: {casa.nombre_formateado()}", "Cargada desde el recorrido.")
        if p.visit and p.visit.observaciones:
            enviar_push_novedades(f"Nueva novedad: {casa.nombre_formateado()}", p.visit.observaciones + " [foto]")
        elif p.motivo:
            enviar_push_novedades(f"No se pudo hacer: {casa.nombre_formateado()}", p.motivo)
    except Exception:
        current_app.logger.exception("push recorrido")


def purgar_fotos():
    """Una vez por día borra las fotos de inicio y fin viejas. Las subidas a mano no se tocan."""
    hoy = date.today().isoformat()
    if Configuracion.get('recorrido_purga') == hoy:
        return 0
    viejas = VisitMedia.query.filter(VisitMedia.momento.isnot(None),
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

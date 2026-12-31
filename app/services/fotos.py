"""Fotos de las visitas agrupadas por día y por pileta."""
import os
import re
import tempfile
import zipfile
from collections import Counter
from flask import current_app
from sqlalchemy.orm import contains_eager, joinedload
from app import db
from app.models.casa import Casa
from app.models.visit import Visit
from app.models.visit_media import VisitMedia

ROTULOS = {'antes': 'Antes', 'despues': 'Después', 'motor': 'Motor'}


def numeros(medias):
    """{id: ' 2'} para distinguir las fotos del mismo momento de una visita; las que son únicas no llevan número."""
    grupos = {}
    for m in sorted(medias, key=lambda m: m.id):
        if m.momento:
            grupos.setdefault((m.visit_id, m.momento), []).append(m.id)
    return {i: f" {n}" for ids in grupos.values() if len(ids) > 1 for n, i in enumerate(ids, 1)}


def dias():
    """[(fecha, cantidad)] del más nuevo al más viejo."""
    return db.session.query(Visit.fecha, db.func.count(VisitMedia.id)).join(VisitMedia, VisitMedia.visit_id == Visit.id)\
        .group_by(Visit.fecha).order_by(Visit.fecha.desc()).all()


def piletas():
    """[{casa, nombre, n, ultima}] por nombre."""
    filas = db.session.query(Visit.casa_id, db.func.count(VisitMedia.id), db.func.max(Visit.fecha))\
        .join(VisitMedia, VisitMedia.visit_id == Visit.id).group_by(Visit.casa_id).all()
    casas = {c.id: c for c in Casa.query.options(joinedload(Casa.country), joinedload(Casa.barrio))
             .filter(Casa.id.in_([f[0] for f in filas]))}
    return sorted(({'id': i, 'nombre': casas[i].nombre_formateado(), 'n': n, 'ultima': u} for i, n, u in filas),
                  key=lambda p: _natural(p['nombre']))


def _natural(s):
    return [(0, int(x), '') if x.isdigit() else (1, 0, x) for x in re.split(r'(\d+)', s.lower()) if x]


def _limpio(s):
    return re.sub(r'[\\/:*?"<>|\x00-\x1f]+', '-', s).strip(' .') or 'Pileta'


def lista(fecha=None, casa_id=None):
    """Fotos con su pileta, fecha, rótulo y nombre de archivo para descargar."""
    q = VisitMedia.query.join(VisitMedia.visit).join(Visit.casa).options(
        contains_eager(VisitMedia.visit).contains_eager(Visit.casa).options(joinedload(Casa.country), joinedload(Casa.barrio)))
    if fecha:
        q = q.filter(Visit.fecha == fecha)
    if casa_id:
        q = q.filter(Visit.casa_id == casa_id)
    veces, out = Counter(), []
    medias = q.order_by(VisitMedia.id).all()
    numero = numeros(medias)
    for m in medias:
        casa = m.visit.casa.nombre_formateado()
        rotulo = ROTULOS.get(m.momento) or ('Video' if m.tipo == 'video' else 'Foto')
        base = f"{_limpio(casa)} {m.visit.fecha.strftime('%d-%m-%Y')} {rotulo.lower()}"
        veces[base] += 1
        n = f" {veces[base]}" if veces[base] > 1 else ''
        out.append({'casa_id': m.visit.casa_id, 'casa': casa, 'fecha': m.visit.fecha, 'rotulo': rotulo + numero.get(m.id, ''), 'momento': m.momento, 'video': m.tipo == 'video',
                    'ruta': f"uploads/visits/{m.visit_id}/{m.filename}",
                    'archivo': f"{base}{n}.{m.filename.rsplit('.', 1)[-1].lower()}"})
    return out


def antes_y_despues(fotos):
    return [f for f in fotos if f['momento'] in ('antes', 'despues')]


def agrupar(fotos, por):
    """[(clave, título, fotos)]: por 'casa' en orden de nombre, por 'fecha' de la más nueva a la más vieja."""
    grupos = {}
    for f in fotos:
        grupos.setdefault(f['casa_id'] if por == 'casa' else f['fecha'], []).append(f)
    if por == 'casa':
        return sorted(((k, g[0]['casa'], g) for k, g in grupos.items()), key=lambda x: _natural(x[1]))
    return [(k, None, grupos[k]) for k in sorted(grupos, reverse=True)]


def comprimir(fotos, carpeta=None):
    """ZIP en un archivo temporal, o None si no queda ninguna foto en el disco."""
    salida, n = tempfile.TemporaryFile(), 0
    with zipfile.ZipFile(salida, 'w', zipfile.ZIP_STORED) as z:
        for f in fotos:
            origen = os.path.join(current_app.static_folder, f['ruta'])
            if not os.path.exists(origen):
                continue
            sub = _limpio(f['casa']) + '/' if carpeta == 'casa' else f['fecha'].isoformat() + '/' if carpeta == 'fecha' else ''
            z.write(origen, sub + f['archivo'])
            n += 1
    if not n:
        salida.close()
        return None
    salida.seek(0)
    return salida

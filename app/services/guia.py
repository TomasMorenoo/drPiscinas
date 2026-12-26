"""Archivos de la guía que se cargan antes de que exista el cliente."""
import json
import os
import re
import shutil
import time
import uuid
from flask import current_app
from app import db
from app.models.casa_guia import CasaGuia

TIPOS = {**dict.fromkeys(('jpg', 'jpeg', 'png', 'gif', 'webp'), 'foto'),
         **dict.fromkeys(('mp4', 'mov', 'webm'), 'video'), 'pdf': 'pdf'}
CARPETA = 'uploads/casas/nuevas'
HORAS = 24
_ARCHIVO = re.compile(r'[0-9a-f]{32}\.(%s)' % '|'.join(TIPOS))


def _temporal(archivo=''):
    return os.path.join(current_app.static_folder, CARPETA, archivo)


def guardar_temporal(f, ext, nombre):
    os.makedirs(_temporal(), exist_ok=True)
    for viejo in os.scandir(_temporal()):
        if viejo.stat().st_mtime < time.time() - HORAS * 3600:
            os.remove(viejo.path)
    archivo = f"{uuid.uuid4().hex}.{ext}"
    f.save(_temporal(archivo))
    return {'archivo': archivo, 'tipo': TIPOS[ext], 'nombre': nombre, 'url': f"/static/{CARPETA}/{archivo}"}


def asignar(casas, elegidos, usuario):
    """Copia los temporales a cada casa. No hace commit. Devuelve (rutas nuevas, temporales usados, cuántos faltaron)."""
    rutas, usados, faltan = [], [], 0
    for texto in elegidos:
        try:
            d = json.loads(texto)
            archivo, nombre = d['archivo'], str(d['nombre']).strip()[:150] or 'Archivo'
        except (ValueError, KeyError, TypeError):
            continue
        if not isinstance(archivo, str) or not _ARCHIVO.fullmatch(archivo):
            continue
        origen, ext = _temporal(archivo), archivo.rsplit('.', 1)[1]
        if not os.path.exists(origen):
            faltan += 1
            continue
        for casa in casas:
            g = CasaGuia(casa_id=casa.id, filename=f"{uuid.uuid4().hex}.{ext}", tipo=TIPOS[ext], nombre=nombre, subido_por=usuario)
            destino = os.path.join(current_app.static_folder, g.ruta)
            os.makedirs(os.path.dirname(destino), exist_ok=True)
            rutas.append(destino)
            shutil.copyfile(origen, destino)
            db.session.add(g)
        usados.append(origen)
    return rutas, usados, faltan


def borrar_archivos(rutas):
    for r in rutas:
        if os.path.exists(r):
            os.remove(r)

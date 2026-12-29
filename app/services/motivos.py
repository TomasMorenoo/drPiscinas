"""Motivos de "No se pudo hacer" que elige el empleado. Los define el administrador."""
from app.models.configuracion import Configuracion
from app.services.semana import ErrorSemana

CLAVE = 'motivos_no_se_pudo'
DE_FABRICA = ['No había nadie', 'Lluvia', 'Perro suelto']


def lista():
    return Configuracion.get(CLAVE, list(DE_FABRICA))


def guardar(nombre, viejo=None, quitar=False):
    """Sin viejo agrega; con viejo lo cambia o lo quita. Lo ya registrado en las casas no se toca."""
    motivos = lista()
    if viejo and viejo not in motivos:
        raise ErrorSemana("Ese motivo ya no está en la lista.")
    if quitar:
        motivos.remove(viejo)
    else:
        nombre = ' '.join((nombre or '').split())[:60]
        if not nombre:
            raise ErrorSemana("Escribí el motivo.")
        if any(m.lower() == nombre.lower() and m != viejo for m in motivos):
            raise ErrorSemana("Ese motivo ya existe.")
        if viejo:
            motivos[motivos.index(viejo)] = nombre
        else:
            motivos.append(nombre)
    Configuracion.set(CLAVE, motivos)
    return nombre

"""Baja de usuarios: no aparecen ni entran más, pero lo que hicieron conserva su nombre."""
from datetime import date
from app import db
from app.models.asignacion import Asignacion, EnCurso, Falta, Reemplazo
from app.models.casa import Casa
from app.models.push_subscription import PushSubscription
from app.models.user import User
from app.services import equipos, semana

ROLES = {'empleado': 'Empleado', 'admin': 'Administrador', 'cm': 'CM (solo fotos)'}


def ocupado(nombre, salvo=None):
    """Si otro usuario activo entra o figura con ese nombre."""
    nombre = nombre.strip().lower()
    return any(nombre in (u.username.strip().lower(), u.visible.strip().lower())
               for u in User.activos() if u.id != salvo)


def _soltar(usuario):
    """Lo saca del trabajo diario. Devuelve (cuántas casas quedaron sin empleado, si se canceló una rotación)."""
    n = Casa.query.filter_by(empleado_id=usuario.id, activo=True, eliminada=False).count()
    _, cancelada = equipos.mover(usuario, None)
    casas = Casa.query.filter_by(empleado_id=usuario.id).all()
    for c in casas:
        c.empleado_id = None
    if casas:
        semana.olvidar([c.id for c in casas])
    hoy = date.today()
    Asignacion.query.filter_by(user_id=usuario.id).delete(synchronize_session=False)
    EnCurso.query.filter_by(user_id=usuario.id).delete(synchronize_session=False)
    PushSubscription.query.filter_by(user_id=usuario.id).delete(synchronize_session=False)
    Falta.query.filter(Falta.user_id == usuario.id, Falta.fecha > hoy).delete(synchronize_session=False)
    Reemplazo.query.filter(Reemplazo.fecha > hoy, db.or_(
        Reemplazo.user_id == usuario.id, Reemplazo.de_user_id == usuario.id)).delete(synchronize_session=False)
    return n, cancelada


def eliminar(usuario):
    resultado = _soltar(usuario)
    usuario.eliminado = True
    return resultado


def cambiar_rol(usuario, rol):
    """El CM no trabaja en las casas: al pasar a ese rol suelta las que tenía."""
    resultado = _soltar(usuario) if rol == 'cm' and not usuario.is_cm else (0, False)
    usuario.rol = rol
    return resultado

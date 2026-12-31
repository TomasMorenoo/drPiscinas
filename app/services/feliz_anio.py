"""Saludo de año nuevo: notificación a todos el 1 de enero y cartel del 1 al 15, hasta que cada uno lo cierra."""
from datetime import datetime
from app import db
from app.models.configuracion import Configuracion

HORA = 9
HASTA_DIA = 15


def _clave(user):
    return f"feliz_anio_visto_{user.id}"


def cartel(user, ahora=None):
    """Año a saludar, o None. Sale del 1 al 15 de enero, aunque no lo hayan cerrado."""
    ahora = ahora or datetime.now()
    if ahora.month != 1 or ahora.day > HASTA_DIA or Configuracion.get(_clave(user)) == ahora.year:
        return None
    return ahora.year


def marcar_visto(user):
    Configuracion.set(_clave(user), datetime.now().year)
    db.session.commit()


def avisar(ahora=None):
    from app.models.user import User
    from app.push_utils import enviar_push_novedades
    from app.utils import es_entorno_local
    ahora = ahora or datetime.now()
    if (ahora.month, ahora.day) != (1, 1) or ahora.hour < HORA or es_entorno_local():
        return
    if Configuracion.get('feliz_anio_push') == ahora.year:
        return
    # Se anota antes de mandar: ante un corte, mejor que falte a que llegue dos veces
    Configuracion.set('feliz_anio_push', ahora.year)
    db.session.commit()
    enviar_push_novedades('🎆 ¡Feliz año nuevo!', f'Te deseamos un muy feliz {ahora.year}. ¡Gracias por ser parte!',
                          user_ids=[u.id for u in User.activos()], tag=f'feliz-anio-{ahora.year}')

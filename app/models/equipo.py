from sqlalchemy import event, select
from app import db
from app.models.parada import Parada
from app.models.user import User
from app.models.visit import Visit


class Equipo(db.Model):
    """Camioneta o grupo de empleados. Sus casas (Casa.equipo_id) se rotan entre los miembros."""
    __tablename__ = "equipos"

    id = db.Column(db.Integer, primary_key=True)
    nombre = db.Column(db.String(60), nullable=False)
    activo = db.Column(db.Boolean, nullable=False, default=True, server_default=db.text('true'))

    miembros = db.relationship("User", backref="equipo", order_by="User.username")


class Rotacion(db.Model):
    """Cambio de casas entre los miembros de un equipo. Pendiente mientras aplicada_en sea None."""
    __tablename__ = "rotaciones"

    id = db.Column(db.Integer, primary_key=True)
    equipo_id = db.Column(db.Integer, db.ForeignKey("equipos.id", ondelete="CASCADE"), nullable=False, index=True)
    desde = db.Column(db.Date, nullable=False)
    pares = db.Column(db.JSON, nullable=False)  # [[de_user_id, a_user_id], ...]
    creada_por = db.Column(db.String(100))
    aplicada_en = db.Column(db.DateTime, nullable=True)


def _anotar_equipo(campo):
    """Guarda el equipo que tenía el empleado al cargar; si después cambia, lo anterior no se mueve."""
    def f(mapper, conexion, obj):
        uid = getattr(obj, campo)
        if obj.equipo_id is None and uid:
            obj.equipo_id = conexion.execute(select(User.equipo_id).where(User.id == uid)).scalar()
    return f


event.listen(Visit, 'before_insert', _anotar_equipo('usuario_id'))
event.listen(Parada, 'before_insert', _anotar_equipo('user_id'))

from sqlalchemy import event, select
from app import db
from app.models.parada import Parada
from app.models.user import User
from app.models.visit import Visit


class Equipo(db.Model):
    """Camioneta o grupo de empleados. Solo para estadísticas: no cambia asignaciones ni recorridos."""
    __tablename__ = "equipos"

    id = db.Column(db.Integer, primary_key=True)
    nombre = db.Column(db.String(60), nullable=False)
    activo = db.Column(db.Boolean, nullable=False, default=True, server_default=db.text('true'))

    miembros = db.relationship("User", backref="equipo", order_by="User.username")


def _anotar_equipo(campo):
    """Guarda el equipo que tenía el empleado al cargar; si después cambia, lo anterior no se mueve."""
    def f(mapper, conexion, obj):
        uid = getattr(obj, campo)
        if obj.equipo_id is None and uid:
            obj.equipo_id = conexion.execute(select(User.equipo_id).where(User.id == uid)).scalar()
    return f


event.listen(Visit, 'before_insert', _anotar_equipo('usuario_id'))
event.listen(Parada, 'before_insert', _anotar_equipo('user_id'))

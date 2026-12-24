from app import db


class Asignacion(db.Model):
    """Orden del recorrido por casa y día (0=lunes). Quién va es Casa.empleado_id."""
    __tablename__ = "asignaciones"
    __table_args__ = (
        db.UniqueConstraint("casa_id", "dia", name="uq_asignacion_casa_dia"),
        db.Index("idx_asignacion_user", "user_id"),
    )

    id = db.Column(db.Integer, primary_key=True)
    casa_id = db.Column(db.Integer, db.ForeignKey("casas.id", ondelete="CASCADE"), nullable=False)
    dia = db.Column(db.Integer, nullable=False)
    orden = db.Column(db.Integer, nullable=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False)


class Reemplazo(db.Model):
    """Cambio por una sola fecha: de_user_id faltó y va user_id."""
    __tablename__ = "reemplazos"
    __table_args__ = (
        db.UniqueConstraint("fecha", "casa_id", name="uq_reemplazo_fecha_casa"),
    )

    id = db.Column(db.Integer, primary_key=True)
    fecha = db.Column(db.Date, nullable=False)
    casa_id = db.Column(db.Integer, db.ForeignKey("casas.id", ondelete="CASCADE"), nullable=False)
    de_user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False)

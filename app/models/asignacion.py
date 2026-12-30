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
    """Cambio por una sola fecha: va user_id en lugar de de_user_id. tomada: la agarró el mismo empleado."""
    __tablename__ = "reemplazos"
    __table_args__ = (
        db.UniqueConstraint("fecha", "casa_id", name="uq_reemplazo_fecha_casa"),
    )

    id = db.Column(db.Integer, primary_key=True)
    fecha = db.Column(db.Date, nullable=False)
    casa_id = db.Column(db.Integer, db.ForeignKey("casas.id", ondelete="CASCADE"), nullable=False)
    de_user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    tomada = db.Column(db.Boolean, nullable=False, default=False, server_default=db.text('false'))
    orden = db.Column(db.Integer, nullable=True)


class Falta(db.Model):
    """El empleado no va ese día. Sus casas sin reemplazo quedan libres para el que las agarre."""
    __tablename__ = "faltas"
    __table_args__ = (db.UniqueConstraint("fecha", "user_id", name="uq_falta_fecha_user"),)

    id = db.Column(db.Integer, primary_key=True)
    fecha = db.Column(db.Date, nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False)


class Pase(db.Model):
    """Casa de de_fecha que se visita en a_fecha: después si quedó sin hacer, antes si la adelantaron."""
    __tablename__ = "pases"
    __table_args__ = (db.UniqueConstraint("casa_id", "a_fecha", name="uq_pase_casa_fecha"),)

    id = db.Column(db.Integer, primary_key=True)
    casa_id = db.Column(db.Integer, db.ForeignKey("casas.id", ondelete="CASCADE"), nullable=False)
    de_fecha = db.Column(db.Date, nullable=False)
    a_fecha = db.Column(db.Date, nullable=False)
    orden = db.Column(db.Integer, nullable=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"), nullable=True)


class EnCurso(db.Model):
    """Quién está haciendo la casa en este momento, para que no vayan dos."""
    __tablename__ = "casas_en_curso"

    casa_id = db.Column(db.Integer, db.ForeignKey("casas.id", ondelete="CASCADE"), primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    desde = db.Column(db.DateTime, nullable=False)

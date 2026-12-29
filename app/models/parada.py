from app import db


class Parada(db.Model):
    """Una casa del recorrido: tiempos reales y resultado. uuid lo genera el celular (evita duplicar al reintentar)."""
    __tablename__ = "paradas"
    __table_args__ = (
        db.Index("idx_parada_fecha", "fecha"),
        db.Index("idx_parada_casa", "casa_id"),
    )

    id = db.Column(db.Integer, primary_key=True)
    uuid = db.Column(db.String(36), unique=True, nullable=False)
    casa_id = db.Column(db.Integer, db.ForeignKey("casas.id", ondelete="CASCADE"), nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    equipo_id = db.Column(db.Integer, db.ForeignKey("equipos.id", ondelete="SET NULL"), nullable=True)
    visit_id = db.Column(db.Integer, db.ForeignKey("visits.id", ondelete="SET NULL"), nullable=True)
    fecha = db.Column(db.Date, nullable=False)
    estado = db.Column(db.String(15), nullable=False)
    motivo = db.Column(db.String(200), nullable=True)
    orden_plan = db.Column(db.Integer, nullable=True)
    orden_elegido = db.Column(db.Integer, nullable=True)
    llegada = db.Column(db.DateTime, nullable=True)
    inicio = db.Column(db.DateTime, nullable=True)
    fin = db.Column(db.DateTime, nullable=True)
    cierre = db.Column(db.DateTime, nullable=False)
    segundos = db.Column(db.Integer, nullable=True)
    sin_senal = db.Column(db.Boolean, nullable=False, default=False)
    motor_propio = db.Column(db.Boolean, nullable=False, default=False, server_default=db.text('false'))
    sin_fotos = db.Column(db.Boolean, nullable=False, default=False, server_default=db.text('false'))
    subida_en = db.Column(db.DateTime, nullable=False)

    visit = db.relationship("Visit", backref=db.backref("parada", uselist=False, passive_deletes=True))

    @property
    def minutos(self):
        return None if self.segundos is None else max(1, round(self.segundos / 60))

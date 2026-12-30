from app import db


class TipoPendiente(db.Model):
    """Lo que se puede dejar andando en una pileta. Lo define el administrador. No se borra: se archiva."""
    __tablename__ = "tipos_pendiente"

    id = db.Column(db.Integer, primary_key=True)
    nombre = db.Column(db.String(60), nullable=False)
    corte = db.Column(db.String(60), nullable=False)
    activo = db.Column(db.Boolean, nullable=False, default=True, server_default=db.text('true'))


class Pendiente(db.Model):
    """Algo que quedó andando en una casa hasta que alguien marca que lo frenó."""
    __tablename__ = "pendientes"
    __table_args__ = (
        db.Index("uq_pendiente_abierto", "casa_id", "tipo_id", unique=True, postgresql_where=db.text("cerrado_en IS NULL")),
        db.Index("idx_pendiente_visit", "visit_id"),
    )

    id = db.Column(db.Integer, primary_key=True)
    casa_id = db.Column(db.Integer, db.ForeignKey("casas.id", ondelete="CASCADE"), nullable=False)
    tipo_id = db.Column(db.Integer, db.ForeignKey("tipos_pendiente.id"), nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    visit_id = db.Column(db.Integer, db.ForeignKey("visits.id", ondelete="SET NULL"), nullable=True)
    desde = db.Column(db.DateTime, nullable=False)
    hasta = db.Column(db.DateTime, nullable=False)
    por_zona = db.Column(db.Boolean, nullable=False, default=False, server_default=db.text('false'))
    por_casa = db.Column(db.Boolean, nullable=False, default=False, server_default=db.text('false'))
    avisado = db.Column(db.Boolean, nullable=False, default=False, server_default=db.text('false'))
    cerrado_en = db.Column(db.DateTime, nullable=True)
    cerrado_por_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"), nullable=True)

    casa = db.relationship("Casa")
    tipo = db.relationship("TipoPendiente")
    user = db.relationship("User", foreign_keys=[user_id])
    cerrado_por = db.relationship("User", foreign_keys=[cerrado_por_id])
    visit = db.relationship("Visit", backref=db.backref("pendientes", passive_deletes=True))

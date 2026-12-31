from app import db


class PrecioCasa(db.Model):
    """Precio de una casa a partir de un mes. Es la única fuente: casas.precio_base es solo el vigente hoy."""
    __tablename__ = "precios_casa"
    __table_args__ = (
        db.UniqueConstraint('casa_id', 'anio', 'mes', name='uq_precio_casa_mes'),
        db.CheckConstraint('mes BETWEEN 1 AND 12', name='ck_precio_casa_mes'),
        db.CheckConstraint('precio >= 0', name='ck_precio_casa_precio'),
    )

    id = db.Column(db.Integer, primary_key=True)
    casa_id = db.Column(db.Integer, db.ForeignKey("casas.id", ondelete="CASCADE"), nullable=False)
    anio = db.Column(db.Integer, nullable=False)
    mes = db.Column(db.Integer, nullable=False)
    precio = db.Column(db.Numeric(10, 2), nullable=False)

    casa = db.relationship("Casa", backref=db.backref("precios", lazy="selectin", cascade="all, delete-orphan"))

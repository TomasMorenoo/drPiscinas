from app import db


class Servicio(db.Model):
    __tablename__ = "servicios"

    id = db.Column(db.Integer, primary_key=True)
    nombre = db.Column(db.String(120), nullable=False)
    precio = db.Column(db.Numeric(10, 2), nullable=True)
    activo = db.Column(db.Boolean, nullable=False, default=True)
    eliminado = db.Column(db.Boolean, nullable=False, default=False)

    def __repr__(self):
        return f"<Servicio {self.nombre}>"


class VisitServicio(db.Model):
    __tablename__ = "visit_servicios"
    __table_args__ = (db.Index('idx_visit_servicio_visit', 'visit_id'),)

    id = db.Column(db.Integer, primary_key=True)
    visit_id = db.Column(db.Integer, db.ForeignKey('visits.id', ondelete='CASCADE'), nullable=False)
    servicio_id = db.Column(db.Integer, db.ForeignKey('servicios.id'), nullable=True)
    descripcion = db.Column(db.String(150), nullable=False)
    precio = db.Column(db.Numeric(10, 2), nullable=False, default=0)

    servicio = db.relationship('Servicio')

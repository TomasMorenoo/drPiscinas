from app import db


class DiaLibre(db.Model):
    """Lo que decidió el administrador para una fecha: no se trabaja o, si es feriado, que ese día sí se trabaja."""
    __tablename__ = "dias_libres"

    fecha = db.Column(db.Date, primary_key=True)
    motivo = db.Column(db.String(80), nullable=False)
    trabaja = db.Column(db.Boolean, nullable=False, default=False, server_default=db.text('false'))

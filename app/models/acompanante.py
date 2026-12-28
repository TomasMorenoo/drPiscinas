from app import db


class Acompanante(db.Model):
    """Empleado que hizo la visita junto con el que la cargó. equipo_id es el que tenía en ese momento."""
    __tablename__ = "acompanantes"

    visit_id = db.Column(db.Integer, db.ForeignKey("visits.id", ondelete="CASCADE"), primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True, index=True)
    equipo_id = db.Column(db.Integer, db.ForeignKey("equipos.id", ondelete="SET NULL"), nullable=True)

    usuario = db.relationship("User")
    visit = db.relationship("Visit", backref=db.backref("acompanantes", cascade="all, delete-orphan", passive_deletes=True))

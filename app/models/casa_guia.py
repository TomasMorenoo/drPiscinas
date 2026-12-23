from datetime import datetime
from app import db


class CasaGuia(db.Model):
    """Foto, video o PDF que carga el administrador para que el empleado sepa cómo trabajar en la casa."""
    __tablename__ = "casa_guias"
    __table_args__ = (db.Index("idx_casa_guia_casa", "casa_id"),)

    id = db.Column(db.Integer, primary_key=True)
    casa_id = db.Column(db.Integer, db.ForeignKey("casas.id", ondelete="CASCADE"), nullable=False)
    filename = db.Column(db.String(255), nullable=False)
    tipo = db.Column(db.String(10), nullable=False)  # foto, video o pdf
    nombre = db.Column(db.String(150), nullable=False)
    subido_por = db.Column(db.String(100))
    fecha = db.Column(db.DateTime, default=datetime.now)

    @property
    def ruta(self):
        return f"uploads/casas/{self.casa_id}/{self.filename}"

    def como_dict(self):
        return {'id': self.id, 'tipo': self.tipo, 'nombre': self.nombre, 'url': f"/static/{self.ruta}"}

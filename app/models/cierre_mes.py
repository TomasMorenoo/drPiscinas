from app import db

class CierreMes(db.Model):
    __tablename__ = 'cierres_mes'
    __table_args__ = (db.Index('uq_cierre_mes_anio', 'mes', 'anio', unique=True),)
    
    id = db.Column(db.Integer, primary_key=True)
    mes = db.Column(db.Integer, nullable=False)
    anio = db.Column(db.Integer, nullable=False)
    
    def __repr__(self):
        return f"<CierreMes {self.mes}/{self.anio}>"
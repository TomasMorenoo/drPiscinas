from datetime import datetime

from app import db


class MovimientoSaldoGrupo(db.Model):
    """Saldo a favor que un pago del grupo usó y generó. Permite deshacer cada pago por separado."""
    __tablename__ = 'movimientos_saldo_grupo'

    id = db.Column(db.Integer, primary_key=True)
    grupo_id = db.Column(db.Integer, db.ForeignKey('grupos_clientes.id', ondelete='CASCADE'), nullable=False, index=True)
    mes = db.Column(db.Integer, nullable=False)
    anio = db.Column(db.Integer, nullable=False)
    usado = db.Column(db.Numeric(10, 2), nullable=False, default=0)
    generado = db.Column(db.Numeric(10, 2), nullable=False, default=0)
    desde_mes_previo = db.Column(db.Integer, nullable=True)
    desde_anio_previo = db.Column(db.Integer, nullable=True)
    txns = db.Column(db.Text, nullable=False, default='')
    fecha = db.Column(db.DateTime, nullable=False, default=datetime.now)

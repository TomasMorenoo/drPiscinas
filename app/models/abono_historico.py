from app import db

class AbonoHistorico(db.Model):
    __tablename__ = 'abonos_historicos'

    __table_args__ = (
        db.Index('idx_abono_casa_mes_anio', 'casa_id', 'mes', 'anio'),
        db.Index('uq_abono_casa_mes_anio', 'casa_id', 'mes', 'anio', unique=True),
    )

    id = db.Column(db.Integer, primary_key=True)
    casa_id = db.Column(db.Integer, db.ForeignKey('casas.id'), nullable=False)
    mes = db.Column(db.Integer, nullable=False)
    anio = db.Column(db.Integer, nullable=False)
    monto = db.Column(db.Float, nullable=False)
    
    pagado = db.Column(db.Boolean, default=False)
    mensaje_enviado = db.Column(db.Boolean, default=False)
    doble_instancia_enviada = db.Column(db.Boolean, default=False)
    
    monto_pagado = db.Column(db.Float, default=0.0)
    
    cobrado_por = db.Column(db.String(100), nullable=True)
    fecha_pago = db.Column(db.DateTime, nullable=True)
    
    transaccion_id = db.Column(db.String(36), nullable=True)
    
    proporcional_anterior = db.Column(db.Numeric(10, 2), nullable=True)

    recargo = db.Column(db.Numeric(10, 2), nullable=True)
    recargo_pct = db.Column(db.Numeric(5, 2), nullable=True)
    recargo_fecha = db.Column(db.DateTime, nullable=True)
    recargo_perdonado = db.Column(db.Boolean, nullable=False, default=False)
    recargo_txn = db.Column(db.String(36), nullable=True)

    # LA MEMORIA INTERNA: Para que múltiples pagos en el mismo mes no se pisen
    detalle_pagos = db.Column(db.Text, nullable=True)
    # Estaba dada de baja: el abono es $0 para siempre, los productos se cobran igual
    sin_servicio = db.Column(db.Boolean, nullable=False, default=False, server_default=db.text('false'))
    # Mes de alta que se cobró en el mismo mes en vez de pasar al siguiente: 'proporcional' o 'completo'
    cobro_alta = db.Column(db.String(12), nullable=True)
    # Cambió el precio o una pausa mientras estaba pago: si se deshace el pago, se recalcula
    recalcular = db.Column(db.Boolean, nullable=False, default=False, server_default=db.text('false'))

    casa = db.relationship('Casa', backref=db.backref('historial_abonos', lazy=True))
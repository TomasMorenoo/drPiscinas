from app import db
from sqlalchemy import UniqueConstraint
from datetime import datetime
from app.greenville import es_greenville, codigo_barrio_greenville

class Casa(db.Model):
    __tablename__ = "casas"

    __table_args__ = (
        db.Index(
            "uq_casa_country_barrio_numero_viva",
            "country_id", "barrio_id", "numero",
            unique=True,
            postgresql_where=db.text("NOT eliminada"),
        ),
        db.Index('idx_casa_activo', 'activo'),
        db.Index('idx_casa_grupo_id', 'grupo_id'),
    )

    id = db.Column(db.Integer, primary_key=True)
    numero = db.Column(db.String(50), nullable=False)
    precio_base = db.Column(db.Numeric(10, 2), nullable=False)
    precio_anterior = db.Column(db.Float, nullable=True)
    activo = db.Column(db.Boolean, default=True)
    nombre_cliente = db.Column(db.String(100), nullable=True)
    telefono = db.Column(db.String(50), nullable=True) 
    email = db.Column(db.String(120), nullable=True)
    
    fecha_creacion = db.Column(db.DateTime, default=datetime.now)
    fecha_reactivacion = db.Column(db.DateTime, nullable=True)

    country_id = db.Column(db.Integer, db.ForeignKey("countries.id"), nullable=False)
    barrio_id = db.Column(db.Integer, db.ForeignKey("barrios.id"), nullable=True)
    grupo_id = db.Column(db.Integer, db.ForeignKey("grupos_clientes.id"), nullable=True)
    grupo = db.relationship("GrupoCliente", backref=db.backref("casas", lazy=True))
    
    dia_visita = db.Column(db.String(20), nullable=True)
    vueltas = db.Column(db.JSON, nullable=True)  # cada reactivación: [['2026-09-18', '1,4'], ...] con los días que tenía
    bajas = db.Column(db.JSON, nullable=True)  # bajas ya terminadas en otro mes: [['2026-07-20', '2026-09-18'], ...] (se fue, volvió)
    dia_visita_alta = db.Column(db.String(20), nullable=True)  # los días que tenía al arrancar: cambiarlos después no mueve el proporcional
    notas_empleado = db.Column(db.Text, nullable=True)
    empleado_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    equipo_id = db.Column(db.Integer, db.ForeignKey("equipos.id", ondelete="SET NULL"), nullable=True)
    no_usa_producto = db.Column(db.Boolean, default=False, server_default=db.text('false'), nullable=False)
    proporcional_pendiente = db.Column(db.Numeric(10, 2), nullable=True)
    saldo_a_favor = db.Column(db.Numeric(10, 2), default=0, nullable=True)
    cobro_alta_inmediato = db.Column(db.Boolean, default=False, nullable=False)

    inactivado_por = db.Column(db.String(100), nullable=True)
    fecha_inactivacion = db.Column(db.DateTime, nullable=True)
    pausado = db.Column(db.Boolean, default=False, nullable=False)
    eliminada = db.Column(db.Boolean, default=False, nullable=False)

    def __repr__(self):
        return f"<Casa {self.numero}>"
    
    def obtener_gastos_mensuales(self, mes, anio, hist=None):
        from app.models.abono_historico import AbonoHistorico
        from app.services.facturacion import desglose
        if hist is None:
            hist = AbonoHistorico.query.filter_by(casa_id=self.id, mes=mes, anio=anio).first()
        d = desglose(self, mes, anio, hist=hist)
        return {
            "abono": round(d['total'] - d['productos'], 2),
            "extras": d['productos'],
            "total": d['total'],
        }

    def nombre_formateado(self):
        num_str = "" if self.numero.upper() == "S/N" else f" {self.numero}"

        if self.barrio:
            if es_greenville(self.country.nombre):
                sector = codigo_barrio_greenville(self.barrio.nombre)
                if sector:
                    return f"{self.country.nombre} {sector}{num_str}"
            return f"{self.barrio.nombre}{num_str}"
        return f"{self.country.nombre}{num_str}"
    
    def obtener_saldo_anterior(self, mes, anio):
        from app.services.facturacion import saldo_anterior
        return saldo_anterior(self, mes, anio)


class HistorialAumento(db.Model):
    __tablename__ = "historial_aumentos"
    id = db.Column(db.Integer, primary_key=True)
    fecha = db.Column(db.DateTime, default=datetime.now)
    descripcion = db.Column(db.String(255), nullable=False)
    casas_afectadas = db.Column(db.Integer, nullable=False)
    mes_desde = db.Column(db.Integer, nullable=True)
    anio_desde = db.Column(db.Integer, nullable=True)


class HistorialAumentoDetalle(db.Model):
    """Precio viejo y nuevo de cada casa en un aumento (foto del momento)."""
    __tablename__ = "historial_aumentos_detalle"
    id = db.Column(db.Integer, primary_key=True)
    aumento_id = db.Column(db.Integer, db.ForeignKey("historial_aumentos.id", ondelete="CASCADE"), nullable=False, index=True)
    casa_id = db.Column(db.Integer, nullable=False)
    casa_nombre = db.Column(db.String(200), nullable=False)
    cliente = db.Column(db.String(100), nullable=True)
    precio_viejo = db.Column(db.Numeric(10, 2), nullable=False)
    precio_nuevo = db.Column(db.Numeric(10, 2), nullable=False)

    aumento = db.relationship("HistorialAumento", backref=db.backref("detalles", cascade="all, delete-orphan"))

    @classmethod
    def de_casa(cls, casa, precio_viejo, precio_nuevo):
        return cls(casa_id=casa.id, casa_nombre=casa.nombre_formateado(), cliente=casa.nombre_cliente,
                   precio_viejo=precio_viejo, precio_nuevo=precio_nuevo)

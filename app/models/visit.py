from app import db
from datetime import datetime

class Visit(db.Model):
    __tablename__ = "visits"

    __table_args__ = (
        db.Index('idx_visit_casa_id', 'casa_id'),
        db.Index('idx_visit_fecha', 'fecha'),
    )

    id = db.Column(db.Integer, primary_key=True)

    casa_id = db.Column(
        db.Integer,
        db.ForeignKey("casas.id"),
        nullable=False
    )

    promo_id = db.Column(
        db.Integer,
        db.ForeignKey("promos.id"),
        nullable=True
    )

    # --- NUEVO: Guardar quién cargó la visita ---
    usuario_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id"),
        nullable=True
    )
    equipo_id = db.Column(db.Integer, db.ForeignKey("equipos.id", ondelete="SET NULL"), nullable=True)

    fecha = db.Column(
        db.Date,
        nullable=False,
        default=datetime.utcnow
    )

    observaciones = db.Column(db.String(255))
    novedad_vista = db.Column(db.Boolean, nullable=False, default=False)
    promo_cantidad = db.Column(db.Integer, nullable=False, default=1)
    promo_foto = db.Column(db.JSON, nullable=True)  # {precio, productos} de la promo si cambió con el mes ya cerrado

    # relaciones
    productos = db.relationship("VisitProduct", backref="visit", lazy=True)
    servicios = db.relationship("VisitServicio", backref="visit", lazy=True, cascade="all, delete-orphan")
    casa = db.relationship("Casa", backref="visitas")
    promo = db.relationship("Promo", backref="visitas")
    usuario = db.relationship("User", backref="visitas_creadas") # NUEVA RELACIÓN

    def __repr__(self):
        return f"<Visit casa={self.casa_id} fecha={self.fecha}>"
    
    def productos_sueltos(self):
        """[(VisitProduct, cantidad)] sin lo que ya incluye la promo."""
        from app.services.promos import cobertura
        cub = cobertura(self)
        out = []
        for vp in self.productos:
            cant = float(vp.cantidad)
            usado = min(cant, cub.get(vp.product_id, 0.0))
            if usado:
                cub[vp.product_id] -= usado
            if cant - usado > 0:
                out.append((vp, round(cant - usado, 2)))
        return out

    def calcular_total(self, mes_cerrado=None):
        from app.models.abono_historico import AbonoHistorico
        
        total = 0.0
        if mes_cerrado is None:
            mes_cerrado = AbonoHistorico.query.filter_by(mes=self.fecha.month, anio=self.fecha.year).first() is not None

        from app.services.promos import cobertura, precio as precio_promo
        if self.promo:
            total += precio_promo(self) * (self.promo_cantidad or 1)

        cub = cobertura(self)
        for vp in self.productos:
            cant = float(vp.cantidad)
            usado = min(cant, cub.get(vp.product_id, 0.0))
            if usado:
                cub[vp.product_id] -= usado
                cant -= usado
            if mes_cerrado and vp.precio_unitario:
                total += cant * float(vp.precio_unitario)
            else:
                total += cant * float(vp.product.precio)

        for vs in self.servicios:
            total += float(vs.precio or 0)

        return round(total, 2)
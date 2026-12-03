from app import db
from sqlalchemy import UniqueConstraint
from datetime import datetime
from app.utils import proporcional_aplica
from app.greenville import es_greenville, codigo_barrio_greenville

class Casa(db.Model):
    __tablename__ = "casas"

    __table_args__ = (
        UniqueConstraint(
            "country_id",
            "barrio_id",
            "numero",
            name="uq_casa_country_barrio_numero"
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
    proporcional_pendiente = db.Column(db.Numeric(10, 2), nullable=True)
    saldo_a_favor = db.Column(db.Numeric(10, 2), default=0, nullable=True)
    cobro_alta_inmediato = db.Column(db.Boolean, default=False, nullable=False)

    inactivado_por = db.Column(db.String(100), nullable=True)
    fecha_inactivacion = db.Column(db.DateTime, nullable=True)
    pausado = db.Column(db.Boolean, default=False, nullable=False)

    def __repr__(self):
        return f"<Casa {self.numero}>"
    
    def obtener_gastos_mensuales(self, mes, anio, hist=None):
        from app.models.abono_historico import AbonoHistorico
        total_extras = 0

        if hist is None:
            hist = AbonoHistorico.query.filter_by(casa_id=self.id, mes=mes, anio=anio).first()
        mes_cerrado = hist is not None

        for visita in self.visitas:
            if visita.fecha.month == mes and visita.fecha.year == anio:
                # No cobrar visitas anteriores a la fecha de alta del cliente en el sistema
                if self.fecha_creacion:
                    _fv = visita.fecha.date() if isinstance(visita.fecha, datetime) else visita.fecha
                    _fa = self.fecha_creacion.date() if isinstance(self.fecha_creacion, datetime) else self.fecha_creacion
                    if (_fv.year, _fv.month) < (_fa.year, _fa.month):
                        continue
                for vp in visita.productos:
                    if mes_cerrado and vp.precio_unitario:
                        total_extras += float(vp.cantidad) * float(vp.precio_unitario)
                    else:
                        total_extras += float(vp.cantidad) * float(vp.product.precio)

                if visita.promo:
                    total_extras += float(visita.promo.precio)

        # Verificar si hay pausa activa en este mes
        mes_actual = (anio, mes)
        pausa_en_mes = False
        for p in self.historial_pausas:
            inicio = (p.desde.year, p.desde.month)
            if p.hasta:
                fin = (p.hasta.year, p.hasta.month)
                cond_fin = fin >= mes_actual if p.hasta.day == 1 else fin > mes_actual
            else:
                cond_fin = True
            if inicio <= mes_actual and cond_fin:
                pausa_en_mes = True
                break

        _fref = None
        _has_pend = self.proporcional_pendiente is not None and float(self.proporcional_pendiente or 0) > 0
        if self.fecha_reactivacion and (proporcional_aplica(self.fecha_reactivacion) or _has_pend):
            _fref = self.fecha_reactivacion
        elif self.fecha_creacion and (proporcional_aplica(self.fecha_creacion) or _has_pend):
            _fref = self.fecha_creacion
        es_mes_alta = bool(_fref and _fref.month == mes and _fref.year == anio and not self.cobro_alta_inmediato)
        if pausa_en_mes:
            abono_final = 0.0
        elif es_mes_alta:
            if _fref.day > 14:
                abono_final = 0.0
                total_extras = 0.0
            else:
                if hist:
                    abono_final = float(hist.monto)
                elif self.proporcional_pendiente is not None and float(self.proporcional_pendiente) > 0:
                    abono_final = float(self.proporcional_pendiente)
                else:
                    _dia = _fref.day
                    _sem = 1 if _dia <= 7 else 2
                    _dias = [int(d) for d in (self.dia_visita or '').split(',') if d.strip().isdigit()]
                    if _dias and max(_dias) < _fref.weekday():
                        _sem += 1
                    abono_final = round(float(self.precio_base or 0) / 4 * max(0, 5 - _sem), 2)
        elif hist:
            abono_final = float(hist.monto)
        else:
            abono_final = float(self.precio_base or 0)

        return {
            "abono": abono_final,
            "extras": round(total_extras, 2),
            "total": round(abono_final + total_extras, 2)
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
        saldo = 0.0
        historiales_ordenados = sorted(self.historial_abonos, key=lambda x: (x.anio, x.mes))

        _fa = None
        if self.fecha_creacion:
            _fa = self.fecha_creacion.date() if isinstance(self.fecha_creacion, datetime) else self.fecha_creacion

        # Pre-indexar visitas por (anio, mes) para evitar escanear toda la lista en cada iteración
        _visitas_por_mes = {}
        for v in self.visitas:
            key = (v.fecha.year, v.fecha.month)
            if key not in _visitas_por_mes:
                _visitas_por_mes[key] = []
            _visitas_por_mes[key].append(v)

        for hist in historiales_ordenados:
            if hist.anio < anio or (hist.anio == anio and hist.mes < mes):
                if _fa and (hist.anio, hist.mes) < (_fa.year, _fa.month):
                    continue

                pagado_hist = float(getattr(hist, 'monto_pagado', 0) or 0)

                if getattr(hist, 'pagado', False) and pagado_hist == 0:
                    cobrado_por = getattr(hist, 'cobrado_por', '') or ''
                    if 'SISTEMA' not in cobrado_por:
                        continue

                gastos = self._calcular_gastos_mensuales(hist.mes, hist.anio, hist=hist, visitas_mes=_visitas_por_mes.get((hist.anio, hist.mes), []))
                total_hist = gastos['total']

                contribucion = total_hist - pagado_hist
                saldo += contribucion

        saldo += float(self.saldo_a_favor or 0)
        return round(saldo, 2)

    def _calcular_gastos_mensuales(self, mes, anio, hist, visitas_mes):
        """Igual que obtener_gastos_mensuales pero recibe visitas ya filtradas por mes."""
        total_extras = 0
        mes_cerrado = hist is not None

        _fa = self.fecha_creacion.date() if isinstance(self.fecha_creacion, datetime) else self.fecha_creacion if self.fecha_creacion else None

        for visita in visitas_mes:
            if _fa:
                _fv = visita.fecha.date() if isinstance(visita.fecha, datetime) else visita.fecha
                if (_fv.year, _fv.month) < (_fa.year, _fa.month):
                    continue
            for vp in visita.productos:
                if mes_cerrado and vp.precio_unitario:
                    total_extras += float(vp.cantidad) * float(vp.precio_unitario)
                else:
                    total_extras += float(vp.cantidad) * float(vp.product.precio)
            if visita.promo:
                total_extras += float(visita.promo.precio)

        mes_actual = (anio, mes)
        pausa_en_mes = False
        for p in self.historial_pausas:
            inicio = (p.desde.year, p.desde.month)
            if p.hasta:
                fin = (p.hasta.year, p.hasta.month)
                cond_fin = fin >= mes_actual if p.hasta.day == 1 else fin > mes_actual
            else:
                cond_fin = True
            if inicio <= mes_actual and cond_fin:
                pausa_en_mes = True
                break

        _fref = None
        _has_pend = self.proporcional_pendiente is not None and float(self.proporcional_pendiente or 0) > 0
        if self.fecha_reactivacion and (proporcional_aplica(self.fecha_reactivacion) or _has_pend):
            _fref = self.fecha_reactivacion
        elif self.fecha_creacion and (proporcional_aplica(self.fecha_creacion) or _has_pend):
            _fref = self.fecha_creacion
        es_mes_alta = bool(_fref and _fref.month == mes and _fref.year == anio and not self.cobro_alta_inmediato)
        if pausa_en_mes:
            abono_final = 0.0
        elif es_mes_alta:
            if _fref.day > 14:
                abono_final = 0.0
                total_extras = 0.0
            else:
                if hist:
                    abono_final = float(hist.monto)
                elif self.proporcional_pendiente is not None and float(self.proporcional_pendiente) > 0:
                    abono_final = float(self.proporcional_pendiente)
                else:
                    _dia = _fref.day
                    _sem = 1 if _dia <= 7 else 2
                    _dias = [int(d) for d in (self.dia_visita or '').split(',') if d.strip().isdigit()]
                    if _dias and max(_dias) < _fref.weekday():
                        _sem += 1
                    abono_final = round(float(self.precio_base or 0) / 4 * max(0, 5 - _sem), 2)
        elif hist:
            abono_final = float(hist.monto)
        else:
            abono_final = float(self.precio_base or 0)

        return {
            "abono": abono_final,
            "extras": round(total_extras, 2),
            "total": round(abono_final + total_extras, 2)
        }


class HistorialAumento(db.Model):
    __tablename__ = "historial_aumentos"
    id = db.Column(db.Integer, primary_key=True)
    fecha = db.Column(db.DateTime, default=datetime.now)
    descripcion = db.Column(db.String(255), nullable=False)
    casas_afectadas = db.Column(db.Integer, nullable=False)
    mes_desde = db.Column(db.Integer, nullable=True)
    anio_desde = db.Column(db.Integer, nullable=True)

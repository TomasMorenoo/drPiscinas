from app import db
from datetime import date

# La base rechaza pausas superpuestas o al revés aunque el código falle. Solo mira lo que se carga o se cambia.
REGLA_SIN_SUPERPONER = (
    """
    CREATE OR REPLACE FUNCTION public.pausa_sin_superponer() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
        IF NEW.hasta IS NOT NULL AND NEW.hasta <= NEW.desde THEN
            RAISE EXCEPTION 'La reanudación tiene que ser posterior a la pausa' USING ERRCODE = 'check_violation';
        END IF;
        PERFORM 1 FROM public.casas WHERE id = NEW.casa_id FOR UPDATE;
        IF EXISTS (
            SELECT 1 FROM public.pausas p
            WHERE p.casa_id = NEW.casa_id AND p.id <> NEW.id
              AND (p.hasta IS NULL OR p.hasta > p.desde)
              AND p.desde < COALESCE(NEW.hasta, 'infinity'::date)
              AND NEW.desde < COALESCE(p.hasta, 'infinity'::date)
        ) THEN
            RAISE EXCEPTION 'La pausa se superpone con otra de la misma casa' USING ERRCODE = 'exclusion_violation';
        END IF;
        RETURN NEW;
    END $$
    """,
    "DROP TRIGGER IF EXISTS pausa_sin_superponer ON public.pausas",
    """
    CREATE TRIGGER pausa_sin_superponer BEFORE INSERT OR UPDATE OF casa_id, desde, hasta ON public.pausas
    FOR EACH ROW EXECUTE FUNCTION public.pausa_sin_superponer()
    """,
)


class Pausa(db.Model):
    __tablename__ = "pausas"

    id = db.Column(db.Integer, primary_key=True)
    casa_id = db.Column(db.Integer, db.ForeignKey("casas.id"), nullable=False)
    desde = db.Column(db.Date, nullable=False)
    hasta = db.Column(db.Date, nullable=True)
    pausado_por = db.Column(db.String(100), nullable=True)
    dia_visita = db.Column(db.String(20), nullable=True)  # los días que tenía al reanudar

    reanudada_en = db.Column(db.DateTime, nullable=True)
    fecha_reactivacion_previa = db.Column(db.DateTime, nullable=True)
    proporcional_pendiente_previo = db.Column(db.Numeric(10, 2), nullable=True)

    casa = db.relationship("Casa", backref=db.backref("historial_pausas", lazy=True, cascade="all, delete-orphan"))


@db.event.listens_for(Pausa.__table__, 'after_create')
def _crear_regla(tabla, conexion, **_):
    if conexion.dialect.name == 'postgresql':
        for sql in REGLA_SIN_SUPERPONER:
            conexion.exec_driver_sql(sql)

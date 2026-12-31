from app import create_app, db
from sqlalchemy import text

# Inicializamos la app para tener contexto de la base de datos
app = create_app()

def _run(sql, params=None):
    """Ejecuta un statement, hace commit, e imprime error sin abortar el resto."""
    try:
        db.session.execute(text(sql), params or {})
        db.session.commit()
    except Exception as e:
        db.session.rollback()
        print(f"  WARN: {e}")


def migrar_base_de_datos():
    with app.app_context():
        _run("ALTER TABLE users ADD COLUMN IF NOT EXISTS sesion INTEGER NOT NULL DEFAULT 0;")

        print("Creando tabla auditoria_logs...")
        _run("""
            CREATE TABLE IF NOT EXISTS auditoria_logs (
                id SERIAL PRIMARY KEY,
                fecha TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                usuario VARCHAR(100) NOT NULL,
                accion VARCHAR(100) NOT NULL,
                detalle TEXT
            );
        """)
        _run("ALTER TABLE auditoria_logs ADD COLUMN IF NOT EXISTS ip VARCHAR(45);")

        print("Creando tabla historial_aumentos...")
        _run("""
            CREATE TABLE IF NOT EXISTS historial_aumentos (
                id SERIAL PRIMARY KEY,
                fecha TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                descripcion VARCHAR(255) NOT NULL,
                casas_afectadas INTEGER NOT NULL,
                mes_desde INTEGER,
                anio_desde INTEGER
            );
        """)

        print("Creando tabla historial_aumentos_detalle...")
        _run("""
            CREATE TABLE IF NOT EXISTS historial_aumentos_detalle (
                id SERIAL PRIMARY KEY,
                aumento_id INTEGER NOT NULL REFERENCES historial_aumentos(id) ON DELETE CASCADE,
                casa_id INTEGER NOT NULL,
                casa_nombre VARCHAR(200) NOT NULL,
                cliente VARCHAR(100),
                precio_viejo NUMERIC(10,2) NOT NULL,
                precio_nuevo NUMERIC(10,2) NOT NULL
            );
        """)
        _run("CREATE INDEX IF NOT EXISTS ix_historial_aumentos_detalle_aumento_id ON historial_aumentos_detalle (aumento_id);")

        print("Columnas abonos_historicos...")
        _run("ALTER TABLE abonos_historicos ADD COLUMN IF NOT EXISTS transaccion_id VARCHAR(100);")
        _run("ALTER TABLE abonos_historicos ADD COLUMN IF NOT EXISTS detalle_pagos TEXT;")
        _run("ALTER TABLE abonos_historicos ADD COLUMN IF NOT EXISTS monto_pagado_usd NUMERIC(10,2);")
        _run("ALTER TABLE abonos_historicos ADD COLUMN IF NOT EXISTS cotizacion_usd NUMERIC(10,2);")
        _run("ALTER TABLE abonos_historicos ADD COLUMN IF NOT EXISTS doble_instancia_enviada BOOLEAN NOT NULL DEFAULT FALSE;")

        print("Columnas casas...")
        _run("ALTER TABLE casas ADD COLUMN IF NOT EXISTS telefono VARCHAR(50);")
        _run("ALTER TABLE casas ADD COLUMN IF NOT EXISTS email VARCHAR(120);")
        _run("ALTER TABLE casas ADD COLUMN IF NOT EXISTS pausado BOOLEAN NOT NULL DEFAULT FALSE;")

        print("Columnas grupos_clientes...")
        _run("ALTER TABLE grupos_clientes ADD COLUMN IF NOT EXISTS saldo_a_favor NUMERIC(10,2) NOT NULL DEFAULT 0;")
        _run("ALTER TABLE grupos_clientes ADD COLUMN IF NOT EXISTS saldo_desde_mes INTEGER;")
        _run("ALTER TABLE grupos_clientes ADD COLUMN IF NOT EXISTS saldo_desde_anio INTEGER;")

        print("Tabla pausas...")
        _run("""
            CREATE TABLE IF NOT EXISTS pausas (
                id SERIAL PRIMARY KEY,
                casa_id INTEGER NOT NULL REFERENCES casas(id),
                desde DATE NOT NULL,
                hasta DATE
            );
        """)
        _run("ALTER TABLE pausas ADD COLUMN IF NOT EXISTS pausado_por VARCHAR(100);")

        print("Tabla plantillas_mensaje...")
        _run("""
            CREATE TABLE IF NOT EXISTS plantillas_mensaje (
                id SERIAL PRIMARY KEY,
                nombre VARCHAR(100) NOT NULL,
                activa BOOLEAN NOT NULL DEFAULT FALSE,
                creada_en TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                texto_intro_individual TEXT,
                label_al_dia VARCHAR(200),
                label_total VARCHAR(200),
                label_detalle VARCHAR(200),
                label_mantenimiento VARCHAR(200),
                label_productos VARCHAR(200),
                label_saldo_anterior VARCHAR(200),
                label_entregado VARCHAR(200),
                cierre VARCHAR(200),
                texto_intro_grupo TEXT,
                label_saldo_favor TEXT
            );
        """)
        _run("ALTER TABLE plantillas_mensaje ADD COLUMN IF NOT EXISTS template_individual TEXT;")
        _run("ALTER TABLE plantillas_mensaje ADD COLUMN IF NOT EXISTS template_grupo TEXT;")
        _run("ALTER TABLE plantillas_mensaje ADD COLUMN IF NOT EXISTS template_recordatorio TEXT;")
        _run("""
            INSERT INTO plantillas_mensaje (nombre, activa)
            SELECT 'Plantilla Default', TRUE
            WHERE NOT EXISTS (SELECT 1 FROM plantillas_mensaje);
        """)

        print("Indices...")
        _run("CREATE INDEX IF NOT EXISTS idx_abono_casa_mes_anio ON abonos_historicos (casa_id, mes, anio);")
        _run("CREATE INDEX IF NOT EXISTS idx_casa_activo ON casas (activo);")
        _run("CREATE INDEX IF NOT EXISTS idx_casa_grupo_id ON casas (grupo_id);")
        _run("CREATE INDEX IF NOT EXISTS idx_visit_casa_id ON visits (casa_id);")
        _run("CREATE INDEX IF NOT EXISTS idx_visit_fecha ON visits (fecha);")

        print("Tabla movimientos_stock...")
        _run("ALTER TABLE products ADD COLUMN IF NOT EXISTS stock_actual NUMERIC(10,2) NOT NULL DEFAULT 0;")
        _run("ALTER TABLE products ADD COLUMN IF NOT EXISTS eliminado BOOLEAN NOT NULL DEFAULT FALSE;")
        _run("ALTER TABLE products DROP CONSTRAINT IF EXISTS products_nombre_key;")
        _run("""
            CREATE UNIQUE INDEX IF NOT EXISTS uq_products_nombre_activo
            ON products (LOWER(BTRIM(nombre)))
            WHERE eliminado = FALSE;
        """)
        _run("""
            CREATE TABLE IF NOT EXISTS movimientos_stock (
                id SERIAL PRIMARY KEY,
                product_id INTEGER NOT NULL REFERENCES products(id),
                tipo VARCHAR(20) NOT NULL,
                cantidad NUMERIC(10,2) NOT NULL,
                motivo VARCHAR(200),
                usuario VARCHAR(100),
                fecha TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                visit_id INTEGER REFERENCES visits(id)
            );
        """)

        print("Saldo previo en grupos_clientes...")
        _run("ALTER TABLE grupos_clientes ADD COLUMN IF NOT EXISTS saldo_a_favor_previo NUMERIC(10,2);")
        _run("ALTER TABLE grupos_clientes ADD COLUMN IF NOT EXISTS saldo_desde_mes_previo INTEGER;")
        _run("ALTER TABLE grupos_clientes ADD COLUMN IF NOT EXISTS saldo_desde_anio_previo INTEGER;")

        print("ultimo_saldo_aplicado en grupos_clientes...")
        _run("ALTER TABLE grupos_clientes ADD COLUMN IF NOT EXISTS ultimo_saldo_aplicado NUMERIC(10,2);")

        print("Proporcional primer mes...")
        _run("ALTER TABLE casas ADD COLUMN IF NOT EXISTS dia_visita VARCHAR(20);")
        _run("ALTER TABLE casas ALTER COLUMN dia_visita TYPE VARCHAR(20) USING dia_visita::TEXT;")
        _run("ALTER TABLE casas ADD COLUMN IF NOT EXISTS proporcional_pendiente NUMERIC(10,2);")
        _run("ALTER TABLE abonos_historicos ADD COLUMN IF NOT EXISTS proporcional_anterior NUMERIC(10,2);")

        print("Fecha reactivacion...")
        _run("ALTER TABLE casas ADD COLUMN IF NOT EXISTS fecha_reactivacion TIMESTAMP;")

        print("Saldo a favor individual por casa...")
        _run("ALTER TABLE casas ADD COLUMN IF NOT EXISTS saldo_a_favor NUMERIC(10,2) DEFAULT 0;")
        _run("ALTER TABLE casas ADD COLUMN IF NOT EXISTS cobro_alta_inmediato BOOLEAN NOT NULL DEFAULT FALSE;")

        print("Tabla push_subscriptions...")
        _run("""
            CREATE TABLE IF NOT EXISTS push_subscriptions (
                id SERIAL PRIMARY KEY,
                user_id INTEGER NOT NULL REFERENCES users(id),
                endpoint TEXT NOT NULL UNIQUE,
                p256dh TEXT NOT NULL,
                auth TEXT NOT NULL
            );
        """)

        print("Tabla visit_media...")
        _run("""
            CREATE TABLE IF NOT EXISTS visit_media (
                id SERIAL PRIMARY KEY,
                visit_id INTEGER NOT NULL REFERENCES visits(id) ON DELETE CASCADE,
                filename VARCHAR(255) NOT NULL,
                tipo VARCHAR(10) NOT NULL,
                subido_por VARCHAR(100),
                fecha TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
        """)

        print("Novedad vista en visits...")
        _run("ALTER TABLE visits ADD COLUMN IF NOT EXISTS novedad_vista BOOLEAN NOT NULL DEFAULT FALSE;")

        print("Limpieza de proporcionales huerfanos ya cerrados en meses pasados...")
        _run("""
            UPDATE casas
            SET proporcional_pendiente = NULL
            WHERE proporcional_pendiente IS NOT NULL
              AND id IN (
                  SELECT c.id FROM casas c
                  WHERE (
                      (c.fecha_reactivacion IS NOT NULL AND c.fecha_reactivacion < '2026-11-01')
                      OR (c.fecha_reactivacion IS NULL AND c.fecha_creacion IS NOT NULL AND c.fecha_creacion < '2026-11-01')
                  )
                  AND EXISTS (
                      SELECT 1 FROM cierres_mes cm
                      WHERE (cm.anio > EXTRACT(YEAR FROM COALESCE(c.fecha_reactivacion, c.fecha_creacion))
                             OR (cm.anio = EXTRACT(YEAR FROM COALESCE(c.fecha_reactivacion, c.fecha_creacion))
                                 AND cm.mes > EXTRACT(MONTH FROM COALESCE(c.fecha_reactivacion, c.fecha_creacion))))
                  )
              );
        """)

        print("Servicios (catálogo y por visita)...")
        _run("""
            CREATE TABLE IF NOT EXISTS servicios (
                id SERIAL PRIMARY KEY,
                nombre VARCHAR(120) NOT NULL,
                precio NUMERIC(10,2),
                activo BOOLEAN NOT NULL DEFAULT TRUE,
                eliminado BOOLEAN NOT NULL DEFAULT FALSE
            );
        """)
        _run("""
            CREATE TABLE IF NOT EXISTS visit_servicios (
                id SERIAL PRIMARY KEY,
                visit_id INTEGER NOT NULL REFERENCES visits(id) ON DELETE CASCADE,
                servicio_id INTEGER REFERENCES servicios(id),
                descripcion VARCHAR(150) NOT NULL,
                precio NUMERIC(10,2) NOT NULL DEFAULT 0
            );
        """)
        _run("CREATE INDEX IF NOT EXISTS idx_visit_servicio_visit ON visit_servicios(visit_id);")

        print("Cantidad de promos por visita...")
        _run("ALTER TABLE visits ADD COLUMN IF NOT EXISTS promo_cantidad INTEGER NOT NULL DEFAULT 1;")

        print("Casas eliminadas (borrado que conserva historial)...")
        _run("ALTER TABLE casas ADD COLUMN IF NOT EXISTS eliminada BOOLEAN NOT NULL DEFAULT FALSE;")
        _run("ALTER TABLE casas DROP CONSTRAINT IF EXISTS uq_casa_country_barrio_numero;")
        _run("CREATE UNIQUE INDEX IF NOT EXISTS uq_casa_country_barrio_numero_viva ON casas (country_id, barrio_id, numero) WHERE NOT eliminada;")

        print("Recargo por vencimiento en plantillas...")
        _run("ALTER TABLE plantillas_mensaje ADD COLUMN IF NOT EXISTS recargo_pct NUMERIC(5,2) NOT NULL DEFAULT 15;")
        _run("ALTER TABLE plantillas_mensaje ADD COLUMN IF NOT EXISTS recargo_dia INTEGER NOT NULL DEFAULT 11;")

        print("Intereses por mora...")
        _run("ALTER TABLE abonos_historicos ADD COLUMN IF NOT EXISTS recargo NUMERIC(10,2);")
        _run("ALTER TABLE abonos_historicos ADD COLUMN IF NOT EXISTS recargo_pct NUMERIC(5,2);")
        _run("ALTER TABLE abonos_historicos ADD COLUMN IF NOT EXISTS recargo_fecha TIMESTAMP;")
        _run("ALTER TABLE abonos_historicos ADD COLUMN IF NOT EXISTS recargo_perdonado BOOLEAN NOT NULL DEFAULT FALSE;")
        _run("ALTER TABLE abonos_historicos ADD COLUMN IF NOT EXISTS recargo_txn VARCHAR(36);")

        print("Pausas: deshacer reanudación y sin duplicados...")
        _run("ALTER TABLE pausas ADD COLUMN IF NOT EXISTS reanudada_en TIMESTAMP;")
        _run("ALTER TABLE pausas ADD COLUMN IF NOT EXISTS fecha_reactivacion_previa TIMESTAMP;")
        _run("ALTER TABLE pausas ADD COLUMN IF NOT EXISTS proporcional_pendiente_previo NUMERIC(10,2);")
        _run("""
            DELETE FROM pausas p USING pausas q
            WHERE p.casa_id = q.casa_id AND p.desde = q.desde
              AND p.hasta IS NOT DISTINCT FROM q.hasta AND p.id > q.id;
        """)
        _run("CREATE UNIQUE INDEX IF NOT EXISTS uq_pausa_abierta ON pausas (casa_id) WHERE hasta IS NULL;")

        print("Pausas: 'hasta' pasa a ser el día de reanudación (una sola vez)...")
        _run("""
            WITH f AS (
                INSERT INTO configuraciones (clave, valor) VALUES ('pausas_hasta_reanuda', 'true')
                ON CONFLICT (clave) DO NOTHING RETURNING 1
            )
            UPDATE pausas SET hasta = (hasta + INTERVAL '1 month')::date
            WHERE EXISTS (SELECT 1 FROM f) AND hasta IS NOT NULL
              AND EXTRACT(DAY FROM hasta) = 1 AND hasta >= desde;
        """)

        print("Nombres de clientes con mayúscula en cada palabra...")
        try:
            from app.utils import nombre_propio
            filas = db.session.execute(text("SELECT id, nombre_cliente FROM casas WHERE nombre_cliente IS NOT NULL")).fetchall()
            cambios = [{"id": i, "n": nombre_propio(n)} for i, n in filas if nombre_propio(n) != n]
            if cambios:
                db.session.execute(text("UPDATE casas SET nombre_cliente = :n WHERE id = :id"), cambios)
            db.session.commit()
            print(f"  {len(cambios)} nombres corregidos.")
        except Exception as e:
            db.session.rollback()
            print(f"  WARN: {e}")

        print("Semana: asignaciones por día y reemplazos por fecha...")
        _run("""
            CREATE TABLE IF NOT EXISTS asignaciones (
                id SERIAL PRIMARY KEY,
                casa_id INTEGER NOT NULL REFERENCES casas(id) ON DELETE CASCADE,
                dia INTEGER NOT NULL,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                CONSTRAINT uq_asignacion_casa_dia UNIQUE (casa_id, dia)
            );
        """)
        _run("CREATE INDEX IF NOT EXISTS idx_asignacion_user ON asignaciones(user_id);")
        _run("""
            CREATE TABLE IF NOT EXISTS reemplazos (
                id SERIAL PRIMARY KEY,
                fecha DATE NOT NULL,
                casa_id INTEGER NOT NULL REFERENCES casas(id) ON DELETE CASCADE,
                de_user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                CONSTRAINT uq_reemplazo_fecha_casa UNIQUE (fecha, casa_id)
            );
        """)

        print("Recorrido: orden, info para el empleado, tiempos y fotos...")
        _run("ALTER TABLE asignaciones ADD COLUMN IF NOT EXISTS orden INTEGER;")
        _run("ALTER TABLE casas ADD COLUMN IF NOT EXISTS notas_empleado TEXT;")
        _run("ALTER TABLE visit_media ADD COLUMN IF NOT EXISTS momento VARCHAR(10);")
        _run("""
            CREATE TABLE IF NOT EXISTS paradas (
                id SERIAL PRIMARY KEY,
                uuid VARCHAR(36) NOT NULL UNIQUE,
                casa_id INTEGER NOT NULL REFERENCES casas(id) ON DELETE CASCADE,
                user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
                visit_id INTEGER REFERENCES visits(id) ON DELETE SET NULL,
                fecha DATE NOT NULL,
                estado VARCHAR(15) NOT NULL,
                motivo VARCHAR(200),
                orden_plan INTEGER,
                orden_elegido INTEGER,
                llegada TIMESTAMP,
                inicio TIMESTAMP,
                fin TIMESTAMP,
                cierre TIMESTAMP NOT NULL,
                segundos INTEGER,
                sin_senal BOOLEAN NOT NULL DEFAULT FALSE,
                subida_en TIMESTAMP NOT NULL
            );
        """)
        _run("ALTER TABLE paradas ADD COLUMN IF NOT EXISTS motor_propio BOOLEAN NOT NULL DEFAULT FALSE;")
        _run("ALTER TABLE paradas ADD COLUMN IF NOT EXISTS sin_fotos BOOLEAN NOT NULL DEFAULT FALSE;")
        _run("CREATE INDEX IF NOT EXISTS idx_parada_fecha ON paradas(fecha);")
        _run("CREATE INDEX IF NOT EXISTS idx_parada_casa ON paradas(casa_id);")

        print("Casas que no usan producto...")
        _run("ALTER TABLE casas ADD COLUMN IF NOT EXISTS no_usa_producto BOOLEAN NOT NULL DEFAULT FALSE;")

        print("Guía de cada casa...")
        _run("""
            CREATE TABLE IF NOT EXISTS casa_guias (
                id SERIAL PRIMARY KEY,
                casa_id INTEGER NOT NULL REFERENCES casas(id) ON DELETE CASCADE,
                filename VARCHAR(255) NOT NULL,
                tipo VARCHAR(10) NOT NULL,
                nombre VARCHAR(150) NOT NULL,
                subido_por VARCHAR(100),
                fecha TIMESTAMP
            );
        """)
        _run("CREATE INDEX IF NOT EXISTS idx_casa_guia_casa ON casa_guias(casa_id);")

        print("Un empleado por casa...")
        _run("ALTER TABLE casas ADD COLUMN IF NOT EXISTS empleado_id INTEGER REFERENCES users(id) ON DELETE SET NULL;")
        _run("""
            UPDATE casas c SET empleado_id = (
                SELECT a.user_id FROM asignaciones a WHERE a.casa_id = c.id
                GROUP BY a.user_id ORDER BY COUNT(*) DESC, MIN(a.dia) LIMIT 1
            )
            WHERE c.empleado_id IS NULL AND EXISTS (SELECT 1 FROM asignaciones a WHERE a.casa_id = c.id);
        """)

        print("Faltas, ayudas entre equipos y casas que pasan de día...")
        _run("ALTER TABLE reemplazos ALTER COLUMN de_user_id DROP NOT NULL;")
        _run("ALTER TABLE reemplazos ADD COLUMN IF NOT EXISTS tomada BOOLEAN NOT NULL DEFAULT FALSE;")
        _run("""
            DO $$ BEGIN
                IF to_regclass('faltas') IS NULL THEN
                    CREATE TABLE faltas (
                        id SERIAL PRIMARY KEY,
                        fecha DATE NOT NULL,
                        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                        CONSTRAINT uq_falta_fecha_user UNIQUE (fecha, user_id)
                    );
                    INSERT INTO faltas (fecha, user_id)
                        SELECT DISTINCT fecha, de_user_id FROM reemplazos WHERE de_user_id IS NOT NULL;
                END IF;
            END $$;
        """)
        _run("""
            CREATE TABLE IF NOT EXISTS pases (
                id SERIAL PRIMARY KEY,
                casa_id INTEGER NOT NULL REFERENCES casas(id) ON DELETE CASCADE,
                de_fecha DATE NOT NULL,
                a_fecha DATE NOT NULL,
                CONSTRAINT uq_pase_casa_fecha UNIQUE (casa_id, a_fecha)
            );
        """)
        _run("ALTER TABLE pases ADD COLUMN IF NOT EXISTS orden INTEGER;")
        _run("ALTER TABLE pases ADD COLUMN IF NOT EXISTS user_id INTEGER REFERENCES users(id) ON DELETE SET NULL;")
        _run("ALTER TABLE reemplazos ADD COLUMN IF NOT EXISTS orden INTEGER;")
        _run("""
            CREATE TABLE IF NOT EXISTS casas_en_curso (
                casa_id INTEGER PRIMARY KEY REFERENCES casas(id) ON DELETE CASCADE,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                desde TIMESTAMP NOT NULL
            );
        """)

        print("Equipos...")
        _run("""
            CREATE TABLE IF NOT EXISTS equipos (
                id SERIAL PRIMARY KEY,
                nombre VARCHAR(60) NOT NULL,
                activo BOOLEAN NOT NULL DEFAULT TRUE
            );
        """)
        for tabla in ('users', 'visits', 'paradas'):
            _run(f"ALTER TABLE {tabla} ADD COLUMN IF NOT EXISTS equipo_id INTEGER REFERENCES equipos(id) ON DELETE SET NULL;")

        print("Camioneta de cada casa y rotaciones...")
        _run("ALTER TABLE casas ADD COLUMN IF NOT EXISTS equipo_id INTEGER REFERENCES equipos(id) ON DELETE SET NULL;")
        _run("""
            UPDATE casas c SET equipo_id = u.equipo_id FROM users u
            WHERE u.id = c.empleado_id AND u.equipo_id IS NOT NULL AND c.equipo_id IS NULL;
        """)
        _run("""
            CREATE TABLE IF NOT EXISTS rotaciones (
                id SERIAL PRIMARY KEY,
                equipo_id INTEGER NOT NULL REFERENCES equipos(id) ON DELETE CASCADE,
                desde DATE NOT NULL,
                pares JSON NOT NULL,
                creada_por VARCHAR(100),
                aplicada_en TIMESTAMP
            );
        """)
        _run("CREATE INDEX IF NOT EXISTS ix_rotaciones_equipo_id ON rotaciones (equipo_id);")

        print("Nombre visible de los usuarios...")
        _run("ALTER TABLE users ADD COLUMN IF NOT EXISTS nombre VARCHAR(64);")

        print("Piletas que quedan llenando o vaciando...")
        _run("""
            DO $$ BEGIN
                IF to_regclass('tipos_pendiente') IS NULL THEN
                    CREATE TABLE tipos_pendiente (
                        id SERIAL PRIMARY KEY,
                        nombre VARCHAR(60) NOT NULL,
                        corte VARCHAR(60) NOT NULL,
                        activo BOOLEAN NOT NULL DEFAULT TRUE
                    );
                END IF;
                IF NOT EXISTS (SELECT 1 FROM tipos_pendiente) THEN
                    INSERT INTO tipos_pendiente (nombre, corte) VALUES
                        ('Llenando la pileta', 'Se frenó el llenado'),
                        ('Vaciando la pileta', 'Se frenó el vaciado');
                END IF;
            END $$;
        """)
        _run("""
            CREATE TABLE IF NOT EXISTS pendientes (
                id SERIAL PRIMARY KEY,
                casa_id INTEGER NOT NULL REFERENCES casas(id) ON DELETE CASCADE,
                tipo_id INTEGER NOT NULL REFERENCES tipos_pendiente(id),
                user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
                visit_id INTEGER REFERENCES visits(id) ON DELETE SET NULL,
                desde TIMESTAMP NOT NULL,
                hasta TIMESTAMP NOT NULL,
                avisado BOOLEAN NOT NULL DEFAULT FALSE,
                cerrado_en TIMESTAMP,
                cerrado_por_id INTEGER REFERENCES users(id) ON DELETE SET NULL
            );
        """)
        _run("ALTER TABLE pendientes ADD COLUMN IF NOT EXISTS por_zona BOOLEAN NOT NULL DEFAULT FALSE;")
        _run("ALTER TABLE pendientes ADD COLUMN IF NOT EXISTS por_casa BOOLEAN NOT NULL DEFAULT FALSE;")
        _run("CREATE UNIQUE INDEX IF NOT EXISTS uq_pendiente_abierto ON pendientes (casa_id, tipo_id) WHERE cerrado_en IS NULL;")
        _run("CREATE INDEX IF NOT EXISTS idx_pendiente_visit ON pendientes (visit_id);")

        print("Usuarios eliminados que conservan su historial...")
        _run("ALTER TABLE users ADD COLUMN IF NOT EXISTS eliminado BOOLEAN NOT NULL DEFAULT FALSE;")
        _run("CREATE UNIQUE INDEX IF NOT EXISTS uq_users_username_activo ON users (lower(btrim(username))) WHERE eliminado = false;")
        _run("ALTER TABLE users DROP CONSTRAINT IF EXISTS users_username_key;")

        print("Id del usuario en la auditoría...")
        _run("""
            DO $$ BEGIN
                IF NOT EXISTS (SELECT 1 FROM information_schema.columns
                               WHERE table_name = 'auditoria_logs' AND column_name = 'usuario_id') THEN
                    ALTER TABLE auditoria_logs ADD COLUMN usuario_id INTEGER REFERENCES users(id) ON DELETE SET NULL;
                    UPDATE auditoria_logs a SET usuario_id = u.id FROM users u
                    WHERE lower(u.username) = lower(a.usuario) AND NOT u.eliminado;
                END IF;
            END $$;
        """)
        _run("CREATE INDEX IF NOT EXISTS ix_auditoria_logs_usuario_id ON auditoria_logs (usuario_id);")

        print("Días en que no se trabaja...")
        _run("""
            CREATE TABLE IF NOT EXISTS dias_libres (
                fecha DATE PRIMARY KEY,
                motivo VARCHAR(80) NOT NULL,
                trabaja BOOLEAN NOT NULL DEFAULT FALSE
            );
        """)

        print("Acompañantes de cada visita...")
        _run("""
            CREATE TABLE IF NOT EXISTS acompanantes (
                visit_id INTEGER NOT NULL REFERENCES visits(id) ON DELETE CASCADE,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                equipo_id INTEGER REFERENCES equipos(id) ON DELETE SET NULL,
                PRIMARY KEY (visit_id, user_id)
            );
        """)
        _run("CREATE INDEX IF NOT EXISTS ix_acompanantes_user_id ON acompanantes (user_id);")

        print("Movimientos del saldo a favor de los grupos...")
        _run("""
            CREATE TABLE IF NOT EXISTS movimientos_saldo_grupo (
                id SERIAL PRIMARY KEY,
                grupo_id INTEGER NOT NULL REFERENCES grupos_clientes(id) ON DELETE CASCADE,
                mes INTEGER NOT NULL,
                anio INTEGER NOT NULL,
                usado NUMERIC(10,2) NOT NULL DEFAULT 0,
                generado NUMERIC(10,2) NOT NULL DEFAULT 0,
                desde_mes_previo INTEGER,
                desde_anio_previo INTEGER,
                txns TEXT NOT NULL DEFAULT '',
                fecha TIMESTAMP NOT NULL DEFAULT now()
            );
        """)
        _run("CREATE INDEX IF NOT EXISTS ix_movimientos_saldo_grupo_grupo_id ON movimientos_saldo_grupo (grupo_id);")

        print("Reglas contra duplicados...")
        _run("CREATE UNIQUE INDEX IF NOT EXISTS uq_abono_casa_mes_anio ON abonos_historicos (casa_id, mes, anio);")
        _run("CREATE UNIQUE INDEX IF NOT EXISTS uq_cierre_mes_anio ON cierres_mes (mes, anio);")
        _run("ALTER TABLE visits ADD COLUMN IF NOT EXISTS promo_foto JSON;")
        from app.models.pausa import REGLA_SIN_SUPERPONER
        for sql in REGLA_SIN_SUPERPONER:
            _run(sql)

        print("Precio de cada casa por mes...")
        _run("""
            CREATE TABLE IF NOT EXISTS precios_casa (
                id SERIAL PRIMARY KEY,
                casa_id INTEGER NOT NULL REFERENCES casas(id) ON DELETE CASCADE,
                anio INTEGER NOT NULL,
                mes INTEGER NOT NULL CONSTRAINT ck_precio_casa_mes CHECK (mes BETWEEN 1 AND 12),
                precio NUMERIC(10,2) NOT NULL CONSTRAINT ck_precio_casa_precio CHECK (precio >= 0),
                CONSTRAINT uq_precio_casa_mes UNIQUE (casa_id, anio, mes)
            );
        """)
        _run("ALTER TABLE abonos_historicos ADD COLUMN IF NOT EXISTS recalcular BOOLEAN NOT NULL DEFAULT FALSE;")
        _run("ALTER TABLE abonos_historicos ADD COLUMN IF NOT EXISTS sin_servicio BOOLEAN NOT NULL DEFAULT FALSE;")
        _run("UPDATE abonos_historicos SET sin_servicio = TRUE WHERE cobrado_por = 'BAJA' AND NOT sin_servicio;")
        _run("ALTER TABLE abonos_historicos ADD COLUMN IF NOT EXISTS cobro_alta VARCHAR(12);")
        # Antes la marca estaba en la casa. Un monto por debajo del precio era el proporcional
        _run("""
            UPDATE abonos_historicos h SET cobro_alta = CASE WHEN h.monto > 0 AND h.monto < c.precio_base * 0.8 THEN 'proporcional' ELSE 'completo' END
            FROM casas c WHERE c.id = h.casa_id AND c.cobro_alta_inmediato AND h.cobro_alta IS NULL
              AND h.mes = EXTRACT(MONTH FROM COALESCE(c.fecha_reactivacion, c.fecha_creacion))
              AND h.anio = EXTRACT(YEAR FROM COALESCE(c.fecha_reactivacion, c.fecha_creacion));
        """)
        _run("UPDATE casas SET cobro_alta_inmediato = FALSE WHERE cobro_alta_inmediato;")
        _run("ALTER TABLE casas ADD COLUMN IF NOT EXISTS dia_visita_alta VARCHAR(20);")
        _run("ALTER TABLE casas ADD COLUMN IF NOT EXISTS vueltas JSON;")
        _run("ALTER TABLE casas ADD COLUMN IF NOT EXISTS bajas JSON;")
        _run("UPDATE casas SET vueltas = json_build_array(json_build_array(to_char(fecha_reactivacion, 'YYYY-MM-DD\"T\"HH24:MI:SS'), COALESCE(dia_visita, ''))) WHERE fecha_reactivacion IS NOT NULL AND vueltas IS NULL AND NOT EXISTS (SELECT 1 FROM pausas p WHERE p.casa_id = casas.id AND p.hasta = casas.fecha_reactivacion::date);")
        _run("ALTER TABLE pausas ADD COLUMN IF NOT EXISTS dia_visita VARCHAR(20);")
        _run("UPDATE casas SET dia_visita_alta = COALESCE(dia_visita, '') WHERE dia_visita_alta IS NULL;")
        _run("UPDATE pausas p SET dia_visita = COALESCE(c.dia_visita, '') FROM casas c WHERE c.id = p.casa_id AND p.dia_visita IS NULL AND p.hasta IS NOT NULL;")
        from app.services import precios
        for nombre, historia, actual in precios.cargar_historia():
            print(f"  {nombre}: la historia daba {historia:.0f} y el precio es {actual:.0f}. Queda {actual:.0f}.")

        print("Correcciones puntuales...")
        from app.services import correcciones
        correcciones.aplicar()

        print("Listo.")

if __name__ == "__main__":
    migrar_base_de_datos()

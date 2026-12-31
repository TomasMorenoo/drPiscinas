import io
import os
import re
import subprocess
import sys
import threading
import tempfile
import time
from flask import Blueprint, render_template, redirect, url_for, flash, request, jsonify, Response, send_file, abort, current_app
from flask_login import login_required, current_user
from werkzeug.utils import safe_join, secure_filename
from app.decorators import root_required
from app.models.user import User
from app.services import usuarios
from app.services.usuarios import ROLES
from app.utils import registrar_auditoria
from app.models.casa import Casa
from app.models.abono_historico import AbonoHistorico
from app.models.configuracion import Configuracion
from app import db, cache
from datetime import datetime

ALLOWED_IMAGE_EXTS = {'.jpg', '.jpeg', '.png', '.webp'}

root_bp = Blueprint("root", __name__, url_prefix="/root")

FLAG_PATH = os.path.join(os.getcwd(), 'mantenimiento.flag')

# Estado compartido del restore (single-instance, in-memory)
_restore_state = {"status": "idle", "message": ""}  # idle | running | ok | error
_restore_lock = threading.Lock()


def restaurando():
    return _restore_state["status"] == "running"


_RESET_SEQUENCES_SQL = b"""
DO $$
DECLARE r RECORD;
BEGIN
    FOR r IN
        SELECT sequence_name
        FROM information_schema.sequences
        WHERE sequence_schema = 'public'
    LOOP
        BEGIN
            EXECUTE format(
                'SELECT setval(%L, COALESCE((SELECT MAX(id) FROM %I), 1))',
                r.sequence_name,
                replace(r.sequence_name, '_id_seq', '')
            );
        EXCEPTION WHEN OTHERS THEN NULL;
        END;
    END LOOP;
END $$;
"""


_TRUNCATE_ALL_SQL = b"""
DO $$
DECLARE r RECORD;
BEGIN
    FOR r IN SELECT tablename FROM pg_tables WHERE schemaname = 'public'
    LOOP
        EXECUTE format('TRUNCATE TABLE %I CASCADE', r.tablename);
    END LOOP;
END $$;
"""


# Borra todas las tablas, también las que el backup no conoce (creadas en versiones más nuevas):
# si quedan, sus claves foráneas impiden reemplazar casas, users, etc.
_DROP_ALL_SQL = b"""
DO $$
DECLARE r RECORD;
BEGIN
    FOR r IN SELECT tablename FROM pg_tables WHERE schemaname = 'public'
    LOOP
        EXECUTE format('DROP TABLE IF EXISTS public.%I CASCADE', r.tablename);
    END LOOP;
    FOR r IN SELECT sequencename FROM pg_sequences WHERE schemaname = 'public'
    LOOP
        EXECUTE format('DROP SEQUENCE IF EXISTS public.%I CASCADE', r.sequencename);
    END LOOP;
END $$;
DROP FUNCTION IF EXISTS public.pausa_sin_superponer() CASCADE;
"""

# Líneas del encabezado que fallan entre versiones de Postgres o con otro usuario de base, y no aportan datos.
_LINEAS_OMITIDAS = re.compile(
    rb"^(SET transaction_timeout = .*;|ALTER [^\n]* OWNER TO [^\n]*;|(CREATE|DROP) SCHEMA (IF EXISTS |IF NOT EXISTS )?public;)[ \t\r]*$",
    re.MULTILINE)


def _sin_datos(sql):
    """Separa los bloques COPY para no tocar los datos al omitir líneas."""
    partes = re.split(rb"(^COPY [^\n]* FROM stdin;\r?\n.*?^\\\.\r?$)", sql, flags=re.MULTILINE | re.DOTALL)
    return b"".join(p if i % 2 else _LINEAS_OMITIDAS.sub(b"", p) for i, p in enumerate(partes))


# Recorre el SQL como lo lee psql: lo que queda en el último grupo es un comando \\ fuera de textos y datos.
_COMANDOS_PSQL = re.compile(
    rb"""--[^\n]*|[eE]'(?:[^'\\]|\\.|'')*'|'(?:[^']|'')*'|"[^"]*"|^\\(?:un)?restrict [A-Za-z0-9]+\r?$"""
    rb"""|^COPY (?:[\w .,()]|"[^"\n]*")* FROM stdin;\r?\n(?:.*?^)?\\\.\r?$"""
    rb"""|(?<![\w$\x80-\xff])(\$(?:[A-Za-z_]\w*)?\$).*?\1|[\w\x80-\xff][\w$\x80-\xff]*|(\\|/\*)""",
    re.MULTILINE | re.DOTALL)


def _trae_comandos(sql):
    """Los backups no llevan comandos de psql: uno agregado a mano podría ejecutar programas en el servidor."""
    return any(m.group(2) or m.group(0).upper() == b"PROGRAM" for m in _COMANDOS_PSQL.finditer(sql))


def _primer_error(stderr):
    texto = stderr.decode("utf-8", errors="replace")
    return next((l.split("ERROR:", 1)[1].strip() for l in texto.splitlines() if "ERROR:" in l), texto.strip())[:300]


def _run_restore_bg(sql_path, cmd, env):
    """Restaura en una sola transacción (si algo falla no cambia nada) y después aplica las migraciones."""
    global _restore_state

    def terminar(status, message=""):
        global _restore_state
        with _restore_lock:
            _restore_state = {"status": status, "message": message}

    try:
        with open(sql_path, "rb") as f:
            sql_content = f.read()

        if b"-- PostgreSQL database dump\n" in sql_content.replace(b"\r", b"") and b"-- PostgreSQL database dump complete" not in sql_content:
            terminar("error", "El backup está incompleto (se cortó la descarga). No se restauró nada.")
            return

        if _trae_comandos(sql_content):
            terminar("error", "El archivo tiene comandos que un backup no lleva. No se restauró nada.")
            return

        trae_tablas = re.search(rb"^CREATE TABLE ", sql_content, re.MULTILINE | re.IGNORECASE)
        # session_replication_role = replica evita errores por el orden de las claves foráneas.
        # Requiere superusuario (drPiscinas lo es en Docker).
        # deadlock_timeout largo: si choca con una página que está leyendo, Postgres corta esa consulta y no la restauración.
        sql = (
            b"SET deadlock_timeout = '10s';\n"
            b"SET session_replication_role = replica;\n"
            + (_DROP_ALL_SQL if trae_tablas else _TRUNCATE_ALL_SQL)
            + _sin_datos(sql_content)
            + b"\nSET session_replication_role = DEFAULT;\n"
        )
        estricto = cmd + ["-X", "-q", "-1", "-v", "ON_ERROR_STOP=1"]
        for intento in range(6):
            resultado = subprocess.run(estricto, input=sql, capture_output=True, env=env, timeout=600)
            if b"deadlock detected" not in resultado.stderr:
                break
            time.sleep(1)
        if resultado.returncode != 0:
            terminar("error", f"No se restauró nada, la base quedó como estaba. Motivo: {_primer_error(resultado.stderr)}")
            return

        raiz = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        mig = subprocess.run([sys.executable, "actualizar_base.py"], cwd=raiz, capture_output=True, env=env, timeout=300)

        # Resetear secuencias para evitar UniqueViolation en futuros INSERTs
        subprocess.run(
            cmd, input=_RESET_SEQUENCES_SQL, capture_output=True, env=env, timeout=30
        )

        if mig.returncode != 0:
            terminar("error", "Los datos se restauraron, pero falló la actualización de la base. Reiniciá la app.")
            return
        terminar("ok")

    except subprocess.TimeoutExpired:
        with _restore_lock:
            _restore_state = {"status": "error", "message": "La restauración tardó más de 10 minutos y fue cancelada."}
    except Exception as e:
        with _restore_lock:
            _restore_state = {"status": "error", "message": str(e)}
    finally:
        try:
            os.unlink(sql_path)
        except OSError:
            pass


# ================================================
# PANEL PRINCIPAL
# ================================================
@root_bp.route("/")
@login_required
@root_required
def panel():
    # ── Estado del sistema ───────────────────────────────────────────────────
    from app.models.configuracion import Configuracion
    modo_mantenimiento = bool(Configuracion.get('mantenimiento', False))

    total_clientes = Casa.query.filter_by(activo=True).count()
    total_inactivos = Casa.query.filter_by(activo=False).count()
    total_usuarios = User.activos().filter(User.username != 'root').count()
    total_admins = User.activos().filter(User.username != 'root', User.rol == 'admin').count()

    # ── Imagen de login ──────────────────────────────────────────────────────
    login_filename = Configuracion.get('login_image_filename', None)
    login_image_exists = False
    if login_filename:
        img_path = os.path.join(current_app.static_folder, 'uploads', login_filename)
        login_image_exists = os.path.exists(img_path)

    # ── Usuarios (sin root) ──────────────────────────────────────────────────
    usuarios = User.activos().filter(User.username != 'root').order_by(User.rol, User.username).all()

    tipo_dolar = Configuracion.get('tipo_dolar', 'blue')

    from app.services import semana
    hora_cierre = semana.hora_cierre()
    horas_cierre = list(semana.HORAS_CIERRE)

    return render_template(
        "root/panel.html",
        modo_mantenimiento=modo_mantenimiento,
        login_image_exists=login_image_exists,
        total_clientes=total_clientes,
        total_inactivos=total_inactivos,
        total_usuarios=total_usuarios,
        total_admins=total_admins,
        usuarios=usuarios,
        roles=ROLES,
        tipo_dolar=tipo_dolar,
        hora_cierre=hora_cierre,
        horas_cierre=horas_cierre,
    )


# ================================================
# PREVISUALIZAR PÁGINA DE ERROR 500
# ================================================
@root_bp.route("/test-error-500")
@login_required
@root_required
def test_error_500():
    from flask import render_template as _rt
    return _rt('errors/500.html'), 500


# ================================================
# CONFIGURACIÓN TIPO DE DÓLAR
# ================================================
@root_bp.route("/tipo-dolar", methods=["POST"])
@login_required
@root_required
def set_tipo_dolar():
    tipo = request.form.get("tipo_dolar", "blue")
    if tipo not in ("blue", "mep"):
        flash("Tipo de dólar inválido.", "error")
    else:
        Configuracion.set("tipo_dolar", tipo)
        db.session.commit()
        labels = {"blue": "Dólar Blue", "mep": "Dólar MEP"}
        flash(f"Cotización cambiada a {labels[tipo]}.", "success")
    return redirect(url_for("root.panel"))


# ================================================
# HORA DE CIERRE DEL RECORRIDO
# ================================================
@root_bp.route("/hora-cierre", methods=["POST"])
@login_required
@root_required
def set_hora_cierre():
    from app.services import semana
    try:
        hora = int(request.form.get("hora_cierre", ""))
    except ValueError:
        hora = None
    if hora not in semana.HORAS_CIERRE:
        flash("Hora de cierre inválida.", "error")
    else:
        Configuracion.set("hora_cierre", hora)
        db.session.commit()
        flash("El recorrido ahora no cierra." if hora == semana.SIN_CIERRE else f"El recorrido ahora cierra a las {hora}:00.", "success")
    return redirect(url_for("root.panel"))


# ================================================
# TOGGLE MODO MANTENIMIENTO
# ================================================
@root_bp.route("/toggle-mantenimiento", methods=["POST"])
@login_required
@root_required
def toggle_mantenimiento():
    from app.models.configuracion import Configuracion
    activo = bool(Configuracion.get('mantenimiento', False))
    if activo:
        Configuracion.set('mantenimiento', False)
        db.session.commit()
        flash("✅ Modo mantenimiento desactivado. El sistema está en línea.", "success")
    else:
        Configuracion.set('mantenimiento', True)
        db.session.commit()
        flash("🔧 Modo mantenimiento activado. Solo root puede navegar.", "warning")
    return redirect(url_for('root.panel'))


# ================================================
# CAMBIO DE ROL DE USUARIO
# ================================================
@root_bp.route("/usuario/<int:id>/toggle-rol", methods=["POST"])
@login_required
@root_required
def toggle_rol(id):
    usuario = User.activos().filter_by(id=id).first_or_404()
    if usuario.username == 'root':
        flash("No podés modificar al usuario root.", "error")
        return redirect(url_for('root.panel'))

    rol = request.form.get("rol")
    if rol not in ROLES:
        flash("Elegí un rol válido.", "error")
        return redirect(url_for('root.panel'))
    n, cancelada = usuarios.cambiar_rol(usuario, rol)
    registrar_auditoria(current_user.username, 'ROL_USUARIO', f"{usuario.username}: {ROLES[rol]}")
    db.session.commit()
    flash(f"Rol actualizado: {usuario.username} ahora es {ROLES[rol]}.", "success")
    if n:
        flash(f"Quedaron {n} casas sin empleado. Repartilas en Equipo, Asignar." if n > 1
              else "Quedó una casa sin empleado. Asignala en Equipo, Asignar.", "warning")
    if cancelada:
        flash("Se canceló la rotación que estaba pedida.", "warning")
    return redirect(url_for('root.panel'))


# ================================================
# RESET DE CONTRASEÑA DE USUARIO
# ================================================
@root_bp.route("/usuario/<int:id>/reset-password", methods=["POST"])
@login_required
@root_required
def reset_password(id):
    usuario = User.activos().filter_by(id=id).first_or_404()
    if usuario.username == 'root':
        flash("No podés modificar al usuario root desde aquí.", "error")
        return redirect(url_for('root.panel'))

    nueva = request.form.get("nueva_password", "").strip()
    if not nueva:
        flash("La contraseña no puede estar vacía.", "error")
        return redirect(url_for('root.panel'))

    usuario.set_password(nueva)
    registrar_auditoria(current_user.username, 'CAMBIAR_CLAVE', usuario.visible)
    db.session.commit()
    flash(f"🔑 Contraseña actualizada para {usuario.username}.", "success")
    return redirect(url_for('root.panel'))


# ================================================
# CREAR USUARIO DESDE EL PANEL ROOT
# ================================================
@root_bp.route("/usuario/crear", methods=["POST"])
@login_required
@root_required
def crear_usuario():
    username = request.form.get("username", "").strip()
    password = request.form.get("password", "").strip()
    rol = request.form.get("rol", "empleado").strip()
    if rol not in ROLES:
        rol = 'empleado'

    if not username or not password:
        flash("Usuario y contraseña son obligatorios.", "error")
        return redirect(url_for('root.panel'))

    if usuarios.ocupado(username):
        flash(f"El usuario '{username}' ya existe.", "error")
        return redirect(url_for('root.panel'))

    nuevo = User(username=username, rol=rol)
    nuevo.set_password(password)
    db.session.add(nuevo)
    db.session.commit()
    flash(f"✅ Usuario '{username}' creado como {rol}.", "success")
    return redirect(url_for('root.panel'))


# ================================================
# ELIMINAR USUARIO
# ================================================
@root_bp.route("/usuario/<int:id>/eliminar", methods=["POST"])
@login_required
@root_required
def eliminar_usuario(id):
    usuario = User.activos().filter_by(id=id).first_or_404()
    if usuario.username == 'root':
        flash("No podés eliminar al usuario root.", "error")
        return redirect(url_for('root.panel'))

    nombre = usuario.username
    usuarios.eliminar(usuario)
    registrar_auditoria(current_user.username, 'ELIMINAR_USUARIO', nombre)
    db.session.commit()
    flash(f"Usuario '{nombre}' eliminado.", "info")
    return redirect(url_for('root.panel'))


# ================================================
# BACKUP DE LA BASE DE DATOS
# ================================================
@root_bp.route("/backup-db")
@login_required
@root_required
def backup_db():
    """
    Genera un pg_dump de la base de datos y lo devuelve como descarga directa.
    Requiere postgresql-client instalado en el container (dockerfile ya lo incluye).
    """
    import urllib.parse as _urlparse

    # Leer credenciales desde la DATABASE_URL o las variables individuales
    database_url = os.getenv("DATABASE_URL")
    if database_url:
        parsed = _urlparse.urlparse(database_url)
        db_user = parsed.username
        db_pass = parsed.password
        db_host = parsed.hostname
        db_port = str(parsed.port or 5432)
        db_name = parsed.path.lstrip("/")
    else:
        db_user = os.getenv("DB_USER", "drPiscinas")
        db_pass = os.getenv("DB_PASS", "")
        db_host = os.getenv("DB_HOST", "db")
        db_port = "5432"
        db_name = os.getenv("DB_NAME", "drPiscinas_db")

    timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    filename = f"backup_{timestamp}.sql"

    env = os.environ.copy()
    env["PGPASSWORD"] = db_pass or ""

    try:
        resultado = subprocess.run(
            [
                "pg_dump",
                "-h", db_host,
                "-p", db_port,
                "-U", db_user,
                "-d", db_name,
                "--no-password",
                "--format=plain",
                "--encoding=UTF8",
                "--clean",       # genera DROP TABLE IF EXISTS antes de cada CREATE
                "--if-exists",   # evita errores si la tabla no existe al hacer DROP
            ],
            capture_output=True,
            env=env,
            timeout=60,
        )

        if resultado.returncode != 0:
            error_msg = resultado.stderr.decode("utf-8", errors="replace")
            flash(f"❌ Error al generar el backup: {error_msg[:200]}", "error")
            return redirect(url_for("root.panel"))

        sql_content = resultado.stdout

        # Guardar también una copia local en sueltos/
        backup_dir = os.path.join(os.getcwd(), "sueltos")
        os.makedirs(backup_dir, exist_ok=True)
        with open(os.path.join(backup_dir, filename), "wb") as f:
            f.write(sql_content)

        resp = Response(
            sql_content,
            mimetype="application/octet-stream",
            headers={
                "Content-Disposition": f'attachment; filename="{filename}"',
                "Content-Length": len(sql_content),
            }
        )
        dltoken = request.args.get("dltoken")
        if dltoken:
            resp.set_cookie("dltoken", dltoken, max_age=60, path="/")
        return resp

    except FileNotFoundError:
        flash("❌ pg_dump no está disponible. Reconstruí el container con 'docker compose build'.", "error")
        return redirect(url_for("root.panel"))
    except subprocess.TimeoutExpired:
        flash("❌ El backup tardó demasiado y fue cancelado.", "error")
        return redirect(url_for("root.panel"))
    except Exception as e:
        flash(f"❌ Error inesperado: {str(e)}", "error")
        return redirect(url_for("root.panel"))


# ================================================
# BACKUP COMPLETO (SQL + MULTIMEDIA)
# ================================================
@root_bp.route("/backup-completo")
@login_required
@root_required
def backup_completo():
    import io, zipfile, urllib.parse as _urlparse
    from flask import current_app

    database_url = os.getenv("DATABASE_URL")
    if database_url:
        parsed = _urlparse.urlparse(database_url)
        db_user = parsed.username
        db_pass = parsed.password
        db_host = parsed.hostname
        db_port = str(parsed.port or 5432)
        db_name = parsed.path.lstrip("/")
    else:
        db_user = os.getenv("DB_USER", "drPiscinas")
        db_pass = os.getenv("DB_PASS", "")
        db_host = os.getenv("DB_HOST", "db")
        db_port = "5432"
        db_name = os.getenv("DB_NAME", "drPiscinas_db")

    env = os.environ.copy()
    env["PGPASSWORD"] = db_pass or ""

    try:
        resultado = subprocess.run(
            ["pg_dump", "-h", db_host, "-p", db_port, "-U", db_user, "-d", db_name,
             "--no-password", "--format=plain", "--encoding=UTF8", "--clean", "--if-exists"],
            capture_output=True, env=env, timeout=60,
        )
        if resultado.returncode != 0:
            error_msg = resultado.stderr.decode("utf-8", errors="replace")
            flash(f"❌ Error al generar el backup: {error_msg[:200]}", "error")
            return redirect(url_for("root.panel"))

        timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as zf:
            zf.writestr(f"backup_{timestamp}.sql", resultado.stdout.decode('utf-8', errors='replace'))
            for carpeta in ('visits', 'casas'):
                uploads_dir = os.path.join(current_app.static_folder, 'uploads', carpeta)
                for root_dir, _, files in os.walk(uploads_dir):
                    for file in files:
                        filepath = os.path.join(root_dir, file)
                        arcname = os.path.relpath(filepath, current_app.static_folder)
                        zf.write(filepath, arcname)

        buf.seek(0)
        resp = Response(
            buf.read(),
            mimetype="application/zip",
            headers={"Content-Disposition": f'attachment; filename="backup_completo_{timestamp}.zip"'}
        )
        dltoken = request.args.get("dltoken")
        if dltoken:
            resp.set_cookie("dltoken", dltoken, max_age=60, path="/")
        return resp
    except subprocess.TimeoutExpired:
        flash("❌ El backup tardó demasiado.", "error")
        return redirect(url_for("root.panel"))
    except Exception as e:
        flash(f"❌ Error inesperado: {str(e)}", "error")
        return redirect(url_for("root.panel"))


# ================================================
# RESTAURAR BACKUP DE LA BASE DE DATOS
# ================================================
@root_bp.route("/restore-db", methods=["POST"])
@login_required
@root_required
def restore_db():
    """
    Recibe un archivo .sql y lo inyecta en la base de datos via psql en background.
    OPERACIÓN DESTRUCTIVA: sobreescribe datos existentes.
    """
    import zipfile, urllib.parse as _urlparse
    global _restore_state

    with _restore_lock:
        if _restore_state["status"] == "running":
            flash("Ya hay una restauración en curso. Esperá a que termine.", "error")
            return redirect(url_for("root.panel"))

    archivo = request.files.get("backup_file")
    if not archivo or archivo.filename == "":
        flash("No se seleccionó ningún archivo.", "error")
        return redirect(url_for("root.panel"))

    ext = os.path.splitext(secure_filename(archivo.filename))[1].lower()
    if ext not in (".sql", ".zip"):
        flash("Solo se aceptan archivos .sql o .zip", "error")
        return redirect(url_for("root.panel"))

    # Leer credenciales
    database_url = os.getenv("DATABASE_URL")
    if database_url:
        parsed = _urlparse.urlparse(database_url)
        db_user = parsed.username
        db_pass = parsed.password
        db_host = parsed.hostname
        db_port = str(parsed.port or 5432)
        db_name = parsed.path.lstrip("/")
    else:
        db_user = os.getenv("DB_USER", "drPiscinas")
        db_pass = os.getenv("DB_PASS", "")
        db_host = os.getenv("DB_HOST", "db")
        db_port = "5432"
        db_name = os.getenv("DB_NAME", "drPiscinas_db")

    if ext == ".zip":
        try:
            zdata = archivo.read()
            with zipfile.ZipFile(io.BytesIO(zdata)) as zf:
                sql_names = [n for n in zf.namelist() if n.endswith('.sql')]
                if not sql_names:
                    flash("El ZIP no contiene ningún archivo .sql", "error")
                    return redirect(url_for("root.panel"))

                tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".sql")
                tmp.write(zf.read(sql_names[0]))
                tmp.close()

                # Extraer multimedia a static/
                static_folder = current_app.static_folder
                for name in zf.namelist():
                    if name.endswith('.sql') or name.endswith('/'):
                        continue
                    dest = safe_join(static_folder, name) if name.startswith('uploads/') else None
                    if not dest or not os.path.realpath(dest).startswith(os.path.realpath(os.path.join(static_folder, 'uploads')) + os.sep):
                        continue
                    os.makedirs(os.path.dirname(dest), exist_ok=True)
                    with zf.open(name) as src, open(dest, 'wb') as dst:
                        dst.write(src.read())
        except zipfile.BadZipFile:
            flash("El archivo ZIP está corrupto.", "error")
            return redirect(url_for("root.panel"))
    else:
        tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".sql")
        archivo.save(tmp.name)
        tmp.close()

    env = os.environ.copy()
    env["PGPASSWORD"] = db_pass or ""

    cmd = ["psql", "-h", db_host, "-p", db_port, "-U", db_user, "-d", db_name, "--no-password"]

    with _restore_lock:
        _restore_state = {"status": "running", "message": ""}

    t = threading.Thread(target=_run_restore_bg, args=(tmp.name, cmd, env), daemon=True)
    t.start()

    return redirect(url_for("root.panel"))


@root_bp.route("/restore-status")
@login_required
@root_required
def restore_status():
    """Devuelve el estado actual del restore en JSON para polling desde el frontend."""
    global _restore_state
    with _restore_lock:
        state = dict(_restore_state)
        if state["status"] in ("ok", "error"):
            _restore_state = {"status": "idle", "message": ""}
    return jsonify(state)


# ================================================
# GUARDAR NÚMERO WA NOTIFICACIÓN ERRORES
# ================================================
@root_bp.route("/wa-error", methods=["POST"])
@login_required
@root_required
def set_wa_error():
    import re
    numero = request.form.get("wa_numero_error", "").strip()
    numero = re.sub(r'\D', '', numero)
    numero = numero.lstrip('549') if numero.startswith('549') else numero
    nombre = request.form.get("wa_nombre_error", "").strip()
    Configuracion.set("wa_numero_error", numero)
    Configuracion.set("wa_nombre_error", nombre)
    db.session.commit()
    cache.delete("_cfg_data")
    flash("✅ Configuración de WhatsApp actualizada.", "success")
    return redirect(url_for("root.panel"))


# ================================================
# GUARDAR CONFIGURACIÓN DEL FOOTER
# ================================================
@root_bp.route("/footer", methods=["POST"])
@login_required
@root_required
def set_footer():
    texto    = request.form.get("footer_texto", "").strip()
    contacto = request.form.get("footer_contacto", "").strip()
    Configuracion.set("footer_texto", texto)
    Configuracion.set("footer_contacto", contacto)
    db.session.commit()
    cache.delete("_cfg_data")
    flash("✅ Footer actualizado.", "success")
    return redirect(url_for("root.panel"))



# ================================================
# SERVIR ICONO 192px
# ================================================
@root_bp.route("/icon/192")
def icon_192():
    """Sirve el ícono de 192px de la app."""
    path = os.path.join(current_app.static_folder, 'drpiscina-192.png')
    if os.path.exists(path):
        return send_file(path, mimetype='image/png')
    abort(404)


# ================================================
# SERVIR IMAGEN DE LOGIN
# ================================================
@root_bp.route("/login-image")
def serve_login_image():
    """Sirve la imagen de fondo del login."""
    login_filename = Configuracion.get('login_image_filename', None)
    if not login_filename:
        abort(404)
    path = os.path.join(current_app.static_folder, 'uploads', login_filename)
    if not os.path.exists(path):
        abort(404)
    ext = os.path.splitext(login_filename)[1].lower()
    mimetypes = {'.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.png': 'image/png', '.webp': 'image/webp'}
    return send_file(path, mimetype=mimetypes.get(ext, 'image/jpeg'))


# ================================================
# SUBIR IMAGEN DE LOGIN
# ================================================
@root_bp.route("/login-image/upload", methods=["POST"])
@login_required
@root_required
def upload_login_image():
    """Recibe y guarda la imagen de fondo del login."""
    archivo = request.files.get('login_image')
    if not archivo or archivo.filename == '':
        flash("No se seleccionó ningún archivo.", "error")
        return redirect(url_for('root.panel'))

    ext = os.path.splitext(secure_filename(archivo.filename))[1].lower()
    if ext not in ALLOWED_IMAGE_EXTS:
        flash("Formato no soportado. Usá JPG, PNG o WebP.", "error")
        return redirect(url_for('root.panel'))

    uploads_dir = os.path.join(current_app.static_folder, 'uploads')
    os.makedirs(uploads_dir, exist_ok=True)

    # Eliminar imagen anterior si existe
    old_filename = Configuracion.get('login_image_filename', None)
    if old_filename:
        old_path = os.path.join(uploads_dir, old_filename)
        if os.path.exists(old_path):
            os.remove(old_path)

    filename = f"login_bg{ext}"
    archivo.save(os.path.join(uploads_dir, filename))

    Configuracion.set('login_image_filename', filename)
    db.session.commit()

    flash("✅ Imagen del login actualizada correctamente.", "success")
    return redirect(url_for('root.panel'))


# ================================================
# ELIMINAR IMAGEN DE LOGIN
# ================================================
@root_bp.route("/login-image/remove", methods=["POST"])
@login_required
@root_required
def remove_login_image():
    """Elimina la imagen de fondo del login."""
    login_filename = Configuracion.get('login_image_filename', None)
    if login_filename:
        path = os.path.join(current_app.static_folder, 'uploads', login_filename)
        if os.path.exists(path):
            os.remove(path)
        Configuracion.set('login_image_filename', None)
        db.session.commit()
        flash("Imagen del login eliminada.", "info")
    else:
        flash("No había imagen para eliminar.", "warning")
    return redirect(url_for('root.panel'))

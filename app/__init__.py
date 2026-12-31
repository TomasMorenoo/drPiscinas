import os
import posixpath
import secrets
from flask import Flask
from flask.sessions import SecureCookieSessionInterface
from flask_sqlalchemy import SQLAlchemy
from flask_login import LoginManager
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from flask_wtf.csrf import CSRFProtect
from flask_caching import Cache
from dotenv import load_dotenv

load_dotenv()

db = SQLAlchemy()
login_manager = LoginManager()
csrf = CSRFProtect()
cache = Cache()
limiter = Limiter(key_func=get_remote_address, default_limits=["5000 per day", "500 per hour"])


def _clave_secreta(raiz):
    """La de SECRET_KEY. Si falta, una al azar guardada en el servidor: nunca una conocida."""
    clave = (os.getenv("SECRET_KEY") or "").strip()
    if clave and clave != "dev-key-drpiscinas-2024":
        return clave
    ruta = os.path.join(raiz, '.secret_key')
    try:
        with open(ruta, 'x', encoding='utf-8') as f:
            f.write(secrets.token_hex(32))
    except FileExistsError:
        pass
    with open(ruta, encoding='utf-8') as f:
        return f.read().strip()


def _por_https():
    from flask import request
    return request.is_secure or request.headers.get('X-Forwarded-Proto', '').split(',')[0].strip() == 'https'


class _Sesion(SecureCookieSessionInterface):
    def get_cookie_secure(self, app):
        return _por_https()


def create_app():
    app = Flask(__name__)
    app.session_interface = _Sesion()
    
    # --- LÓGICA DE CONEXIÓN UNIVERSAL ---
    database_url = os.getenv("DATABASE_URL")
    
    if not database_url:
        user = os.getenv("DB_USER") or os.getenv("POSTGRES_USER")
        pw = os.getenv("DB_PASS") or os.getenv("POSTGRES_PASSWORD")
        host = os.getenv("DB_HOST", "db")
        name = os.getenv("DB_NAME") or os.getenv("POSTGRES_DB")
        database_url = f"postgresql://{user}:{pw}@{host}:5432/{name}"

    app.config["SQLALCHEMY_DATABASE_URI"] = database_url
    app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
    app.config["SQLALCHEMY_ENGINE_OPTIONS"] = {
        "pool_size": 10,
        "pool_recycle": 3600,
        "pool_pre_ping": True,
    }
    app.config["SECRET_KEY"] = _clave_secreta(os.path.dirname(app.root_path))
    app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
    app.config["WTF_CSRF_TIME_LIMIT"] = 12 * 60 * 60
    app.config["CACHE_TYPE"] = "SimpleCache"
    app.config["CACHE_DEFAULT_TIMEOUT"] = 300

    def pide_fotos():
        from flask import request
        if request.endpoint != 'static':
            return False
        ruta = posixpath.normpath((request.view_args or {}).get('filename') or '').lower()
        return ruta.startswith('uploads/')

    @app.after_request
    def cabeceras_de_seguridad(r):
        r.headers.setdefault('X-Content-Type-Options', 'nosniff')
        r.headers.setdefault('X-Frame-Options', 'SAMEORIGIN')
        r.headers.setdefault('Content-Security-Policy', "object-src 'none'; base-uri 'self'; frame-ancestors 'self'")
        if _por_https():
            r.headers.setdefault('Strict-Transport-Security', 'max-age=31536000')
        return r

    # Va antes que todo y sin tocar la base: durante la restauración las tablas no existen.
    @app.before_request
    def pantalla_restaurando():
        from flask import jsonify, make_response, request
        from app.routers.root_router import restaurando
        if request.path == '/restaurando':
            r = jsonify(restaurando=restaurando())
        elif not restaurando() or (request.path.startswith('/static/') and not pide_fotos()):
            return None
        elif 'text/html' in (request.headers.get('Accept') or ''):
            r = make_response(app.jinja_env.get_template('errors/restaurando.html').render(enviaba=request.method != 'GET'), 503)
        else:
            r = make_response(jsonify(ok=False, error='restaurando', status='running',
                                      mensaje='Se está restaurando un backup. Probá de nuevo en un minuto.'), 503)
        r.headers['Cache-Control'] = 'no-store'
        return r

    db.init_app(app)
    login_manager.init_app(app)
    limiter.init_app(app)
    csrf.init_app(app)
    cache.init_app(app)
    login_manager.login_view = "auth.login"
    login_manager.login_message = None

    # --- REGISTRO DE BLUEPRINTS ---
    from app.routers.auth_router import auth_bp
    from app.routers.main_router import main_bp
    from app.routers.user_router import user_bp
    from app.routers.country_router import country_bp
    from app.routers.barrio_router import barrio_bp
    from app.routers.casa_router import casa_bp
    from app.routers.products_router import product_bp
    from app.routers.promo_router import promo_bp
    from app.routers.visit_router import visit_bp
    from app.routers.dashboard_router import dashboard_bp
    from app.routers.grupo_router import grupo_bp
    from app.routers.estadisticas_router import estadisticas_bp
    from app.routers.root_router import root_bp
    from app.routers.config_router import config_bp
    from app.routers.stock_router import stock_bp
    from app.routers.servicio_router import servicio_bp
    from app.routers.semana_router import semana_bp
    from app.routers.recorrido_router import recorrido_bp
    from app.routers.guia_router import guia_bp
    from app.routers.fotos_router import fotos_bp

    app.register_blueprint(auth_bp)
    app.register_blueprint(main_bp)
    app.register_blueprint(user_bp)
    app.register_blueprint(country_bp)
    app.register_blueprint(barrio_bp)
    app.register_blueprint(casa_bp)
    app.register_blueprint(product_bp)
    app.register_blueprint(visit_bp)
    app.register_blueprint(dashboard_bp)
    app.register_blueprint(promo_bp)
    app.register_blueprint(grupo_bp)
    app.register_blueprint(estadisticas_bp)
    app.register_blueprint(root_bp)
    app.register_blueprint(config_bp)
    app.register_blueprint(stock_bp)
    app.register_blueprint(servicio_bp)
    app.register_blueprint(semana_bp)
    app.register_blueprint(recorrido_bp)
    app.register_blueprint(guia_bp)
    app.register_blueprint(fotos_bp)

    # --- GLOBALES JINJA2 ---
    from app.utils import MESES_CORTO, MESES_LARGO, nombre_mes
    app.jinja_env.globals.update(MESES_CORTO=MESES_CORTO, MESES_LARGO=MESES_LARGO, nombre_mes=nombre_mes)

    # --- FILTRO JINJA2: formato teléfono argentino (ej: 1141426771 → 11 4142-6771) ---
    @app.template_filter('telefono')
    def format_telefono(value):
        if not value:
            return value
        from app.utils import formatear_telefono
        return formatear_telefono(value)

    # --- FILTRO JINJA2: formato pesos argentinos (punto como separador de miles) ---
    @app.template_filter('pesos')
    def format_pesos(value):
        try:
            return "{:,.0f}".format(float(value)).replace(',', '.')
        except (ValueError, TypeError):
            return value

    # --- FILTRO JINJA2: usuario guardado en un registro → nombre visible ---
    @app.template_filter('quien')
    def nombre_de_usuario(value):
        from flask import g
        if not value:
            return value
        if 'nombres_visibles' not in g:
            from app.models.user import User
            g.nombres_visibles = {u.lower(): n for u, n in db.session.query(User.username, User.nombre).order_by(
                User.eliminado.desc(), User.id) if n}
        return g.nombres_visibles.get(str(value).lower(), value)

    # --- FILTRO JINJA2: número sin decimales innecesarios (1.0 → 1, 1.5 → 1.5) ---
    @app.template_filter('num')
    def smart_num(value):
        try:
            f = float(value)
            return str(int(f)) if f == int(f) else '{:g}'.format(f)
        except (ValueError, TypeError):
            return value

    # --- CONTEXT PROCESSOR: cfg global (disponible en todos los templates) ---
    @app.context_processor
    def inject_cfg():
        from types import SimpleNamespace
        from datetime import datetime

        cfg_data = cache.get("_cfg_data")
        if cfg_data is None:
            from app.models.configuracion import Configuracion
            try:
                icon_path = os.path.join(app.static_folder, 'drpiscina-192.png')
                app_icon_192 = os.path.exists(icon_path)

                login_filename = Configuracion.get('login_image_filename', None)
                if login_filename:
                    img_path = os.path.join(app.static_folder, 'uploads', login_filename)
                    login_image = os.path.exists(img_path)
                else:
                    login_image = False

                app_name        = Configuracion.get('app_name', 'Dr. Piscinas')
                app_description = Configuracion.get('app_description', 'Sistema de gestión de piletas')
                footer_texto    = Configuracion.get('footer_texto', '')
                footer_contacto = Configuracion.get('footer_contacto', '')
                wa_numero_error = Configuracion.get('wa_numero_error', '')
                wa_nombre_error = Configuracion.get('wa_nombre_error', '')
            except Exception:
                app_icon_192    = False
                login_image     = False
                app_name        = 'Dr. Piscinas'
                app_description = 'Sistema de gestión de piletas'
                footer_texto    = ''
                footer_contacto = ''
                wa_numero_error = ''
                wa_nombre_error = ''

            cfg_data = dict(
                app_name=app_name,
                app_description=app_description,
                app_icon_192=app_icon_192,
                login_image=login_image,
                footer_texto=footer_texto,
                footer_contacto=footer_contacto,
                wa_numero_error=wa_numero_error,
                wa_nombre_error=wa_nombre_error,
            )
            cache.set("_cfg_data", cfg_data, timeout=300)

        from app.utils import es_entorno_local
        from app.changelog import version_actual
        cfg = SimpleNamespace(**{**cfg_data, 'app_version': version_actual()})
        return dict(cfg=cfg, now=datetime.now(), is_local=es_entorno_local())

    @app.context_processor
    def inject_novedades():
        from flask_login import current_user
        try:
            if not current_user.is_authenticated:
                return {}
            from app.changelog import pendientes
            from app.services import feliz_anio
            return dict(novedades_version=pendientes(current_user), feliz_anio=feliz_anio.cartel(current_user))
        except Exception:
            return {}

    @app.before_request
    def fotos_con_sesion():
        from flask import abort
        from flask_login import current_user
        if pide_fotos() and not current_user.is_authenticated:
            abort(404)

    # --- MODO MANTENIMIENTO ---
    _maint_cache = {"v": False, "t": 0.0}

    def _check_maint_active():
        try:
            from app.models.configuracion import Configuracion
            return bool(Configuracion.get('mantenimiento', False))
        except Exception:
            return False

    @app.before_request
    def check_maintenance_mode():
        import time
        from flask import request, render_template
        from flask_login import current_user

        now = time.monotonic()
        if now - _maint_cache["t"] > 10:
            _maint_cache["v"] = _check_maint_active()
            _maint_cache["t"] = now

        if not _maint_cache["v"]:
            return None

        if request.path.startswith('/static/'):
            return None

        PASS_PATHS = ('/acceso', '/root/icon/192', '/root/login-image')
        if request.path in PASS_PATHS:
            return None

        try:
            is_root = current_user.is_authenticated and current_user.username == 'root'
        except Exception:
            is_root = False

        if is_root:
            return None

        return render_template('errors/mantenimiento.html'), 503

    @app.before_request
    def limitar_cm():
        from flask import abort, redirect, request, url_for
        from flask_login import current_user
        if request.endpoint in (None, 'static', 'auth.logout', 'auth.acceso_root', 'main.sw', 'main.manifest', 'main.novedades_visto', 'main.feliz_anio_visto') \
                or request.path in ('/root/icon/192', '/root/login-image') or request.blueprint == 'fotos':
            return None
        if not (current_user.is_authenticated and current_user.is_cm):
            return None
        if request.method != 'GET':
            abort(403)
        return redirect(url_for('fotos.index'))

    from flask_wtf.csrf import CSRFError

    @app.errorhandler(CSRFError)
    def error_csrf(e):
        from flask import render_template, request, jsonify, url_for
        from flask_login import current_user
        from urllib.parse import urlparse
        app.logger.info("CSRF %s %s: %s", request.method, request.path, e.description)
        if request.is_json or 'application/json' in (request.headers.get('Accept') or '') or request.headers.get('X-CSRFToken'):
            return jsonify(ok=False, error='sesion_vencida',
                           mensaje='La sesión se venció. Recargá la página y volvé a intentar.'), 400
        volver = url_for('main.home')
        ref = urlparse(request.referrer or '')
        if ref.path.startswith('/') and not ref.path.startswith('//') and (not ref.netloc or ref.netloc == request.host):
            volver = ref.path + (f"?{ref.query}" if ref.query else '')
        if current_user.is_authenticated:
            return render_template('errors/sesion.html', destino=volver, boton='Seguir ahora',
                                   titulo='La página estaba abierta hace mucho',
                                   mensaje='La recargamos para que puedas seguir.'), 400
        return render_template('errors/sesion.html', destino=url_for('auth.login', next=volver), boton='Volver a entrar',
                               titulo='Tu sesión se cerró',
                               mensaje='Entrá de nuevo y te dejamos en la misma pantalla.'), 400

    @app.errorhandler(404)
    def error_404(e):
        from flask import render_template
        return render_template('errors/404.html'), 404

    @app.errorhandler(403)
    def error_403(e):
        from flask import render_template
        return render_template('errors/403.html'), 403

    @app.errorhandler(429)
    def error_429(e):
        from flask import render_template
        return render_template('errors/429.html'), 429

    @app.errorhandler(Exception)
    def handle_exception(e):
        import traceback as _tb
        from werkzeug.exceptions import HTTPException
        from flask import render_template
        if isinstance(e, HTTPException):
            return e
        _trace = _tb.format_exc()
        app.logger.error("Unhandled exception: %s", _trace)
        try:
            db.session.rollback()
        except Exception:
            pass
        if _maint_cache["v"]:
            try:
                from flask_login import current_user
                if current_user.is_authenticated and current_user.username == 'root':
                    return render_template('errors/500.html', error_detail=_trace), 500
            except Exception:
                pass
            try:
                return render_template('errors/mantenimiento.html'), 503
            except Exception:
                return (
                    '<html><body style="background:#1a1d20;color:#f8f9fa;'
                    'display:flex;align-items:center;justify-content:center;'
                    'min-height:100vh;font-family:sans-serif;text-align:center;">'
                    '<div><h1>Estamos en mantenimiento</h1>'
                    '<p>Volvemos a la brevedad.</p></div></body></html>'
                ), 503
        try:
            from flask_login import current_user
            if current_user.is_authenticated and current_user.username == 'root':
                return render_template('errors/500.html', error_detail=_trace), 500
        except Exception:
            pass
        try:
            from flask import request as _req
            error_path = _req.path
        except Exception:
            error_path = '?'
        return render_template('errors/500.html', error_path=error_path), 500

    return app

@login_manager.user_loader
def load_user(user_id):
    from app.models.user import User
    uid, _, sesion = str(user_id).partition('.')
    if not uid.isdigit():
        return None
    user = db.session.get(User, int(uid))
    # Las sesiones anteriores a esta versión no traen número: valen como 0
    return user if user and not user.eliminado and (sesion or '0') == str(user.sesion or 0) else None

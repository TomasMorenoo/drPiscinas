from flask import Blueprint, render_template, redirect, url_for, flash, request, session
from flask_login import login_user, logout_user, login_required, current_user
from app import db, limiter
from app.models.user import User
from app.utils import registrar_auditoria

auth_bp = Blueprint('auth', __name__)

# ==========================================
# LOGIN (ACCESO)
# ==========================================
@auth_bp.route('/login', methods=['GET', 'POST'])
@limiter.limit("20 per minute")
def login():
    # Si ya está logueado, lo mandamos al Home
    if current_user.is_authenticated:
        return redirect(url_for('main.home'))

    if request.method == 'POST':
        # Le quitamos los espacios en blanco al principio y al final por las dudas con .strip()
        username = (request.form.get('username') or '').strip()
        password = request.form.get('password') or ''
        
        # Ignora mayúsculas y minúsculas, sin comodines
        user = User.activos().filter(db.func.lower(User.username) == db.func.lower(username)).first()

        # Verificamos credenciales
        if user and user.check_password(password):
            login_user(user, remember=False)
            session.permanent = False
            registrar_auditoria(user.username, 'LOGIN', None)
            db.session.commit()
            flash(f'¡Bienvenido de nuevo, {user.visible}!', 'success')
            
            # Redirección inteligente
            next_page = request.args.get('next') or ''
            if not next_page.startswith('/') or next_page.startswith('//') or chr(92) in next_page:
                next_page = None
            return redirect(next_page or url_for('main.home'))
        else:
            flash('Usuario o contraseña incorrectos.', 'danger')

    return render_template('auth/login.html')

# ==========================================
# ACCESO OCULTO PARA ROOT (durante mantenimiento)
# ==========================================
@auth_bp.route('/acceso', methods=['GET', 'POST'])
@limiter.limit("20 per minute")
def acceso_root():
    """Ruta de login que no es bloqueada por el modo mantenimiento."""
    if current_user.is_authenticated:
        logout_user()
        session.clear()

    if request.method == 'POST':
        username = (request.form.get('username') or '').strip()
        password = request.form.get('password') or ''
        user = User.activos().filter(db.func.lower(User.username) == db.func.lower(username)).first()
        if user and user.check_password(password):
            login_user(user, remember=False)
            session.permanent = False
            flash(f'¡Bienvenido de nuevo, {user.visible}!', 'success')
            next_page = request.args.get('next') or ''
            if not next_page.startswith('/') or next_page.startswith('//') or chr(92) in next_page:
                next_page = None
            return redirect(next_page or url_for('main.home'))
        else:
            flash('Usuario o contraseña incorrectos.', 'danger')

    return render_template('auth/login.html')


# ==========================================
# LOGOUT (SALIDA)
# ==========================================
@auth_bp.route('/logout')
@login_required
def logout():
    registrar_auditoria(current_user.username, 'LOGOUT', None)
    db.session.commit()
    logout_user()
    session.clear()
    return redirect(url_for('auth.login'))
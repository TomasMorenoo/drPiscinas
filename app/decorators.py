from functools import wraps
from flask import flash, redirect, url_for
from flask_login import current_user

def admin_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        # Si no está logueado o no es admin, lo pateamos al inicio
        if not current_user.is_authenticated or not current_user.is_admin():
            flash("No tenés permisos para ver esta sección.", "error")
            return redirect(url_for('main.home'))
        return f(*args, **kwargs)
    return decorated_function

def fotos_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if not current_user.is_authenticated or not (current_user.is_cm or current_user.username == 'root'):
            flash("No tenés permisos para ver esta sección.", "error")
            return redirect(url_for('main.home'))
        return f(*args, **kwargs)
    return decorated_function

def root_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if not current_user.is_authenticated or current_user.username != 'root':
            flash("Acceso restringido.", "error")
            return redirect(url_for('main.home'))
        return f(*args, **kwargs)
    return decorated_function
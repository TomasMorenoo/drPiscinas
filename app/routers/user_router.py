from flask import Blueprint, abort, render_template, request, redirect, url_for, flash
from flask_login import login_required, login_user, current_user
from werkzeug.security import generate_password_hash
from app.decorators import admin_required
from app import db
from app.models.casa import Casa
from app.models.equipo import Equipo
from app.models.user import User
from app.services import equipos as svc_equipos, usuarios as svc_usuarios
from app.utils import registrar_auditoria

user_bp = Blueprint("users", __name__, url_prefix="/users")

@user_bp.route("/")
@login_required
@admin_required
def listar_usuarios():
    usuarios = User.activos().filter(User.username != 'root').order_by(User.username).all()
    casas = dict(db.session.query(Casa.empleado_id, db.func.count(Casa.id)).filter(
        Casa.empleado_id.isnot(None), Casa.activo.is_(True), Casa.eliminada.is_(False)).group_by(Casa.empleado_id))
    return render_template("users/list.html", usuarios=usuarios, casas=casas, equipos=svc_equipos.activos())


def _usuario(id):
    """A root solo lo toca root."""
    u = User.activos().filter_by(id=id).first_or_404()
    if u.username == 'root' and current_user.username != 'root':
        abort(404)
    return u


def _nombre_ok(nombre, usuario=None):
    """Nombre visible limpio, o None si quedó vacío. No puede confundirse con otro usuario."""
    nombre = ' '.join((nombre or '').split())[:64] or None
    if nombre and svc_usuarios.ocupado(nombre, usuario.id if usuario else None):
        raise ValueError(f"Ya hay alguien que figura como {nombre}.")
    return nombre


@user_bp.route("/<int:id>/nombre", methods=["POST"])
@login_required
@admin_required
def cambiar_nombre(id):
    usuario = _usuario(id)
    antes = usuario.visible
    try:
        usuario.nombre = _nombre_ok(request.form.get("nombre"), usuario)
    except ValueError as e:
        flash(str(e), "error")
        return redirect(url_for("users.listar_usuarios"))
    registrar_auditoria(current_user.username, 'NOMBRE_USUARIO', f"{usuario.username}: {antes} → {usuario.visible}")
    db.session.commit()
    flash(f"Ahora figura como {usuario.visible}. Sigue entrando con {usuario.username}.", "success")
    return redirect(url_for("users.listar_usuarios"))


def _equipo_elegido():
    """Equipo activo que viene en el formulario, o None."""
    eid = request.form.get("equipo_id", type=int)
    e = db.session.get(Equipo, eid) if eid else None
    return e if e and e.activo else None


@user_bp.route("/equipos", methods=["POST"])
@user_bp.route("/equipos/<int:id>", methods=["POST"])
@login_required
@admin_required
def guardar_equipo(id=None):
    equipo = Equipo.query.get_or_404(id) if id else None
    antes = equipo.nombre if equipo else None
    try:
        nuevo = svc_equipos.guardar(request.form.get("nombre"), equipo)
    except svc_equipos.ErrorEquipo as e:
        db.session.rollback()
        flash(str(e), "error")
        return redirect(url_for("users.listar_usuarios"))
    registrar_auditoria(current_user.username, 'EQUIPO', f"{antes} → {nuevo.nombre}" if antes else f"Nuevo: {nuevo.nombre}")
    db.session.commit()
    flash("Equipo guardado.", "success")
    return redirect(url_for("users.listar_usuarios"))


@user_bp.route("/equipos/<int:id>/quitar", methods=["POST"])
@login_required
@admin_required
def quitar_equipo(id):
    equipo = Equipo.query.get_or_404(id)
    nombre = equipo.nombre
    archivado = svc_equipos.quitar(equipo)
    registrar_auditoria(current_user.username, 'EQUIPO', f"Quitado: {nombre}")
    db.session.commit()
    flash(f"{nombre} ya no está. Sus estadísticas anteriores se conservan." if archivado else f"{nombre} eliminado.", "success")
    return redirect(url_for("users.listar_usuarios"))


@user_bp.route("/<int:id>/equipo", methods=["POST"])
@login_required
@admin_required
def cambiar_equipo(id):
    usuario = _usuario(id)
    equipo = _equipo_elegido()
    n, cancelada = svc_equipos.mover(usuario, equipo)
    nombre = equipo.nombre if equipo else "Sin equipo"
    registrar_auditoria(current_user.username, 'EQUIPO', f"{usuario.visible} → {nombre}" + (f" (dejó {n} casas)" if n else ""))
    db.session.commit()
    flash(f"{usuario.visible}: {nombre}.", "success")
    if n:
        flash(f"Las {n} casas que tenía quedaron sin empleado en su camioneta anterior. Repartilas en Asignar casas." if n > 1
              else "La casa que tenía quedó sin empleado en su camioneta anterior. Asignala en Asignar casas.", "warning")
    if cancelada:
        flash("Se canceló la rotación que estaba pedida, porque cambiaron los empleados de la camioneta.", "warning")
    return redirect(url_for("users.listar_usuarios"))

@user_bp.route("/create", methods=["GET", "POST"])
@login_required
@admin_required
def crear_usuario():
    if request.method == "POST":
        username = request.form.get("username").strip()
        password = request.form.get("password").strip()
        rol = request.form.get("rol").strip()
        if rol not in svc_usuarios.ROLES or (rol == 'cm' and current_user.username != 'root'):
            rol = 'empleado'
        
        if not username or not password:
            flash("Usuario y contraseña son obligatorios.", "error")
            return redirect(url_for("users.crear_usuario"))
            
        if svc_usuarios.ocupado(username):
            flash("El nombre de usuario ya existe.", "error")
            return redirect(url_for("users.crear_usuario"))
            
        try:
            nombre = _nombre_ok(request.form.get("nombre"))
        except ValueError as e:
            flash(str(e), "error")
            return redirect(url_for("users.crear_usuario"))
        nuevo_user = User(username=username, rol=rol, nombre=nombre)
        nuevo_user.equipo = None if nuevo_user.is_cm else _equipo_elegido()
        nuevo_user.set_password(password)
        
        db.session.add(nuevo_user)
        db.session.commit()
        flash("Usuario creado con éxito.", "success")
        return redirect(url_for("users.listar_usuarios"))
        
    return render_template("users/create.html", equipos=svc_equipos.activos())

def _cambiar_clave(usuario, clave):
    """Cierra sus sesiones abiertas. Si es la propia, sigue adentro en este dispositivo."""
    usuario.set_password(clave)
    registrar_auditoria(current_user.username, 'CAMBIAR_CLAVE', usuario.visible)
    if usuario.id == current_user.id:
        login_user(usuario)


@user_bp.route("/edit/<int:id>", methods=["GET", "POST"])
@login_required
@admin_required
def editar_usuario(id):
    usuario = _usuario(id)
    
    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        rol = (request.form.get("rol") or usuario.rol).strip()
        new_password = (request.form.get("new_password") or "").strip()

        if rol != usuario.rol and (rol not in svc_usuarios.ROLES or usuario.username == 'root'
                                   or ('cm' in (rol, usuario.rol) and current_user.username != 'root')):
            flash("Elegí un rol válido.", "error")
            return redirect(url_for("users.editar_usuario", id=id))
        if usuario.username == 'root':
            username = 'root'
        
        if not username:
            flash("El nombre de usuario no puede estar vacío.", "error")
            return redirect(url_for("users.editar_usuario", id=id))
            
        if svc_usuarios.ocupado(username, id):
            flash("El nombre de usuario ya está en uso.", "error")
            return redirect(url_for("users.editar_usuario", id=id))
            
        usuario.username = username
        usuario.rol = rol
        
        if new_password:
            _cambiar_clave(usuario, new_password)
            
        db.session.commit()
        flash("Usuario actualizado con éxito.", "success")
        return redirect(url_for("users.listar_usuarios"))
        
    return render_template("users/create.html", usuario=usuario)

@user_bp.route("/delete/<int:id>", methods=["POST"])
@login_required
@admin_required
def eliminar_usuario(id):
    usuario = _usuario(id)
    
    if usuario.username == 'root':
        flash("El usuario root no se elimina.", "error")
        return redirect(url_for("users.listar_usuarios"))
    if usuario.id == current_user.id:
        flash("No podés eliminar tu propio usuario mientras estás logueado.", "error")
        return redirect(url_for("users.listar_usuarios"))
        
    n, cancelada = svc_usuarios.eliminar(usuario)
    registrar_auditoria(current_user.username, 'ELIMINAR_USUARIO', usuario.visible)
    db.session.commit()
    flash("Usuario eliminado. Lo que hizo queda en el historial con su nombre.", "success")
    if n:
        flash("La casa que tenía quedó sin empleado. Asignala en Asignar casas." if n == 1
              else f"Las {n} casas que tenía quedaron sin empleado. Repartilas en Asignar casas.", "warning")
    if cancelada:
        flash("Se canceló la rotación que estaba pedida en su camioneta.", "warning")
    return redirect(url_for("users.listar_usuarios"))

@user_bp.route("/reset_password/<int:id>", methods=["POST"])
@login_required
@admin_required
def reset_password(id):
    usuario = _usuario(id)
    nueva_password = request.form.get("nueva_password", "").strip()
    
    if not nueva_password:
        flash("La contraseña no puede estar vacía.", "error")
    else:
        _cambiar_clave(usuario, nueva_password)
        db.session.commit()
        flash(f"Contraseña actualizada con éxito para {usuario.username}.", "success")
        
    return redirect(url_for("users.listar_usuarios"))

@user_bp.route("/toggle_admin/<int:id>", methods=["POST"])
@login_required
@admin_required
def toggle_admin(id):
    usuario = _usuario(id)
    
    # Protección de seguridad
    if usuario.id == current_user.id:
        flash("No puedes cambiarte el rol a ti mismo por seguridad.", "warning")
        return redirect(url_for("users.listar_usuarios"))

    if usuario.is_cm:
        flash("El rol CM se maneja desde el panel root.", "warning")
        return redirect(url_for("users.listar_usuarios"))

    # Como es un string, validamos la palabra y la cambiamos
    if usuario.rol == 'admin':
        usuario.rol = 'empleado'
    else:
        usuario.rol = 'admin'
        
    db.session.commit()
    
    nuevo_rol = "Administrador" if usuario.rol == 'admin' else "Empleado"
    flash(f"Rol actualizado: {usuario.username} ahora es {nuevo_rol}.", "success")
    
    return redirect(url_for("users.listar_usuarios"))
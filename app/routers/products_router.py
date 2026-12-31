from flask import Blueprint, render_template, request, redirect, url_for, flash
from flask_login import login_required, current_user
from app.decorators import admin_required
from app import db
from app.models.products import Product
from app.utils import registrar_auditoria
from sqlalchemy import case
import re
import unicodedata

product_bp = Blueprint("products", __name__, url_prefix="/products")

def _parse_precio(value):
    if not value:
        return 0.0
    v = value.strip()
    if ',' in v:
        v = v.replace('.', '').replace(',', '.')
    elif v.count('.') > 1 or ('.' in v and len(v.rsplit('.', 1)[1]) == 3):
        v = v.replace('.', '')
    return float(v)

def _normalizar_nombre_producto(value):
    texto = unicodedata.normalize('NFD', (value or '').strip().lower())
    texto = ''.join(c for c in texto if unicodedata.category(c) != 'Mn')
    palabras = re.findall(r'[a-z0-9]+', texto)
    normalizadas = []
    for palabra in palabras:
        if len(palabra) > 3 and palabra.endswith('ces'):
            palabra = palabra[:-3] + 'z'
        elif len(palabra) > 4 and palabra.endswith('es') and palabra[-3] not in 'aeiou':
            palabra = palabra[:-2]
        elif len(palabra) > 3 and palabra.endswith('s') and palabra[-2] in 'aeiou':
            palabra = palabra[:-1]
        normalizadas.append(palabra)
    return ' '.join(normalizadas)

def _buscar_producto_similar(nombre, excluir_id=None):
    clave = _normalizar_nombre_producto(nombre)
    productos = Product.query.filter(db.func.lower(Product.nombre) != 'deuda')
    if excluir_id is not None:
        productos = productos.filter(Product.id != excluir_id)
    productos = productos.order_by(Product.eliminado.asc(), Product.id.desc())
    return next((p for p in productos.all() if _normalizar_nombre_producto(p.nombre) == clave), None)

@product_bp.route("/")
@login_required
@admin_required
def listar_products():
    _trim = db.func.trim(Product.nombre)
    _priority = case(
        (db.or_(_trim.ilike('pastilla de cloro'), _trim.ilike('pastillas de cloro')), 0),
        (_trim.ilike('clarificador'), 1),
        (_trim.ilike('granulado'), 2),
        (_trim.ilike('granulado lento'), 3),
        (_trim.ilike('granulado rapido'), 4),
        else_=5
    )
    products = Product.query.filter(
        Product.eliminado == False,
        db.func.lower(Product.nombre) != 'deuda'
    ).order_by(_priority, Product.nombre).all()
    return render_template("products/list.html", products=products)

@product_bp.route("/create", methods=["GET", "POST"])
@login_required
@admin_required
def crear_product():
    if request.method == "POST":
        nombre = request.form.get("nombre", "").strip()
        precio = request.form.get("precio")
        unidad = request.form.get("unidad", "").strip()

        if not nombre or not precio or not unidad:
            flash("Todos los campos son obligatorios", "error")
            return redirect(url_for("products.crear_product"))

        anterior = _buscar_producto_similar(nombre)
        if anterior and not anterior.eliminado:
            flash(f"Ya existe un producto activo llamado {anterior.nombre}.", "error")
            return redirect(url_for("products.crear_product"))
        if anterior:
            nombre = anterior.nombre

        nuevo = Product(nombre=nombre, precio=_parse_precio(precio), unidad=unidad)
        db.session.add(nuevo)
        db.session.commit()
        registrar_auditoria(current_user.username, 'CREAR_PRODUCTO', f"{nombre} — ${precio} / {unidad}")
        db.session.commit()
        flash("Producto creado", "success")
        return redirect(url_for("products.listar_products"))
        
    productos_existentes = [
        {"nombre": p.nombre, "eliminado": p.eliminado}
        for p in Product.query.filter(db.func.lower(Product.nombre) != 'deuda').all()
    ]
    return render_template("products/create.html", productos_existentes=productos_existentes)

@product_bp.route("/edit/<int:id>", methods=["GET", "POST"])
@login_required
@admin_required
def editar_product(id):
    prod = Product.query.get_or_404(id)
    if request.method == "POST":
        prod.nombre = request.form.get("nombre")
        prod.precio = _parse_precio(request.form.get("precio"))
        prod.unidad = request.form.get("unidad")
        db.session.commit()
        registrar_auditoria(current_user.username, 'EDITAR_PRODUCTO', f"{prod.nombre} — ${prod.precio} / {prod.unidad}")
        db.session.commit()
        flash("Producto actualizado", "success")
        return redirect(url_for("products.listar_products"))
    return render_template("products/create.html", product=prod)

@product_bp.route("/toggle/<int:id>", methods=["POST"])
@login_required
@admin_required
def toggle_product(id):
    prod = Product.query.get_or_404(id)
    prod.activo = not prod.activo
    db.session.commit()
    return redirect(url_for("products.listar_products"))

@product_bp.route("/delete/<int:id>", methods=["POST"])
@login_required
@admin_required
def eliminar_product(id):
    prod = Product.query.get_or_404(id)
    prod.activo = False
    prod.eliminado = True
    registrar_auditoria(current_user.username, 'ELIMINAR_PRODUCTO', prod.nombre)
    db.session.commit()
    flash("Producto eliminado. El historial de visitas se conserva.", "success")
    return redirect(url_for("products.listar_products"))

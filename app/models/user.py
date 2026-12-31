from app import db
from flask_login import UserMixin
from werkzeug.security import generate_password_hash, check_password_hash

class User(UserMixin, db.Model):
    __tablename__ = 'users'
    __table_args__ = (
        db.Index('uq_users_username_activo', db.text('lower(btrim(username))'), unique=True,
                 postgresql_where=db.text('eliminado = false')),
    )
    
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(64), nullable=False)
    password_hash = db.Column(db.String(256))
    nombre = db.Column(db.String(64), nullable=True)
    
    # NUEVA COLUMNA DE JERARQUÍA
    rol = db.Column(db.String(20), default='empleado', nullable=False)
    equipo_id = db.Column(db.Integer, db.ForeignKey("equipos.id", ondelete="SET NULL"), nullable=True)
    eliminado = db.Column(db.Boolean, nullable=False, default=False, server_default=db.text('false'))

    # Sube con cada cambio de contraseña: las sesiones abiertas con la anterior dejan de valer
    sesion = db.Column(db.Integer, nullable=False, default=0, server_default=db.text('0'))

    def get_id(self):
        return f"{self.id}.{self.sesion or 0}"

    @classmethod
    def activos(cls):
        return cls.query.filter(cls.eliminado.is_(False))

    # Función para crear la contraseña encriptada
    def set_password(self, password):
        self.password_hash = generate_password_hash(password)
        self.sesion = (self.sesion or 0) + 1

    # Función para verificar si la contraseña es correcta
    def check_password(self, password):
        return check_password_hash(self.password_hash, password)

    @property
    def visible(self):
        """Nombre que ven todos. username es solo para entrar y lo que se guarda en los registros."""
        return self.nombre or self.username

    # Función de ayuda para saber rápido si es el jefe
    def is_admin(self):
        return self.rol in ('admin', 'demo')

    @property
    def is_cm(self):
        """Solo ve y descarga las fotos de las visitas."""
        return self.rol == 'cm'

    def puede_editar(self, visit):
        return self.is_admin() or visit.usuario_id == self.id

    def ve_montos(self):
        return self.is_admin()

    def __repr__(self):
        return f'<User {self.username} - Rol: {self.rol}>'
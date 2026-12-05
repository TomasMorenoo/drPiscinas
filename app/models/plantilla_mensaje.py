from app import db
from datetime import datetime
import re

DEFAULT_TEMPLATE_INDIVIDUAL = """{saludo}. ¿Cómo estás? Te paso el detalle de mantenimiento de la pile correspondiente a lo trabajado en el mes de {mes}

{resumen_total}

Detalle:
Mes de mantenimiento: *${mantenimiento}*
Productos Utilizados: *${extras}*
{detalle_productos}
Proporcional mes de mantenimiento: *${proporcional}*
Productos Utilizados: *${extras_proporcional}*
{detalle_proporcional}
Proporcional mes pasado de mantenimiento: *${proporcional_anterior}*
Productos Utilizados el mes pasado: *${extras_proporcional_anterior}*
{detalle_proporcional_anterior}
{servicios}
Recargo por falta de pago ({recargo_pct}%): *${recargo}*
Saldo adeudado de meses anteriores: *${saldo_anterior}*
Saldo a favor aplicado: *-${saldo_favor}*
Entregado este mes: *-${pagado}*

📌 *Recordatorio importante sobre el vencimiento:*

Te recordamos que el plazo para abonar es del 1 al {dia_limite} de cada mes inclusive.

A partir del día {recargo_dia}, los pagos pendientes tendrán un recargo administrativo del {recargo_pct}% sobre el total adeudado.

*Total con recargo a partir del día {recargo_dia}: ${total_con_recargo}*

*(Este es un mensaje automático. Si ya realizaste la transferencia, por favor envianos el comprobante para registrarlo)*

¡Muchas gracias por confiar en nosotros!
Dr. Piscinas"""

DEFAULT_TEMPLATE_RECORDATORIO = """{saludo}, le recordamos que aún tiene pendiente el pago de *${deuda}* correspondiente a {mes} {anio}.
Por falta de pago se aplicó un recargo del {recargo_pct}% (*${recargo}*), ya incluido en el total.
Por favor regularice a la brevedad.
Muchas Gracias.

_Este es un mensaje automático. Si ya realizaste el pago, por favor envianos el comprobante y desestimá este mensaje._
Saludos y disculpá las molestias.
*Dr. Piscinas*"""

DEFAULT_TEMPLATE_GRUPO = """{saludo}. ¿Cómo estás? Te paso el detalle de mantenimiento de las {cant} propiedades correspondiente a lo trabajado en el mes de {mes}

{resumen_total}

{lista_casas}
Recargo por falta de pago ({recargo_pct}%): *${recargo}*
Saldo adeudado de meses anteriores: *${saldo_anterior}*
Entregado este mes: *-${pagado}*
_(*) El total ya incluye un descuento de ${saldo_favor} por saldo a favor acumulado._

📌 *Recordatorio importante sobre el vencimiento:*

Te recordamos que el plazo para abonar es del 1 al {dia_limite} de cada mes inclusive.

A partir del día {recargo_dia}, los pagos pendientes tendrán un recargo administrativo del {recargo_pct}% sobre el total adeudado.

*Total con recargo a partir del día {recargo_dia}: ${total_con_recargo}*

*(Este es un mensaje automático. Si ya realizaste la transferencia, por favor envianos el comprobante para registrarlo)*

¡Muchas gracias por confiar en nosotros!
Dr. Piscinas"""

# Variables que ocultan su línea completa si el valor numérico es 0
VARS_CONDICIONALES = {'mantenimiento', 'extras', 'detalle_productos',
                      'proporcional', 'extras_proporcional', 'detalle_proporcional',
                      'proporcional_anterior', 'extras_proporcional_anterior', 'detalle_proporcional_anterior',
                      'saldo_anterior', 'pagado', 'saldo_favor', 'servicios',
                      'si_debe', 'recargo_pct', 'recargo_dia', 'dia_limite', 'total_con_recargo', 'recargo'}


def renderizar_template(template_str, variables):
    """
    variables: dict { nombre_var: (str_valor, num_valor_o_None) }
    Si num_valor <= 0 y la variable es condicional, la línea se oculta.
    """
    lines = template_str.split('\n')
    result = []

    for line in lines:
        skip = False
        for var_name in VARS_CONDICIONALES:
            if '{' + var_name + '}' in line:
                _, num_val = variables.get(var_name, ('', 0))
                if num_val is None or float(num_val) <= 0.01:
                    skip = True
                    break
        if skip:
            continue

        for var_name, (str_val, _) in variables.items():
            line = line.replace('{' + var_name + '}', str_val)

        result.append(line)

    output = '\n'.join(result)
    output = re.sub(r'\n{3,}', '\n\n', output)
    return output.strip()


class PlantillaMensaje(db.Model):
    __tablename__ = "plantillas_mensaje"

    id          = db.Column(db.Integer, primary_key=True)
    nombre      = db.Column(db.String(100), nullable=False)
    activa      = db.Column(db.Boolean, default=False, nullable=False)
    creada_en   = db.Column(db.DateTime, default=datetime.utcnow)

    # Columnas legacy (ya no se usan en generación, se mantienen para no romper la tabla)
    texto_intro_individual  = db.Column(db.Text)
    label_al_dia            = db.Column(db.String(200))
    label_total             = db.Column(db.String(200))
    label_detalle           = db.Column(db.String(200))
    label_mantenimiento     = db.Column(db.String(200))
    label_productos         = db.Column(db.String(200))
    label_saldo_anterior    = db.Column(db.String(200))
    label_entregado         = db.Column(db.String(200))
    cierre                  = db.Column(db.String(200))
    texto_intro_grupo       = db.Column(db.Text)
    label_saldo_favor       = db.Column(db.Text)

    # Nuevas columnas: templates libres
    template_individual     = db.Column(db.Text)
    template_grupo          = db.Column(db.Text)
    template_recordatorio   = db.Column(db.Text)


    @classmethod
    def get_activa(cls):
        p = cls.query.filter_by(activa=True).first()
        return p if p else cls()

    def get_template_individual(self):
        return self.template_individual or DEFAULT_TEMPLATE_INDIVIDUAL

    def get_template_grupo(self):
        return self.template_grupo or DEFAULT_TEMPLATE_GRUPO

    def get_template_recordatorio(self):
        return self.template_recordatorio or DEFAULT_TEMPLATE_RECORDATORIO

    def activar(self):
        PlantillaMensaje.query.update({"activa": False})
        self.activa = True

"""Novedades por versión. La primera entrada es la versión actual.
Al subir de versión, agregar una entrada arriba con un resumen breve.
admin=True: el ítem solo lo ven quienes ven montos (no empleados)."""
import re

CHANGELOG = [
    {
        "version": "V2.36.2",
        "fecha": "31/12/2026",
        "items": [
            {"texto": "En Visitas por Día también ves en cuántas casas se dejaron productos."},
        ],
    },
    {
        "version": "V2.36.1",
        "fecha": "31/12/2026",
        "items": [
            {"texto": "Pasar de una pantalla a otra es mucho más rápido."},
        ],
    },
    {
        "version": "V2.36.0",
        "fecha": "31/12/2026",
        "items": [
            {"texto": "En el recorrido podés sacar hasta 5 fotos de antes. Al terminar te pide la misma cantidad de después y te muestra cada una para repetirla desde el mismo lugar."},
            {"texto": "Los días que no se trabaja, el recorrido queda bloqueado."},
            {"texto": "Si al final se trabaja, tocá Se trabaja en Equipo, Semana, y el recorrido se desbloquea.", "admin": True},
        ],
    },
    {
        "version": "V2.35.0",
        "fecha": "31/12/2026",
        "items": [
            {"texto": "El recorrido ya sabe qué días no se trabaja: esas casas no aparecen y vuelven en su próxima visita."},
            {"texto": "En Equipo, Semana, está Feriados y vacaciones: cargás los días sin trabajo y esas casas no quedan como sin hacer. Lo que se cobra no cambia.", "admin": True},
            {"texto": "Antes de cada feriado te preguntamos en el inicio si se trabaja.", "admin": True},
        ],
    },
    {
        "version": "V2.34.4",
        "fecha": "31/12/2026",
        "items": [],
    },
    {
        "version": "V2.34.1",
        "fecha": "31/12/2026",
        "items": [
            {"texto": "Si no tenés las notificaciones activadas, hoy te lo recordamos con un botón para activarlas."},
        ],
    },
    {
        "version": "V2.34.0",
        "fecha": "31/12/2026",
        "items": [
            {"texto": "Cada casa guarda su precio mes por mes. Un aumento ya no puede aplicarse dos veces ni cambiar meses anteriores.", "admin": True},
            {"texto": "Al editar el precio de una casa, te pregunta si va desde este mes o desde el que viene.", "admin": True},
            {"texto": "Para deshacer aumentos, marcalos en la lista de Aumentos. El botón Deshacer de arriba ya no está.", "admin": True},
            {"texto": "Al reanudar una pausa, se cobra desde el primer día de visita marcado. Si cae el 15 o después, el proporcional y los productos pasan al mes siguiente, sin mora.", "admin": True},
            {"texto": "Los cobros se registran de a uno: dos personas a la vez o un doble toque ya no duplican un pago.", "admin": True},
            {"texto": "Extras masivos ya no carga productos en un mes pagado o con el mensaje enviado, y te avisa en qué casas no los cargó.", "admin": True},
            {"texto": "Se corrigieron los montos de diciembre de 6 casas que tenían mal el aumento o la pausa.", "admin": True},
            {"texto": "Los empleados ya no ven montos en la ficha del cliente.", "admin": True},
            {"texto": "Al cambiar una contraseña, se cierran las sesiones que ese usuario tenía abiertas en otros dispositivos."},
        ],
    },
    {
        "version": "V2.33.0",
        "fecha": "30/12/2026",
        "items": [
            {"texto": "En el recorrido, Adelantar también muestra las casas de tus compañeros. Ya no hace falta entrar con la cuenta del otro."},
        ],
    },
    {
        "version": "V2.32.0",
        "fecha": "29/12/2026",
        "items": [
            {"texto": "En Fotos, botón para descargar juntas todas las fotos del antes y el después de un día, sin las del motor."},
        ],
    },
    {
        "version": "V2.31.1",
        "fecha": "29/12/2026",
        "items": [
            {"texto": "En el desglose del empleado, Día por día muestra la hora, la casa y el tiempo de todas las visitas del recorrido."},
        ],
    },
    {
        "version": "V2.31.0",
        "fecha": "29/12/2026",
        "items": [
            {"texto": "En el recorrido, botón \"Me confundí de casa\": pasa la visita a la casa correcta sin perder las fotos ni el tiempo."},
            {"texto": "Si dejás algo andando, podés marcar \"Lo apaga el dueño/empleada\". Queda anotado en la visita y no se manda ningún aviso."},
            {"texto": "En Equipo > Números, tocá tu nombre para ver tu desglose: día por día, tiempo por casa, productos, olvidos y faltas."},
            {"texto": "En Números podés abrir el desglose de cualquier empleado. Cada empleado solo puede ver el suyo.", "admin": True},
        ],
    },
    {
        "version": "V2.30.2",
        "fecha": "29/12/2026",
        "items": [
            {"texto": "En el celular, los empleados tienen Equipo en la barra de abajo."},
            {"texto": "En el celular, Visitas muestra la misma tabla que en la computadora. Deslizala al costado para ver el resto."},
        ],
    },
    {
        "version": "V2.30.1",
        "fecha": "29/12/2026",
        "items": [
            {"texto": "En Semana, las tarjetas de los empleados aparecen cerradas. Tocá una para ver sus casas."},
        ],
    },
    {
        "version": "V2.30.0",
        "fecha": "29/12/2026",
        "items": [
            {"texto": "Mientras se restaura un backup aparece una pantalla de carga para todos, y la app vuelve sola cuando termina."},
        ],
    },
    {
        "version": "V2.29.0",
        "fecha": "29/12/2026",
        "items": [
            {"texto": "Si salís con el recorrido empezado, el botón del inicio dice \"Continuar recorrido\" y te lleva a la casa que estabas haciendo."},
            {"texto": "Al terminar una casa, la pregunta ahora es \"¿Se bajaron productos de la camioneta?\"."},
            {"texto": "Los empleados ahora pueden ver la sección Equipo: la semana de todos y los números, solo para mirar."},
            {"texto": "Los motivos de \"No se pudo hacer\" ahora se pueden agregar, cambiar y quitar desde Equipo, en Preguntas.", "admin": True},
            {"texto": "En Visitas, la doble visita se marca solo con el triángulo amarillo."},
            {"texto": "Abajo a la derecha se ve la versión de la app."},
            {"texto": "Restaurar un backup ya no falla si hay páginas abiertas usando la app.", "admin": True},
            {"texto": "Se arregló el cuadro para cambiar el nombre que se ve de cada empleado, que aparecía desarmado.", "admin": True},
        ],
    },
    {
        "version": "V2.28.0",
        "fecha": "29/12/2026",
        "items": [
            {"texto": "La tabla de Visitas muestra fecha, hora, casa, empleado, productos y duración. Tocá la i para ver qué productos se usaron."},
        ],
    },
    {
        "version": "V2.27.0",
        "fecha": "29/12/2026",
        "items": [
            {"texto": "Adelantar casas es más rápido: marcás todas las que querés de otro día y pasan juntas a tu recorrido de hoy."},
            {"texto": "En los productos de la visita queda un solo − y +: se sacaron las flechitas repetidas dentro del número."},
            {"texto": "Si dejás la pileta llenando o vaciando, ahora elegís 10, 15 o 30 minutos, 1 hora o un tiempo personalizado."},
            {"texto": "También podés elegir que te avise cuando termines el barrio: la notificación suena al hacer la última casa que te queda ahí."},
            {"texto": "La semana se muestra de lunes a viernes. Sábado y domingo aparecen solo si ese día hay casas."},
            {"texto": "Podés sacar más de una foto del motor: después de cada una, tocá \"Usar y sacar otra del motor\"."},
            {"texto": "Si usaste motor propio, marcalo en el paso de la foto del motor y no te la pide."},
            {"texto": "Si te olvidaste de sacar las fotos, tocá \"Me olvidé de sacar las fotos\" y podés guardar la visita igual."},
            {"texto": "En Números, las visitas de menos de 5 minutos ya no bajan el promedio. Aparecen en la columna Olvidos: tocá el número para ver cuáles son.", "admin": True},
        ],
    },
    {
        "version": "V2.26.0",
        "fecha": "28/12/2026",
        "items": [
            {"texto": "Para borrar una foto de una visita, tocá la X y elegí el motivo."},
            {"texto": "Cada empleado puede editar o borrar solo las visitas que cargó."},
            {"texto": "El motivo de cada foto borrada queda en Auditoría, con quién la borró y quién la había subido.", "admin": True},
        ],
    },
    {
        "version": "V2.25.1",
        "fecha": "28/12/2026",
        "items": [
            {"texto": "En computadora, Equipo tiene un menú al costado con todas sus secciones. En el celular siguen las pestañas arriba.", "admin": True},
            {"texto": "Desde root, el rol CM ahora también se elige al crear un usuario en Empleados, y se le puede poner a alguien que ya existe.", "admin": True},
        ],
    },
    {
        "version": "V2.25.0",
        "fecha": "28/12/2026",
        "items": [
            {"texto": "Nueva sección \"Equipo\" en el menú: junta Semana, Asignar, Números (las estadísticas de cada camioneta) y Empleados, con pestañas para pasar de una a otra.", "admin": True},
            {"texto": "El orden de las casas y las faltas ahora se manejan desde Semana: arrastrás las casas de cada empleado y marcás quién no va, sin entrar a otra pantalla.", "admin": True},
            {"texto": "Nuevo usuario CM: entra solo a las fotos de las visitas, ordenadas por día y por pileta, y las puede descargar. Se crea desde el panel root.", "admin": True},
            {"texto": "Las fotos que se cargan a mano en una visita ahora también se borran a los 30 días, igual que las del recorrido. La copia que queda en el celular se borra al mismo tiempo."},
        ],
    },
    {
        "version": "V2.24.0",
        "fecha": "28/12/2026",
        "items": [
            {"texto": "Mi recorrido junta todo en una sola pantalla: tus casas de hoy, los próximos días y los botones Ayudar, Adelantar y Hoy no voy."},
            {"texto": "Tus casas aparecen numeradas y las ordenás arrastrándolas, como una playlist. El orden queda guardado para ese día todas las semanas. Si querés saltear una, tocá la que vas a hacer."},
            {"texto": "El orden que arma cada empleado se ve también en Semana y en Asignar casas. Si lo cambiás vos, le cambia a él.", "admin": True},
            {"texto": "Podés adelantar casas tuyas de los próximos días. La que hacés hoy ya no aparece en su día, y si al final no la hacés, vuelve sola."},
            {"texto": "En Semana, las casas adelantadas muestran de qué día son.", "admin": True},
        ],
    },
    {
        "version": "V2.23.3",
        "fecha": "27/12/2026",
        "items": [
            {"texto": "El número de versión que aparece en la pantalla de ingreso ahora se actualiza solo.", "admin": True},
            {"texto": "Al cargar productos en el recorrido aparecen solo Cloro, Clarificador, Granulado y Boya. El resto está en el botón \"Otros\"."},
            {"texto": "El Excel de clientes tiene una columna nueva, \"Productos\", que dice Sí o No según si la casa usa productos.", "admin": True},
            {"texto": "Al terminar una casa podés marcar con quién la hiciste. Es opcional: si no tocás nada, queda que la hiciste solo. Si te olvidaste, se corrige desde editar la visita."},
            {"texto": "En las estadísticas de equipos, una casa hecha entre varios le suma a cada uno y cuenta una sola vez en el total del equipo.", "admin": True},
            {"texto": "Al borrar un empleado ya no se pierde lo que hizo: sus visitas y estadísticas quedan con su nombre. Sus casas quedan sin empleado y podés crear otro con el mismo nombre.", "admin": True},
        ],
    },
    {
        "version": "V2.23.2",
        "fecha": "26/12/2026",
        "items": [
            {"texto": "En Asignar casas, en la computadora, el cartel con el empleado elegido y el botón Guardar ahora está arriba de la lista de empleados, siempre a la vista.", "admin": True},
            {"texto": "El cierre del recorrido se puede desactivar desde el panel root, eligiendo \"Sin cierre\". Mientras está así, no llega el aviso de casas sin hacer.", "admin": True},
        ],
    },
    {
        "version": "V2.23.1",
        "fecha": "26/12/2026",
        "items": [
            {"texto": "Los avisos de la página de pruebas ya no llegan a los celulares que usan la página real.", "admin": True},
        ],
    },
    {
        "version": "V2.23.0",
        "fecha": "26/12/2026",
        "items": [
            {"texto": "Al asignarle una casa a un empleado, queda asignada también a su camioneta.", "admin": True},
            {"texto": "En Asignar casas, cada camioneta tiene un botón \"Rotar\": las casas del 1 pasan al 2, las del 2 al 3 y las del 3 al 1. También podés elegir a mano a quién pasan las de cada uno.", "admin": True},
            {"texto": "La rotación empieza al día siguiente, se puede cancelar antes y después volver a como estaba.", "admin": True},
            {"texto": "Si un empleado cambia de camioneta, sus casas quedan en la anterior, sin empleado, para repartirlas.", "admin": True},
            {"texto": "Cuando te cambian las casas, te llega un aviso el día anterior."},
        ],
    },
    {
        "version": "V2.22.0",
        "fecha": "26/12/2026",
        "items": [
            {"texto": "Al terminar una casa, el recorrido ahora pide dos fotos: una de cómo quedó la pileta y otra del motor. La del principio sigue igual."},
            {"texto": "Las fotos del recorrido ahora se borran solas al mes, en vez de a los 3 meses. Las que se suben a mano en una visita no se borran.", "admin": True},
            {"texto": "Al crear un cliente ya podés cargarle la info para el empleado y la guía con fotos, videos o PDF, sin tener que entrar después a editarlo.", "admin": True},
            {"texto": "En Asignar casas, el cartel con las casas marcadas y sus botones ya no queda cortado en la computadora.", "admin": True},
        ],
    },
    {
        "version": "V2.21.0",
        "fecha": "24/12/2026",
        "items": [
            {"texto": "La hora en que cierra el recorrido ya no es fija a las 19:00: se elige desde el panel root. El aviso de casas sin hacer sale a esa misma hora. Si cierra a las 17:00 o antes, reemplaza a la alerta de las 17:00 de las piletas sin frenar.", "admin": True},
        ],
    },
    {
        "version": "V2.20.0",
        "fecha": "23/12/2026",
        "items": [
            {"texto": "Al terminar una casa, el recorrido te pregunta si la dejaste llenando o vaciando y a qué hora hay que frenarla."},
            {"texto": "Lo que queda andando aparece en el inicio y en el recorrido hasta que alguien toca \"Se frenó\". Lo puede marcar cualquiera, también después de las 19:00."},
            {"texto": "Con \"Activar avisos en este celular\", en el inicio, te llega una notificación a la hora que pusiste. Si nadie la frenó, vuelve a sonar a las 17:00 y a las 19:00."},
            {"texto": "Te llega un aviso cuando dejan una pileta llenando o vaciando, a la hora de frenarla y cuando la frenan. Si nadie la frena, vuelve a sonar a las 17:00 y en el aviso de las 19:00.", "admin": True},
            {"texto": "En Semana, \"Preguntas del recorrido\" te deja agregar otras cosas que pueden quedar andando.", "admin": True},
        ],
    },
    {
        "version": "V2.19.0",
        "fecha": "23/12/2026",
        "items": [
            {"texto": "El recorrido cierra a las 19:00: después de esa hora no se empiezan casas ni se ayuda a otros equipos hasta el día siguiente. Si ya empezaste una, la podés terminar."},
            {"texto": "En Empleados, con el lápiz le cambiás a cada uno el nombre que se ve en toda la app, también en lo ya cargado. Sigue entrando con su mismo usuario y contraseña.", "admin": True},
            {"texto": "Equipos: en Empleados creás cada camioneta y elegís quién va en cada una. Es solo para estadísticas, las casas siguen siendo de cada empleado.", "admin": True},
            {"texto": "En Estadísticas, la pestaña Equipos muestra por mes o por año cuántas casas hizo cada uno, el tiempo promedio, las que no se pudieron y las ayudas.", "admin": True},
        ],
    },
    {
        "version": "V2.18.0",
        "fecha": "23/12/2026",
        "items": [
            {"texto": "Semana tiene un diseño nuevo: se ve cuántas casas van hechas y el estado de cada una."},
            {"texto": "El menú de arriba vuelve a la izquierda y marca en qué sección estás."},
            {"texto": "En Semana hay una columna por empleado con su avance, para ver de un vistazo quién va bien y quién va atrasado.", "admin": True},
            {"texto": "Cada empleado tiene un color fijo, el mismo en Semana, Asignar casas, Orden y faltas y Ayudar a otro equipo.", "admin": True},
            {"texto": "Asignar casas ya no está en el inicio: entrás desde Más o desde Semana.", "admin": True},
        ],
    },
    {
        "version": "V2.17.0",
        "fecha": "23/12/2026",
        "items": [
            {"texto": "Si un día no podés ir, tocá \"Hoy no voy\" en Mi recorrido. Tus casas quedan libres para otro equipo y le avisamos al administrador."},
            {"texto": "Cuando alguien falta, a todos les aparece un cartel con las casas sin atender."},
            {"texto": "Nuevo \"Ayudar a otro equipo\": ves las casas pendientes de los demás y tocás \"La hago yo\". Pasan a tu recorrido solo por hoy."},
            {"texto": "Si alguien ya está haciendo una casa, aparece avisado para que no vayan dos."},
            {"texto": "En la computadora, las opciones del menú de arriba ahora van centradas."},
            {"texto": "A las 19:00 te llega un aviso si quedaron casas sin hacer. En el inicio elegís si las pasás a otro día o las dejás así.", "admin": True},
            {"texto": "Al marcar una falta podés repartir las casas, como antes, o dejarlas libres para el que pueda.", "admin": True},
        ],
    },
    {
        "version": "V2.16.0",
        "fecha": "23/12/2026",
        "items": [
            {"texto": "Asignar casas es más simple: tocás un empleado, marcás todas sus casas y guardás. Las casas están de un lado y los empleados del otro.", "admin": True},
            {"texto": "Cada casa tiene un solo empleado, que va todos los días que se visita.", "admin": True},
            {"texto": "Podés filtrar las casas por empleado y por día. Tocando los días de una casa, los cambiás.", "admin": True},
            {"texto": "Ordenar el recorrido y repartir las casas cuando alguien falta ahora está en el botón Orden y faltas.", "admin": True},
        ],
    },
    {
        "version": "V2.15.1",
        "fecha": "23/12/2026",
        "items": [
            {"texto": "En la computadora, el menú de arriba ocupa todo el ancho."},
        ],
    },
    {
        "version": "V2.15.0",
        "fecha": "23/12/2026",
        "items": [
            {"texto": "En el inicio, \"Registrar visita\" ahora es \"Mi recorrido\": desde ahí empezás o seguís las casas de hoy. Si no tenés casas asignadas, el botón aparece bloqueado."},
            {"texto": "En el recorrido, el botón de información muestra la guía de cada casa: comentarios, fotos, videos y PDF."},
            {"texto": "Al cargar una visita, la lista muestra las casas que usan producto. Las otras se ven tocando el aviso de abajo."},
            {"texto": "Para cargar una visita suelta, entrá a Visitas y tocá Nueva visita."},
            {"texto": "Nueva página Asignar casas: están todas las casas, con buscador y filtros. Marcás una o varias y elegís los días y quién va.", "admin": True},
            {"texto": "En Asignar casas, entrando a un día, ordenás el recorrido de cada empleado y repartís las casas si alguien falta.", "admin": True},
            {"texto": "Al editar un cliente podés cargar una guía para el empleado con fotos, videos o PDF.", "admin": True},
            {"texto": "Al crear o editar un cliente podés marcar \"No usa producto\". Las casas que ya estaban cargadas quedan como que sí usan.", "admin": True},
            {"texto": "Aumentos: marcás uno o varios barrios en la misma operación y destildás las casas que no aumentan. Antes de aplicar ves cuántas aumentan y cuáles quedan afuera.", "admin": True},
            {"texto": "Semana ahora es solo para ver.", "admin": True},
            {"texto": "El menú de arriba quedó más liviano: Estadísticas y Stock pasaron a \"Más\", junto con lo que estaba en Configuración.", "admin": True},
        ],
    },
    {
        "version": "V2.14.0",
        "fecha": "23/12/2026",
        "items": [
            {"texto": "Recorrido del día: ves tus casas de hoy en orden y las podés subir o bajar arrastrando."},
            {"texto": "En cada casa sacás una foto al llegar y otra al terminar, y cargás observaciones y productos en el mismo paso."},
            {"texto": "Si no se pudo hacer una casa, lo marcás con el motivo."},
            {"texto": "Si no hay señal, la visita y las fotos quedan en el celular y se suben solas cuando vuelve."},
            {"texto": "En Semana arrastrás las casas de cada empleado para darle el orden del recorrido, y ves cuánto tardó en cada una o por qué no se pudo.", "admin": True},
            {"texto": "Al editar un cliente podés cargar \"Info para el empleado\" (perro, llave de paso, etc.), que se ve en el recorrido.", "admin": True},
            {"texto": "Las fotos del recorrido se borran solas a los 3 meses. La visita y los tiempos quedan.", "admin": True},
            {"texto": "Restaurar un backup ahora reemplaza todos los datos. Si el archivo falla, avisa y la base queda como estaba.", "admin": True},
        ],
    },
    {
        "version": "V2.13.0",
        "fecha": "23/12/2026",
        "items": [
            {"texto": "Nueva página Semana: ves de lunes a domingo qué casas tenés asignadas cada día y cuáles ya están hechas."},
            {"texto": "El inicio te avisa cuántas casas tenés asignadas para hoy."},
            {"texto": "En Semana marcás las casas de un día y elegís quién va. Queda así todas las semanas hasta que lo cambies.", "admin": True},
            {"texto": "Si alguien falta, con el botón \"Faltó hoy\" repartís sus casas entre los demás solo por ese día.", "admin": True},
            {"texto": "Al costado de Semana aparecen las casas activas sin día cargado: tocás una, elegís los días y listo.", "admin": True},
        ],
    },
    {
        "version": "V2.12.0",
        "fecha": "17/12/2026",
        "items": [
            {"texto": "En el historial de aumentos podés marcar uno o varios y revertirlos juntos.", "admin": True},
        ],
    },
    {
        "version": "V2.11.1",
        "fecha": "16/12/2026",
        "items": [
            {"texto": "Los aumentos ahora redondean siempre hacia arriba, al próximo múltiplo de $500.", "admin": True},
        ],
    },
    {
        "version": "V2.11.0",
        "fecha": "16/12/2026",
        "items": [
            {"texto": "Detalle de aumentos: al aplicar un aumento personalizado ves cada casa con su precio viejo y nuevo. También se abre desde el historial con \"Ver detalle\".", "admin": True},
        ],
    },
    {
        "version": "V2.10.3",
        "fecha": "10/12/2026",
        "items": [
            {"texto": "Perfil del cliente renovado: estado de cuenta, visitas agrupadas por mes y productos manuales en pestañas. Los botones ya no se salen de la tarjeta y las demás acciones están en el menú Acciones."},
            {"texto": "En el estado de cuenta del perfil, el botón PDF de cada mes descarga el comprobante directo.", "admin": True},
            {"texto": "Los nombres de los clientes se guardan con mayúscula en cada palabra (por ejemplo, MARU queda Maru). Los que ya estaban cargados se corrigieron solos."},
            {"texto": "Si te perdiste varias actualizaciones, este cartel te las muestra todas juntas."},
            {"texto": "El cartel de novedades ahora se puede deslizar desde el celular."},
        ],
    },
    {
        "version": "V2.10.2",
        "fecha": "05/12/2026",
        "items": [
            {"texto": "Pausar y reanudar con fecha exacta: \"Pausa desde\" y \"Reanuda el\" con calendario, en el perfil y en la lista de clientes.", "admin": True},
            {"texto": "Al elegir las fechas aparece un cartel que dice qué meses no se cobran y desde cuándo se cobra completo o proporcional.", "admin": True},
            {"texto": "Si la pausa arranca a mitad de mes, se cobra lo trabajado por semanas: 25%, 50%, 75% o 100%.", "admin": True},
            {"texto": "Si se reanuda el día 1, ese mes se cobra completo; si es otro día, se cobra proporcional en ese mismo mes.", "admin": True},
            {"texto": "Pausas más seguras: no deja reanudar antes del inicio, pausar dos veces, superponer pausas ni pausar meses ya pagados.", "admin": True},
            {"texto": "Deshacer o corregir una pausa recalcula solo los meses cerrados sin pagos.", "admin": True},
            {"texto": "Meses con proporcional por pausa: en el panel el abono aparece en amarillo (pasá el mouse para ver el detalle) y el WhatsApp lo muestra como \"Mantenimiento proporcional del mes\".", "admin": True},
            {"texto": "Nueva pestaña Cobros y mensajes → Comprobantes: cargás los datos del emisor y las formas de pago, y ves un comprobante de ejemplo listo para guardar en PDF.", "admin": True},
            {"texto": "Los teléfonos se muestran con su característica bien separada, por ejemplo 381 628-3581 o 11 4142-6771."},
            {"texto": "Si la sesión se vence con una pantalla abierta, en vez del error \"Bad Request\" aparece un aviso claro y te lleva solo de vuelta (o al login, y después a la misma pantalla)."},
        ],
    },
    {
        "version": "V2.10.1",
        "fecha": "05/12/2026",
        "items": [
            {"texto": "Editar visita: vuelven a funcionar el buscador de casas, el selector de productos y los botones para agregar o quitar productos."},
        ],
    },
    {
        "version": "V2.10.0",
        "fecha": "05/12/2026",
        "items": [
            {"texto": "Intereses por mora: el día 11 a las 00:00 se suma un 15% a lo que quedó impago del mes anterior. El % y el día se cambian en Cobros y mensajes > Intereses por mora.", "admin": True},
            {"texto": "Al cobrar a un cliente con recargo te pregunta si pagó el 100% (se perdona el recargo) o con recargo.", "admin": True},
            {"texto": "El dashboard muestra el recargo en cada cliente y los mensajes de WhatsApp lo incluyen.", "admin": True},
            {"texto": "El cierre de mes se hace solo el día 1 a las 00:00.", "admin": True},
        ],
    },
    {
        "version": "V2.9.1",
        "fecha": "04/12/2026",
        "items": [
            {"texto": "Mensajes de WhatsApp: vuelven al formato anterior, con el recordatorio de vencimiento y el total con recargo agregados.", "admin": True},
            {"texto": "El mensaje de grupo también incluye el recordatorio y el total con recargo.", "admin": True},
        ],
    },
    {
        "version": "V2.9.0",
        "fecha": "04/12/2026",
        "items": [
            {"texto": "Mensaje de WhatsApp por casa con nuevo formato: total a pagar, detalle, extras y recordatorio de vencimiento.", "admin": True},
            {"texto": "El mensaje muestra el total con recargo si se paga tarde. El % y el día del recargo se configuran en la plantilla.", "admin": True},
        ],
    },
    {
        "version": "V2.8.1",
        "fecha": "04/12/2026",
        "items": [
            {"texto": "Clientes: \"Eliminados\" pasa a llamarse \"Dados de baja\".", "admin": True},
            {"texto": "Arreglado el menú ⋮ de los clientes dados de baja, que quedaba tapado y no se podía tocar.", "admin": True},
        ],
    },
    {
        "version": "V2.8.0",
        "fecha": "04/12/2026",
        "items": [
            {"texto": "Clientes: menú ⋮ en cada fila con Editar, Pausar y Borrar.", "admin": True},
            {"texto": "Borrar un cliente es lo mismo que darlo de baja: deja de cobrarse y conserva todo su historial. Se ve en \"Dados de baja\" y se puede restaurar.", "admin": True},
            {"texto": "Si volvés a cargar una casa eliminada, podés restaurarla con su historial o empezar de cero.", "admin": True},
            {"texto": "Countries y barrios: menú ⋮ con Editar y Borrar. Si tienen historial se ocultan y se pueden restaurar.", "admin": True},
            {"texto": "El cobro proporcional aplica siempre, sin configurarlo.", "admin": True},
            {"texto": "Stock sin el cartel \"En prueba\" y menú de Configuración con separadores.", "admin": True},
        ],
    },
    {
        "version": "V2.7.0",
        "fecha": "04/12/2026",
        "items": [
            {"texto": "Auditoría → pestaña Versiones: historial de novedades de cada versión.", "admin": True},
        ],
    },
    {
        "version": "V2.6.1",
        "fecha": "04/12/2026",
        "items": [
            {"texto": "Las actualizaciones de la base de datos se aplican solas en cada actualización del sistema.", "admin": True},
        ],
    },
    {
        "version": "V2.6.0",
        "fecha": "04/12/2026",
        "items": [
            {"texto": "Promos repetidas: si cargás 10 kg de pastillas se aplican 2 promos (15 kg, 3 promos, etc.)."},
            {"texto": "En el detalle de la visita, los kg que entran en la promo ya no se repiten como productos sueltos."},
            {"texto": "Menú de Configuración más corto: Catálogo (productos, promociones y servicios), Ubicaciones (countries y barrios), Empleados y Cobros y mensajes.", "admin": True},
            {"texto": "Grupos ahora es una pestaña dentro de Clientes.", "admin": True},
            {"texto": "Productos Extra ahora es el botón \"Extras\" del Panel de Control.", "admin": True},
        ],
    },
    {
        "version": "V2.5.1",
        "fecha": "04/12/2026",
        "items": [
            {"texto": "Promos repetidas: si cargás 10 kg de pastillas se aplican 2 promos (15 kg, 3 promos, etc.)."},
        ],
    },
    {
        "version": "V2.5.0",
        "fecha": "04/12/2026",
        "items": [
            {"texto": "Cartel de novedades: al entrar a una versión nueva vas a ver un resumen de lo que cambió."},
        ],
    },
    {
        "version": "V2.4.1",
        "fecha": "04/12/2026",
        "items": [
            {"texto": "Los servicios sin precio en el catálogo piden cargar un precio en la visita."},
            {"texto": "Promos automáticas: al cargar 5 kg de pastillas se aplica sola la promo, y al elegir la promo se agregan los productos."},
            {"texto": "Doble visita: solo avisa si las dos visitas comparten productos."},
        ],
    },
    {
        "version": "V2.4.0",
        "fecha": "03/12/2026",
        "items": [
            {"texto": "Servicios: carga de trabajos extra en la visita, desde el catálogo o escribiéndolos (también sin conexión)."},
            {"texto": "Catálogo de servicios con precio sugerido opcional.", "admin": True},
            {"texto": "WhatsApp: sección \"Extras\" con cada servicio y su monto.", "admin": True},
            {"texto": "Dashboard: ícono ⓘ en Productos con el detalle de productos y servicios.", "admin": True},
        ],
    },
    {
        "version": "V2.3.0",
        "fecha": "03/12/2026",
        "items": [
            {"texto": "Cálculo unificado de proporcionales, productos y saldos: dashboard, perfil, WhatsApp y planilla muestran los mismos números.", "admin": True},
        ],
    },
    {
        "version": "V2.2.1",
        "fecha": "02/12/2026",
        "items": [
            {"texto": "Cierre automático del mes anterior al entrar al Panel de Control.", "admin": True},
        ],
    },
    {
        "version": "V2.2.0",
        "fecha": "02/12/2026",
        "items": [
            {"texto": "Botón \"Cobrar este mes\" en altas con proporcional diferido: con proporcional o abono completo.", "admin": True},
            {"texto": "Arreglos en saldos a favor y en meses con pausa.", "admin": True},
        ],
    },
    {
        "version": "V2.1.1",
        "fecha": "12/11/2026",
        "items": [
            {"texto": "Carga de visitas sin conexión, con detección de visitas duplicadas."},
            {"texto": "Orden natural de lotes en casas, dashboard y grupos."},
            {"texto": "Versión del sistema visible en el login."},
        ],
    },
]


# Cartel único para quien nunca vio un cartel de novedades (existen desde V2.5.0; producción venía de V2.1.1).
# Resume todo hasta RESUMEN_HASTA; las versiones posteriores se muestran aparte.
RESUMEN_HASTA = "V2.10.2"
CARTEL_DESDE = "V2.5.0"
RESUMEN = {
    "version": "Novedades",
    "fecha": "desde la V2.1.1",
    "secciones": [
        {"titulo": "Visitas", "items": [
            "Servicios: se pueden cargar trabajos extra en la visita, eligiéndolos del catálogo o escribiéndolos. Funciona también sin conexión.",
            "Si el servicio no tiene precio en el catálogo, la visita pide cargarlo.",
            "Promos automáticas: al cargar los productos de una promo se aplica sola, y al elegir la promo se agregan sus productos.",
            "Promos repetidas: 10 kg de pastillas son 2 promos, 15 kg son 3.",
            "En el detalle de la visita, los kg que entran en la promo ya no se repiten como productos sueltos.",
            "Doble visita: solo avisa si las dos visitas del día comparten productos.",
            "Editar visita: vuelven a funcionar el buscador de casas y los botones de productos.",
        ]},
        {"titulo": "Cobros", "admin": True, "items": [
            "Intereses por mora: el día 11 a las 00:00 se suma un 15% a lo que quedó impago del mes anterior. El % y el día se cambian en Cobros y mensajes → Intereses por mora.",
            "Al cobrar a un cliente con recargo te pregunta si pagó el 100% (se perdona el recargo) o con recargo.",
            "El mes anterior se cierra solo el día 1 a las 00:00.",
            "Botón \"Cobrar este mes\" en las altas con proporcional diferido: con proporcional o abono completo.",
            "El proporcional aplica siempre, sin configurarlo.",
            "Dashboard, perfil, WhatsApp y planilla muestran los mismos números.",
            "Arreglos en saldos a favor y en meses con pausa.",
        ]},
        {"titulo": "WhatsApp", "admin": True, "items": [
            "Recordatorio de vencimiento y total con recargo, en el mensaje por casa y en el de grupo.",
            "Sección \"Extras\" con cada servicio y su monto, y línea de recargo si se aplicó.",
        ]},
        {"titulo": "Clientes", "admin": True, "items": [
            "Menú ⋮ en cada cliente con Editar, Pausar y Borrar.",
            "Borrar es dar de baja: deja de cobrarse y conserva el historial. Se ve en \"Dados de baja\" y se puede restaurar.",
            "Si volvés a cargar una casa borrada, podés restaurarla con su historial o empezar de cero.",
            "Countries y barrios con historial se ocultan al borrarlos y se pueden restaurar.",
            "Pausas con fecha exacta: se pausa y se reanuda un día puntual, y se cobra proporcional lo trabajado. Al elegir las fechas, un cartel muestra qué meses no se cobran. No deja reanudar antes del inicio, pausar dos veces ni pausar meses ya pagados.",
        ]},
        {"titulo": "Menú y sistema", "admin": True, "items": [
            "Configuración agrupada en pestañas: Catálogo, Ubicaciones, Empleados y Cobros y mensajes. Grupos ahora es una pestaña dentro de Clientes.",
            "Productos Extra ahora es el botón \"Extras\" del Panel de Control, con el ícono ⓘ que muestra el detalle.",
            "Auditoría → pestaña Versiones con el historial de cambios.",
            "Cartel de novedades como este en cada versión nueva.",
            "Si la sesión se vence, aparece un aviso claro y te lleva solo de vuelta a donde estabas.",
            "Cobros y mensajes → Comprobantes: datos del emisor y comprobante de servicio en PDF.",
            "Teléfonos con la característica bien separada (ej. 381 628-3581).",
        ]},
    ],
}


def _v(s):
    return tuple(int(x) for x in re.findall(r'\d+', s or ''))


def version_actual():
    return CHANGELOG[0]["version"]


def _clave(user):
    return f"novedades_vista_{user.id}"


def _resumen(ve):
    secs = [{"titulo": s["titulo"], "items": s["items"]} for s in RESUMEN["secciones"] if ve or not s.get("admin")]
    return {"version": RESUMEN["version"], "fecha": RESUMEN["fecha"], "secciones": secs} if secs else None


def pendientes(user):
    if user.is_cm:
        return []
    from app.models.configuracion import Configuracion
    visto = Configuracion.get(_clave(user))
    visto = str(visto).partition('#')[0] if visto else None
    if visto and _v(visto) >= _v(version_actual()):
        return []
    ve = user.ve_montos()
    if not visto or _v(visto) < _v(CARTEL_DESDE):
        r = _resumen(ve)
        entradas = [e for e in CHANGELOG if _v(e["version"]) > _v(RESUMEN_HASTA)]
    else:
        r = None
        entradas = [e for e in CHANGELOG if _v(e["version"]) > _v(visto)]
    out = []
    for e in entradas:
        items = [i["texto"] for i in e["items"] if ve or not i.get("admin")]
        if items:
            out.append({"version": e["version"], "fecha": e.get("fecha", ""), "items": items})
    if r:
        out.append(r)
    return out


def marcar_visto(user):
    from app import db
    from app.models.configuracion import Configuracion
    Configuracion.set(_clave(user), version_actual())
    db.session.commit()

"""Días en que no se trabaja: fiestas fijas, feriados y vacaciones. Solo cambian el recorrido: el abono es mensual y no depende de esto."""
import json
from datetime import date, datetime, timedelta
from urllib.request import Request, urlopen
from app import db
from app.models.configuracion import Configuracion
from app.models.dia_libre import DiaLibre

# Todos los años, salvo que el administrador marque que ese día se trabaja
FIJOS = {(1, 1): 'Año Nuevo', (12, 24): 'Nochebuena', (12, 25): 'Navidad', (12, 31): 'Fin de año'}
URL = 'https://api.argentinadatos.com/v1/feriados/{}'
CLAVE = 'feriados'
CLAVE_AVISO = 'feriado_avisado'
MAX_DIAS = 62
DIAS_ATRAS = 31
DIAS_PREGUNTA = 10
DIAS_AVISO = 3
_reintento = None


class ErrorDias(Exception):
    pass


def _rango(desde, hasta):
    return [desde + timedelta(days=n) for n in range((hasta - desde).days + 1)]


def entre(desde, hasta):
    """{fecha: motivo} de los días en que no se trabaja."""
    out = {f: FIJOS[f.month, f.day] for f in _rango(desde, hasta) if (f.month, f.day) in FIJOS}
    for d in DiaLibre.query.filter(DiaLibre.fecha.between(desde, hasta)):
        if d.trabaja:
            out.pop(d.fecha, None)
        else:
            out[d.fecha] = d.motivo
    return out


def motivo(fecha):
    return entre(fecha, fecha).get(fecha)


def _corrido(fecha, tipo):
    """Los trasladables: martes o miércoles van al lunes anterior; jueves o viernes, al siguiente (ley 27.399)."""
    if tipo == 'trasladable' and fecha.weekday() in (1, 2, 3, 4):
        return fecha + timedelta(days=-fecha.weekday() if fecha.weekday() < 3 else 7 - fecha.weekday())
    return fecha


def feriados(desde, hasta):
    """{fecha: nombre} según la última consulta a la API."""
    out = {}
    for lista in ((Configuracion.get(CLAVE) or {}).get('anios') or {}).values():
        for f, nombre in lista:
            f = date.fromisoformat(f)
            if desde <= f <= hasta:
                out[f] = nombre
    return out


def _bajar(anio):
    with urlopen(Request(URL.format(anio), headers={'User-Agent': 'Mozilla/5.0'}), timeout=8) as r:
        datos = json.loads(r.read(200_000))
    lista = [(_corrido(date.fromisoformat(d['fecha']), d.get('tipo')).isoformat(), str(d['nombre']).strip()[:80]) for d in datos]
    if any(f[:4] != str(anio) for f, _ in lista):
        raise ValueError('fechas de otro año')
    return lista


def actualizar():
    """Una vez por día. Si la API no responde quedan los que ya estaban y se reintenta en una hora."""
    global _reintento
    ahora = datetime.now()
    guardado = Configuracion.get(CLAVE) or {}
    if guardado.get('dia') == ahora.date().isoformat() or (_reintento and ahora < _reintento):
        return
    _reintento = ahora + timedelta(hours=1)
    db.session.commit()  # no deja la conexión tomada mientras espera a la API
    anios = dict(guardado.get('anios') or {})
    for a in (ahora.year, ahora.year + 1):
        nuevos = _bajar(a)
        if nuevos:
            anios[str(a)] = nuevos
    Configuracion.set(CLAVE, {'dia': ahora.date().isoformat(), 'anios': {a: v for a, v in anios.items() if int(a) >= ahora.year}})
    db.session.commit()


def por_decidir(dias=DIAS_PREGUNTA):
    """[(fecha, nombre)] de los próximos feriados en que tocan casas y nadie dijo si se trabaja."""
    from app.services import semana
    hoy = date.today()
    fs = feriados(hoy, hoy + timedelta(days=dias))
    if not fs:
        return []
    decididos = {d.fecha for d in DiaLibre.query.filter(DiaLibre.fecha.in_(fs))}
    faltan = sorted(f for f in fs if f not in decididos and (f.month, f.day) not in FIJOS)
    if not faltan:
        return []
    con_visitas = {d for c in semana.casas_vigentes() for d in semana.dias_de(c)}
    return [(f, fs[f]) for f in faltan if f.weekday() in con_visitas]


def avisar():
    """Desde las 10, un solo aviso por feriado sin decidir que ya está cerca."""
    from app.push_utils import enviar_push_novedades
    from app.services.semana import DIAS
    if datetime.now().hour < 10:
        return
    avisado = Configuracion.get(CLAVE_AVISO) or ''
    nuevos = [(f, n) for f, n in por_decidir(DIAS_AVISO) if f.isoformat() > avisado]
    if not nuevos:
        return
    Configuracion.set(CLAVE_AVISO, nuevos[-1][0].isoformat())
    db.session.commit()
    f, n = nuevos[0]
    enviar_push_novedades(f"El {DIAS[f.weekday()].lower()} {f.strftime('%d/%m')} es feriado", f"{n}. Entrá y decí si se trabaja.")


def _validar(desde, hasta):
    if hasta < desde:
        raise ErrorDias("La fecha de fin tiene que ser igual o posterior a la de inicio.")
    if (hasta - desde).days >= MAX_DIAS:
        raise ErrorDias("Son demasiados días. Revisá las fechas.")
    if desde < date.today() - timedelta(days=DIAS_ATRAS) or hasta > date.today() + timedelta(days=400):
        raise ErrorDias("Esa fecha está muy lejos. Revisala.")


def _guardar(fecha, texto, trabaja):
    d = db.session.get(DiaLibre, fecha) or DiaLibre(fecha=fecha)
    d.motivo, d.trabaja = texto, trabaja
    db.session.add(d)


def marcar(desde, hasta, texto):
    """No se trabaja esos días. Las casas esperan a su próxima visita."""
    _validar(desde, hasta)
    texto = (texto or '').strip()[:80] or feriados(desde, desde).get(desde) or 'Sin trabajo'
    for f in _rango(desde, hasta):
        _guardar(f, texto, False)
    return texto


def trabajar(desde, hasta):
    """Esos días sí se trabaja: vuelven las casas de siempre."""
    _validar(desde, hasta)
    fs = feriados(desde, hasta)
    for f in _rango(desde, hasta):
        nombre = fs.get(f) or FIJOS.get((f.month, f.day))
        if nombre:
            _guardar(f, nombre, True)
        else:
            DiaLibre.query.filter_by(fecha=f).delete(synchronize_session=False)


def proximos():
    """[{desde, hasta, motivo}] de hoy en adelante; los días seguidos con el mismo motivo van juntos."""
    hoy = date.today()
    out = []
    for f, m in sorted(entre(hoy, hoy + timedelta(days=370)).items()):
        if out and out[-1]['motivo'] == m and out[-1]['hasta'] == f - timedelta(days=1):
            out[-1]['hasta'] = f
        else:
            out.append({'desde': f, 'hasta': f, 'motivo': m})
    return out


def feriados_que_siguen():
    """[{fecha, nombre, trabaja}] de los feriados del próximo año que hoy figuran como días de trabajo."""
    hoy = date.today()
    hasta = hoy + timedelta(days=370)
    libres = entre(hoy, hasta)
    decididos = {d.fecha for d in DiaLibre.query.filter(DiaLibre.fecha.between(hoy, hasta), DiaLibre.trabaja)}
    fs = {**{f: FIJOS[f.month, f.day] for f in _rango(hoy, hasta) if (f.month, f.day) in FIJOS}, **feriados(hoy, hasta)}
    return [{'fecha': f, 'nombre': n, 'trabaja': f in decididos} for f, n in sorted(fs.items()) if f not in libres and f.weekday() < 6]

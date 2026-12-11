"""Canal exacto de cada evento, cruzando la guía con una EPG (XMLTV) de canales de España.

Fuente: EPG dobleM (github.com/davidmuma/EPG_dobleM), un único XMLTV comprimido
(~5,5 MB) que se baja UNA vez por pasada y se cachea 3 h. Solo biblioteca estándar.

Reglas (la app no debe adivinar nunca):
- `canalesExactos`: canales de España cuyo programa, a la hora del evento, nombra
  a los DOS equipos/deportistas (o, en eventos únicos, el lugar y el deporte) y no
  es una previa, un resumen o una repetición.
- `canalesDescartados`: canales que la fuente nombró y que la EPG, a esa hora,
  muestra con OTRA cosa concreta (otro partido en directo, otro deporte, otro
  tipo de programa). Un título genérico («UEFA Conference League», «Programa por
  determinar») no descarta nada. Los servicios (DAZN, Movistar+, HBO Max...) nunca
  se descartan: no son canales.
- Solo eventos con hora confirmada y dentro del horizonte de la EPG.
"""
from __future__ import annotations

import gzip
import io
import re
import sys
import time
import urllib.request
import xml.etree.ElementTree as ET
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

from cruce import _base, nombra

URL = "https://raw.githubusercontent.com/davidmuma/EPG_dobleM/master/guiatv_sincolor.xml.gz"
NOMBRE_FUENTE = "EPG dobleM (github.com/davidmuma/EPG_dobleM)"
USER_AGENT = "tamix-guia-deportes/0.2 (uso personal sin animo de lucro; 1 descarga cada 3 h)"
CACHE_TTL_S = 3 * 3600
VENTANA = timedelta(hours=2)          # se miran los programas que empiezan hasta ±2 h del evento
HOLGURA_SIN_DIRECTO = timedelta(minutes=30)
TAPA_PROGRAMA = timedelta(hours=8)    # un programa más largo no se indexa entero
MIN_PROGRAMAS_HORA = 20                # menos programas en esa hora = la EPG no la cubre

# Canales de España con derechos deportivos o generalistas. Lista CERRADA: la EPG
# también trae canales de Reino Unido, Alemania, Francia, Portugal y Latinoamérica
# (DAZN DE, TNT Sports, FOX SPORTS...) que emiten lo mismo y no valen en España.
_ESPANA = re.compile(
    r"^(?:M\+ |Movistar Plus|DAZN|Eurosport [12]$|LaLiga TV|Teledeporte$|La [12]$|Antena 3$|"
    r"Cuatro$|Telecinco$|La Sexta$|GOL|TV3$|Esport 3$|El 33$|Canal Sur|Andalucía TV$|"
    r"Aragón TV$|Telemadrid$|La Otra$|etb[12]$|TVG2?$|À Punt$|IB3|TV Canaria$|CMM TV$|"
    r"TPA[78]|Canal Extremadura$|Navarra TV|Real Madrid TV$|Betis TV$|Top Barça$|"
    r"Primera Federación|FANPLAY TV|Tennis Channel$|MyPadel TV$|NBA TV$|Red Bull TV)", re.I)
# «DAZN LALIGA EA SPORTS» (bloque de la app DAZN) lista TODOS los partidos de LaLiga,
# también los de Movistar: no es un canal sintonizable en España, se excluye.
_NO_ESPANA = re.compile(r"^[A-Z]{2} [|·] |\b(?:Cataluña|Canarias|Internacional|Europa|SAT)$|"
                        r"^DAZN LALIGA EA SPORTS", re.I)

# Títulos que nombran el partido pero NO son el partido.
_DERIVADO = re.compile(
    r"\b(?:previa|post|resumen|resumenes|lo mejor|el club de|proximo partido|weigh in|pesaje|"
    r"breakdown|countdown|rueda de prensa|highlights|repeticion|analisis|la noche de|"
    r"tiempo de juego|carrusel|el dia despues|camino a)\b")
_GENERICO = re.compile(r"programa por determinar|sin detalles|retransmisi[oó]n deportiva|^\s*$", re.I)
_FEMENINO = re.compile(r"\b(?:liga f|lf endesa|lf|femenin[oa]s?|feminas|women|womens|wsl|ladies)\b")
_PAREJA = re.compile(r"\w\s*-\s*\w|\bvs?\b|\s@\s")

# Deporte de la guía -> palabras de la categoría XMLTV.
DEPORTE_CAT = {
    "futbol": ("futbol", "football"), "baloncesto": ("baloncesto", "basket"),
    "tenis": ("tenis", "tennis"), "motociclismo": ("motociclismo", "motor", "motogp"),
    "automovilismo": ("automovilismo", "motor", "formula", "rally"),
    "ciclismo": ("ciclismo", "ciclocros", "ciclocross"), "balonmano": ("balonmano",),
    "combate": ("artes marciales", "boxeo", "lucha", "mma", "kickboxing"),
}
_CAT_GENERICA = {"deportes", "deporte", "programa", "otros", "otros deportes", "programa deportes",
                 "programa deportivo", "olimpicos", "extremo", "informacion", "sports", "deportes extremos"}

# Nombres que la fuente da y que son servicios/plataformas, no canales (clave normalizada).
SERVICIOS = {"dazn", "movistar+", "movistarplus+", "movistarplus", "hbomax", "max", "primevideo",
             "amazonprimevideo", "disney+", "netflix", "rtveplay", "daznappgratis",
             "movistar+app", "orangetv", "vodafonetv"}


def _clave_canal(nombre: str) -> str:
    """«M+ LALIGA» y «M+ LaLiga HD»... -> «m+laliga», «m+laligahd»; quita «(Cataluña)»."""
    s = re.sub(r"\([^)]*\)", "", nombre or "")
    return "+".join(re.sub(r"[^a-z0-9]", "", _base(x)) for x in s.split("+"))


@dataclass(frozen=True)
class Programa:
    canal: str            # nombre visible: «M+ Liga de Campeones 4», «Eurosport 2»
    inicio: datetime
    fin: datetime
    titulo: str
    categoria: str

    @property
    def directo(self) -> bool:
        return self.titulo.strip().upper().startswith("DIRECTO")


@dataclass
class Guia:
    generada: str = ""
    por_hora: dict = field(default_factory=lambda: defaultdict(list))
    por_canal: dict = field(default_factory=lambda: defaultdict(list))
    claves: dict = field(default_factory=dict)   # clave normalizada de nombre -> canal
    desde: datetime | None = None
    hasta: datetime | None = None

    def cubre(self, t: datetime) -> bool:
        """Hay programación real a esa hora (no basta con el rango: algún canal trae
        restos de meses atrás)."""
        return len(self.por_hora.get(_hora(t), ())) >= MIN_PROGRAMAS_HORA

    def cerca(self, t: datetime) -> list[Programa]:
        vistos, fuera = set(), []
        h = _hora(t - VENTANA)
        while h <= _hora(t + VENTANA):
            for p in self.por_hora.get(h, ()):
                if id(p) not in vistos:
                    vistos.add(id(p))
                    fuera.append(p)
            h += timedelta(hours=1)
        return fuera

    def en(self, canal: str, t: datetime) -> Programa | None:
        for p in self.por_canal.get(canal, ()):
            if p.inicio <= t < p.fin:
                return p
        return None


def _hora(t: datetime) -> datetime:
    return t.replace(minute=0, second=0, microsecond=0)


def _fecha(s: str) -> datetime:
    """«20261213010000 +0100» -> datetime en UTC (respeta el desfase de cada programa)."""
    s = s.strip()
    base = datetime.strptime(s[:14], "%Y%m%d%H%M%S")
    m = re.search(r"([+-])(\d{2})(\d{2})$", s)
    if m:
        off = timedelta(hours=int(m[2]), minutes=int(m[3]))
        base = base - off if m[1] == "+" else base + off
    return base.replace(tzinfo=timezone.utc)


def es_espana(nombre: str) -> bool:
    return bool(_ESPANA.search(nombre)) and not _NO_ESPANA.search(nombre)


def cargar(datos: bytes) -> Guia:
    """Lee un XMLTV (comprimido o no) y se queda con los canales de España."""
    if datos[:2] == b"\x1f\x8b":
        datos = gzip.decompress(datos)
    g = Guia()
    nombres: dict[str, str] = {}
    for _ev, el in ET.iterparse(io.BytesIO(datos), events=("end",)):
        if el.tag == "tv":
            break
        if el.tag == "channel":
            dn = [d.text.strip() for d in el.findall("display-name") if d.text]
            if dn and es_espana(dn[0]) and dn[0] not in g.por_canal:
                nombres[el.get("id")] = dn[0]
                g.por_canal[dn[0]] = []
                for d in dn:
                    g.claves.setdefault(_clave_canal(d), dn[0])
            el.clear()
        elif el.tag == "programme":
            canal = nombres.get(el.get("channel"))
            if canal:
                ini, fin = _fecha(el.get("start")), _fecha(el.get("stop"))
                p = Programa(canal, ini, fin, (el.findtext("title") or "").strip(),
                             (el.findtext("category") or "").strip())
                g.por_canal[canal].append(p)
                h = _hora(ini)
                while h < min(fin, ini + TAPA_PROGRAMA):
                    g.por_hora[h].append(p)
                    h += timedelta(hours=1)
                g.desde = ini if g.desde is None or ini < g.desde else g.desde
                g.hasta = fin if g.hasta is None or fin > g.hasta else g.hasta
            el.clear()
    for lista in g.por_canal.values():
        lista.sort(key=lambda p: p.inicio)
    m = re.search(rb'generator-info-name="([^"]*)"', datos[:500])
    g.generada = m[1].decode("utf-8", "replace") if m else ""
    return g


def descargar(cache: Path, url: str = URL) -> bytes | None:
    """Una descarga por pasada; caché de 3 h; si falla, la caché vieja (< 24 h) o nada."""
    cache.mkdir(exist_ok=True)
    f = cache / "epg-dobleM.xml.gz"
    if f.exists() and time.time() - f.stat().st_mtime < CACHE_TTL_S:
        return f.read_bytes()
    try:
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=60) as r:
            datos = r.read()
        if datos[:2] != b"\x1f\x8b":
            raise ValueError("no es un .gz")
        f.write_bytes(datos)
        return datos
    except Exception as e:  # sin EPG la guía se publica igual, sin canales exactos
        print(f"EPG: fallo al descargar ({e})", file=sys.stderr)
        if f.exists() and time.time() - f.stat().st_mtime < 24 * 3600:
            return f.read_bytes()
        return None


# ---------------------------------------------------------------- cruce


def _sin_tbd(nombre: str | None) -> bool:
    return bool(nombre) and not re.search(r"\b(?:tbd|tbc|por determinar|ganador|perdedor)\b",
                                          _base(nombre))


def _femenino(p: dict) -> bool:
    return bool(_FEMENINO.search(_base(" ".join(
        str(p.get(k) or "") for k in ("competicion", "local", "visitante")))))


def _cat_deporte(categoria: str) -> str | None:
    """Deporte de la guía según la categoría XMLTV; '' si es un deporte que no
    está en la guía (snooker, esquí...); None si es genérica o no es deporte."""
    c = _base(categoria)
    if "futbol sala" in c or "futsal" in c:
        return ""
    for dep, claves in DEPORTE_CAT.items():
        if any(k in c for k in claves):
            return dep
    partes = [_base(x) for x in categoria.split(",")]
    if partes and partes[0] in ("deportes", "deporte"):
        resto = [x for x in partes[1:] if x and x not in _CAT_GENERICA]
        return "" if resto else None
    return None


def _es_el_evento(p: dict, prog: Programa) -> bool:
    titulo = _base(prog.titulo)
    if _DERIVADO.search(titulo) or _generico(prog):
        return False
    if _FEMENINO.search(titulo) and not _femenino(p):
        return False  # Liga F con los mismos equipos que el partido masculino
    dep = _cat_deporte(prog.categoria)
    if p.get("visitante"):
        if dep is not None and dep != p["deporte"]:
            return False  # «Real Madrid» de fútbol no es el «Real Madrid Baloncesto»
        return nombra(prog.titulo, p["local"]) and nombra(prog.titulo, p["visitante"])
    # evento único (carrera, etapa, velada): lugar + mismo deporte + directo
    if not prog.directo or dep != p["deporte"]:
        return False
    lugar = re.sub(r"\([^)]*\)", " ", p["local"].split("·")[0])
    if not any(len(t) >= 4 for t in _base(lugar).split()) or not nombra(prog.titulo, lugar):
        return False
    comp = [x for x in _base(p.get("competicion", "")).split() if len(x) >= 4]
    if comp and not any(nombra(prog.titulo, x) for x in comp):
        return False  # «Semifinal 1» solo vale si el título también nombra la competición
    sexo = _base(p["local"])
    if "femenin" in sexo and re.search(r"\b(?:m|masculin[oa])\b", titulo):
        return False
    if "masculin" in sexo and re.search(r"\b(?:f|femenin[oa])\b", titulo):
        return False
    return True


def _en_hora(prog: Programa, t: datetime) -> bool:
    """El programa cubre el inicio del evento (o arranca poco después)."""
    if not (prog.inicio <= t + timedelta(minutes=30) and prog.fin > t):
        return False
    if prog.directo:  # un bloque en directo que cubre el inicio vale aunque empiece antes
        return True
    return abs(prog.inicio - t) <= HOLGURA_SIN_DIRECTO


def _generico(prog: Programa) -> bool:
    """Título que no dice qué se emite: vacío, «Programa por determinar», o el
    propio nombre del canal («Teledeporte», «M+ Liga de Campeones 2»)."""
    t = _base(re.sub(r"^DIRECTO\s*", "", prog.titulo, flags=re.I))
    return bool(_GENERICO.search(prog.titulo)) or t == _base(prog.canal) or t.startswith(_base(prog.canal) + " t")


ESPERA_DESCARTE = timedelta(hours=3)  # una velada o una carrera puede empezar tarde


def _otra_cosa(p: dict, guia: Guia, canal: str, t: datetime) -> bool:
    """¿El canal, a la hora del evento, emite sin duda OTRA cosa?

    - otro partido en directo del mismo deporte que no nombra a ninguno de los dos; o
    - otro deporte, y en las 3 h siguientes el canal no emite nada de este deporte
      ni nada genérico (así una velada que empieza tarde no se descarta).
    Un programa que no es deporte (telediario, película) NO descarta: las EPG de las
    generalistas llegan tarde a los partidos añadidos (La 1 y el Zaragoza-Barça).
    """
    prog = guia.en(canal, t + timedelta(minutes=5))
    if prog is None or _generico(prog) or _es_el_evento(p, prog):
        return False
    if p.get("visitante") and (nombra(prog.titulo, p["local"]) or nombra(prog.titulo, p["visitante"])):
        return False  # nombra a uno de los dos: dudoso, no se descarta
    dep = _cat_deporte(prog.categoria)
    if (prog.directo and dep == p["deporte"] and p.get("visitante") and p["deporte"] != "combate"
            and _PAREJA.search(prog.titulo)):
        return True
    luego = [x for x in guia.por_canal.get(canal, ()) if x.fin > t and x.inicio < t + ESPERA_DESCARTE]
    if any(_generico(x) or _es_el_evento(p, x)
           or (_cat_deporte(x.categoria) in (p["deporte"], None) and "deport" in _base(x.categoria))
           for x in luego):
        return False
    return dep is not None and dep != p["deporte"]


def canal_de_fuente(guia: Guia, nombre: str) -> str | None:
    """Canal de la EPG que corresponde a un nombre de la fuente; None si es un servicio
    o no se reconoce."""
    k = _clave_canal(nombre)
    if not k or k in SERVICIOS:
        return None
    return guia.claves.get(k)


def _ultimo_domingo(anio: int, mes: int) -> datetime:
    d = datetime(anio, mes, 31, 1, tzinfo=timezone.utc)
    return d - timedelta(days=(d.weekday() + 1) % 7)


def dia_madrid(t: datetime) -> tuple[datetime, datetime]:
    """[inicio, fin) en UTC del día natural de Madrid que contiene `t`."""
    verano = _ultimo_domingo(t.year, 3) <= t < _ultimo_domingo(t.year, 10)
    off = timedelta(hours=2 if verano else 1)
    ini = (t + off).replace(hour=0, minute=0, second=0, microsecond=0) - off
    return ini, ini + timedelta(days=1)


SIMULCAST = timedelta(minutes=30)  # mismos partidos en varios canales arrancan casi a la vez


def _otra_hora(p: dict, guia: Guia, t: datetime) -> tuple[list[str], datetime] | None:
    """Fuente con la hora mal: programas EN DIRECTO del mismo día de Madrid, fuera de
    ±2 h, que nombran a los dos equipos. Solo si todos arrancan a la misma hora (un
    único candidato, aunque se emita en varios canales)."""
    if not p.get("visitante"):
        return None  # carreras, etapas: demasiado ambiguo para mover la hora
    ini, fin = dia_madrid(t)
    vistos, cands = set(), []
    h = _hora(ini)
    while h < fin:
        for prog in guia.por_hora.get(h, ()):
            if (id(prog) not in vistos and ini <= prog.inicio < fin and prog.directo
                    and abs(prog.inicio - t) > VENTANA and _es_el_evento(p, prog)):
                cands.append(prog)
            vistos.add(id(prog))
        h += timedelta(hours=1)
    if not cands:
        return None
    primero = min(c.inicio for c in cands)
    if any(c.inicio - primero > SIMULCAST for c in cands):
        return None  # dos horas distintas: no se adivina
    canales = list(dict.fromkeys(c.canal for c in sorted(cands, key=lambda c: c.inicio)))
    return canales, primero


def cruzar(p: dict, guia: Guia) -> dict | None:
    """{'canalesExactos': [...], 'canalesDescartados': [...], 'inicioEpg': datetime|None}
    o None si la EPG no permite decir nada (sin hora, fuera de horizonte, rival por
    determinar). `inicioEpg` solo viene cuando la hora de la fuente está claramente
    mal (el partido está en la EPG ese mismo día, a más de 2 h)."""
    if not p.get("horaConfirmada", True):
        return None
    t = datetime.strptime(p.get("inicioFuente") or p["inicio"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    if not guia.cubre(t) or not _sin_tbd(p.get("local")):
        return None
    if p.get("visitante") is not None and not _sin_tbd(p.get("visitante")):
        return None
    exactos: list[str] = []
    for prog in sorted(guia.cerca(t), key=lambda x: (not x.directo, abs(x.inicio - t))):
        if prog.canal not in exactos and _en_hora(prog, t) and _es_el_evento(p, prog):
            exactos.append(prog.canal)
    inicio_epg = None
    if not exactos:
        otra = _otra_hora(p, guia, t)
        if otra:
            exactos, inicio_epg = otra
            t = inicio_epg + timedelta(minutes=10)  # los descartes, a la hora buena
    descartados: list[str] = []
    for nombre in p.get("canales", []):
        canal = canal_de_fuente(guia, nombre)
        if canal and canal not in exactos and nombre not in descartados:
            if _otra_cosa(p, guia, canal, t):
                descartados.append(nombre)
    return {"canalesExactos": exactos, "canalesDescartados": descartados, "inicioEpg": inicio_epg}


_CAMPOS_EPG = ("canalesExactos", "canalesDescartados", "inicioFuente", "horaCorregida")


def aplicar(partidos: list[dict], guia: Guia) -> dict:
    """Escribe los campos nuevos en cada partido (justo detrás de `canales`).
    Si la EPG no cubre el evento, se conservan los valores que ya tuviera.

    Devuelve contadores con su alcance: `cubiertos` = eventos con hora confirmada
    dentro del horizonte de la EPG (el resto no se mira); `sinCanalConcreto` = de
    esos, los que la fuente solo daba con servicios (DAZN, Movistar+...), canales
    que la EPG no tiene, o nada."""
    est = {"cubiertos": 0, "conExacto": 0, "conDescartado": 0, "porDeporte": defaultdict(lambda: [0, 0]),
           "sinCanalConcreto": 0, "sinCanalConcretoResuelto": 0, "horaCorregida": 0}
    for i, p in enumerate(partidos):
        r = cruzar(p, guia)
        if r is None:
            continue
        est["cubiertos"] += 1
        d = est["porDeporte"][p["deporte"]]
        d[0] += 1
        sin_concreto = all(canal_de_fuente(guia, c) is None for c in p["canales"])
        est["sinCanalConcreto"] += sin_concreto
        nuevo = {k: v for k, v in p.items() if k not in _CAMPOS_EPG}
        if p.get("inicioFuente"):
            nuevo["inicio"] = p["inicioFuente"]  # se parte siempre de la hora de la fuente
        orden: dict = {}
        for k, v in nuevo.items():
            if k == "inicio" and r["inicioEpg"]:
                orden["inicio"] = r["inicioEpg"].strftime("%Y-%m-%dT%H:%M:%SZ")
                orden["inicioFuente"] = v
                orden["horaCorregida"] = True
                est["horaCorregida"] += 1
                continue
            orden[k] = v
            if k == "canales":
                if r["canalesExactos"]:
                    orden["canalesExactos"] = r["canalesExactos"]
                if r["canalesDescartados"]:
                    orden["canalesDescartados"] = r["canalesDescartados"]
        partidos[i] = orden
        if r["canalesExactos"]:
            est["conExacto"] += 1
            d[1] += 1
            est["sinCanalConcretoResuelto"] += sin_concreto
        est["conDescartado"] += bool(r["canalesDescartados"])
    est["porDeporte"] = {k: {"cubiertos": v[0], "conExacto": v[1]} for k, v in est["porDeporte"].items()}
    return est

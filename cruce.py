"""Cruce partido <-> guía: alias de equipos y tolerancia de hora.

También sirve al cruce con la EPG (`epg.py`): `nombra(titulo, nombre)` dice si
el título de un programa nombra a un equipo o deportista, con tolerancia de
acentos, prefijos (FC, CD...), iniciales («C. Oliveira») y alias por idioma.
"""
from __future__ import annotations

import re
import unicodedata
from functools import lru_cache
from datetime import datetime, timedelta

ALIAS = {  # forma normalizada -> forma canónica (ampliable)
    "atletico de madrid": "atletico", "atl madrid": "atletico", "at madrid": "atletico",
    "atletico madrid": "atletico", "fc barcelona": "barcelona", "barca": "barcelona",
    "athletic club": "athletic", "athletic bilbao": "athletic", "real betis": "betis",
    "real betis balompie": "betis", "rc celta": "celta", "celta de vigo": "celta",
    "rayo vallecano": "rayo", "ud las palmas": "las palmas",
    "manchester city": "man city", "manchester united": "man united",
    "paris saint germain": "psg", "bayern munich": "bayern",
    "bayern de munich": "bayern", "internazionale": "inter", "inter de milan": "inter",
    # nombres en otros idiomas que usan las EPG (TV3 en catalán, Movistar en castellano)
    "real zaragoza": "zaragoza", "saragossa": "zaragoza",
    "gent": "gante", "kaa gent": "gante",
    "crvena zvezda": "estrella roja", "fk crvena zvezda": "estrella roja",
    "kobenhavn": "copenhague", "fc kobenhavn": "copenhague", "copenhagen": "copenhague",
    "as monaco": "monaco", "deportivo la coruna": "deportivo", "rc deportivo": "deportivo",
    "tottenham hotspur": "tottenham", "brighton hove albion": "brighton",
    "wolverhampton wanderers": "wolverhampton", "wolves": "wolverhampton",
    "newcastle united": "newcastle", "west ham united": "west ham",
    "manchester utd": "man united", "man utd": "man united",
    "racing santander": "racing", "real racing club": "racing", "racing de santander": "racing",
    "sporting gijon": "real sporting", "sporting de gijon": "real sporting",
    "real sporting de gijon": "real sporting",
    "al nassr": "al nasr", "al nasser": "al nasr", "al nassr fc": "al nasr",
}
_PREF = re.compile(r"^(?:fc|cf|cd|ud|sd|rc|rcd|club|ca|ad|sc)\s+|\s+(?:fc|cf|cd|ud|sd)$")
# letras que NFD no descompone
_TRANSLIT = str.maketrans({"ø": "o", "Ø": "o", "æ": "ae", "Æ": "ae", "ß": "ss", "ł": "l",
                           "Ł": "l", "đ": "d", "Đ": "d", "ı": "i", "œ": "oe"})
# palabras que no identifican a un equipo por sí solas
_GENERICAS = set("""real club city united sporting deportivo athletic atletico racing union
futbol football balompie sociedad de del la las los el sad cf fc ud cd sd ce ac afc sc fk sk
as rc rcd ca ad cp sv vfb vfl tsg bsc fsv ssc us asd calcio town county rovers wanderers
albion manchester madrid milan inter basket baloncesto bc cb movistar femenino femenina
women ladies b ii sub reserves""".split())


@lru_cache(maxsize=65536)
def _base(texto: str) -> str:
    s = unicodedata.normalize("NFD", (texto or "").translate(_TRANSLIT))
    s = "".join(c for c in s if unicodedata.category(c) != "Mn").lower()
    s = re.sub(r"[^a-z0-9 ]", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def normalizar(nombre: str) -> str:
    s = _base(nombre)
    s = ALIAS.get(s, s)
    return ALIAS.get(_PREF.sub("", s), _PREF.sub("", s))


def mismo_equipo(a: str, b: str) -> bool:
    x, y = normalizar(a), normalizar(b)
    return bool(x and y and (x == y or (len(x) > 4 and len(y) > 4 and (x in y or y in x))))


@lru_cache(maxsize=8192)
def variantes(nombre: str) -> frozenset[str]:
    """Formas con que una EPG puede escribir un equipo o deportista."""
    s = re.sub(r"^(?:[a-z] )+", "", _base(nombre))  # «c oliveira» -> «oliveira»
    s = re.sub(r"\s+(?:femenino|femenina|feminas|fem|women|ladies|w)$", "", s)  # la EPG dice «Liga F»
    if not s:
        return frozenset()
    sin = _PREF.sub("", s)
    canon = ALIAS.get(sin, ALIAS.get(s, sin))
    # «Real Madrid Baloncesto», «Valencia Basket»: la EPG a menudo omite la sección
    seccion = re.sub(r"\s+(?:baloncesto|basket|basquet|bc|cb|bm|balonmano|handbol)$", "", sin)
    v = {s, sin, canon, seccion} | {k for k, c in ALIAS.items() if c == canon}
    v |= {t for t in s.split() if len(t) >= 4 and t not in _GENERICAS and not t.isdigit()}
    return frozenset(x for x in v if x and (x == canon or x not in _GENERICAS))


def nombra(titulo: str, nombre: str) -> bool:
    """¿El título (cualquier texto) nombra a este equipo/deportista como palabra entera?"""
    t = f" {_base(titulo)} "
    for v in variantes(nombre):
        if f" {v} " in t:
            return True
        # palabra suelta larga: tolera la terminación en castellano (Augsburg/Augsburgo)
        if " " not in v and len(v) >= 6 and re.search(rf" {re.escape(v)}[a-z]{{1,2}} ", t):
            return True
    return False


def buscar(partidos: list[dict], local: str, visitante: str, inicio_utc: datetime,
           tolerancia_min: int = 30) -> dict | None:
    """Mejor partido de la guía para un partido de otro calendario (p. ej. ESPN)."""
    mejor, dist = None, None
    for p in partidos:
        if not p.get("visitante"):
            continue
        t = datetime.strptime(p["inicio"], "%Y-%m-%dT%H:%M:%SZ")
        d = abs(t - inicio_utc.replace(tzinfo=None))
        if (d <= timedelta(minutes=tolerancia_min) and mismo_equipo(p["local"], local)
                and mismo_equipo(p["visitante"], visitante) and (dist is None or d < dist)):
            mejor, dist = p, d
    return mejor

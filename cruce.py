"""Cruce partido <-> guía: alias de equipos y tolerancia de hora."""
from __future__ import annotations

import re
import unicodedata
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
}
_PREF = re.compile(r"^(?:fc|cf|cd|ud|sd|rc|rcd|club|ca|ad|sc)\s+|\s+(?:fc|cf|cd|ud|sd)$")


def normalizar(nombre: str) -> str:
    s = unicodedata.normalize("NFD", nombre or "")
    s = "".join(c for c in s if unicodedata.category(c) != "Mn").lower()
    s = re.sub(r"[^a-z0-9 ]", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    s = ALIAS.get(s, s)
    return ALIAS.get(_PREF.sub("", s), _PREF.sub("", s))


def mismo_equipo(a: str, b: str) -> bool:
    x, y = normalizar(a), normalizar(b)
    return bool(x and y and (x == y or (len(x) > 4 and len(y) > 4 and (x in y or y in x))))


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

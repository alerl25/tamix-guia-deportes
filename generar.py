#!/usr/bin/env python3
"""Genera guia.json: partidos y canales de España, leídos de futbolenlatv.es.

Solo biblioteca estándar. Respeta robots.txt (comprueba cada URL), espacia las
peticiones, se identifica con un User-Agent claro y cachea en disco.

Después cruza cada evento con la EPG de canales de España (`epg.py`) para dar el
canal exacto (`canalesExactos`) y los canales que la fuente nombró pero a esa hora
emiten otra cosa (`canalesDescartados`).
"""
from __future__ import annotations

import hashlib
import html
import json
import re
import sys
import time
import urllib.request
import urllib.robotparser
from datetime import datetime, timedelta, timezone
from pathlib import Path

import epg

BASE = "https://www.futbolenlatv.es"
USER_AGENT = "tamix-guia-deportes/0.1 (uso personal sin animo de lucro; generador estatico diario)"
DELAY_S = 4.0           # pausa entre peticiones
CACHE_TTL_S = 3 * 3600  # una página no se vuelve a pedir antes de 3 h
VERSION = 1
AQUI = Path(__file__).parent

# (ruta, deporte). El fútbol va primero; el resto es de segunda prioridad.
FUENTES: list[tuple[str, str]] = [
    ("/", "futbol"),
    ("/competicion/la-liga", "futbol"),
    ("/competicion/segunda-division-espana", "futbol"),
    ("/competicion/copa-del-rey", "futbol"),
    ("/competicion/liga-campeones", "futbol"),
    ("/competicion/europa-league", "futbol"),
    ("/competicion/uefa-europa-conference-league", "futbol"),
    ("/competicion/supercopa-espana", "futbol"),
    ("/competicion/uefa-nations-league", "futbol"),
    ("/deporte/baloncesto", "baloncesto"),
    ("/deporte/tenis", "tenis"),
    ("/deporte/motociclismo", "motociclismo"),
    ("/deporte/automovilismo", "automovilismo"),
    ("/deporte/ciclismo", "ciclismo"),
    ("/deporte/balonmano", "balonmano"),
    ("/deporte/mma", "combate"),
    ("/deporte/boxeo", "combate"),
]

# ---------------------------------------------------------------- fechas


def _ultimo_domingo(anio: int, mes: int) -> datetime:
    d = datetime(anio, mes, 31, 1, tzinfo=timezone.utc)
    return d - timedelta(days=(d.weekday() + 1) % 7)


def madrid_a_utc(local: datetime) -> datetime:
    """Hora de pared de Madrid (sin tz) a UTC, con el horario de verano de la UE."""
    for off in (2, 1):
        utc = (local - timedelta(hours=off)).replace(tzinfo=timezone.utc)
        verano = _ultimo_domingo(utc.year, 3) <= utc < _ultimo_domingo(utc.year, 10)
        if (off == 2) == verano:
            return utc
    return (local - timedelta(hours=1)).replace(tzinfo=timezone.utc)


# ---------------------------------------------------------------- red


class Cliente:
    def __init__(self, cache: Path = AQUI / "cache", espera: float = DELAY_S):
        self.cache, self.espera, self._ultima = cache, espera, 0.0
        self.cache.mkdir(exist_ok=True)
        self.robots = urllib.robotparser.RobotFileParser()
        self.robots.parse(self._get(BASE + "/robots.txt").splitlines())

    def _get(self, url: str) -> str:
        pausa = self.espera - (time.time() - self._ultima)
        if pausa > 0:
            time.sleep(pausa)
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "text/html"})
        with urllib.request.urlopen(req, timeout=30) as r:
            cuerpo = r.read().decode("utf-8", "replace")
        self._ultima = time.time()
        return cuerpo

    def pagina(self, ruta: str) -> str | None:
        url = BASE + ruta
        if not self.robots.can_fetch(USER_AGENT, url):
            print(f"robots.txt veta {ruta}: se omite", file=sys.stderr)
            return None
        f = self.cache / (hashlib.sha1(ruta.encode()).hexdigest()[:12] + ".html")
        if f.exists() and time.time() - f.stat().st_mtime < CACHE_TTL_S:
            return f.read_text("utf-8")
        try:
            texto = self._get(url)
        except Exception as e:  # una página caída no tumba el resto
            print(f"fallo en {ruta}: {e}", file=sys.stderr)
            return None
        f.write_text(texto, "utf-8")
        return texto


# ---------------------------------------------------------------- parseo

_RUIDO = re.compile(
    r"\s*\((?:M\d+[^)]*|\d+ y \d+|\d{2,3})\)|\s*\((?:Ver en directo|Acceder)\)|:\s*VER PARTIDO", re.I)
_SIN_CANAL = re.compile(r"^\*?\s*sin tv|por confirmar", re.I)


def limpiar_canal(nombre: str) -> str:
    return re.sub(r"\s+", " ", _RUIDO.sub("", html.unescape(nombre))).strip()


def _texto(s: str) -> str:
    return html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", s))).strip()


def parsear(pagina: str, deporte: str, generado: str, ruta: str = "") -> list[dict]:
    """Extrae los partidos de una página de listado (portada, competición o deporte)."""
    fuera: list[dict] = []
    dia: datetime | None = None
    h1 = re.search(r"<h1[^>]*>\s*([^<]*?)\s+hoy en TV\s*-\s*F[^<]*", pagina)
    comp_pagina = html.unescape(h1[1]) if h1 and ruta.startswith("/competicion/") else ""
    for fila in re.findall(r"<tr[^>]*>[\s\S]*?</tr>", pagina):
        cab = re.search(r"cabeceraTabla[\s\S]*?(\d{2})/(\d{2})/(\d{4})", fila)
        if cab:
            dia = datetime(int(cab[3]), int(cab[2]), int(cab[1]))
            continue
        if re.search(r'class="cabeceraComp[a-z]+ion', fila):
            # la portada agrupa por competición con una fila de cabecera; unas llevan
            # enlace y otras solo el escudo con title y el texto suelto (Premier, Bundesliga...)
            sec = (re.search(r"<a[^>]*>([^<]+)</a>", fila) or re.search(r'<img[^>]*title="([^"]+)"', fila))
            comp_pagina = _texto(sec[1]) if sec else _texto(fila)
            continue
        if 'class="canales"' not in fila:
            continue
        comp = re.search(r'<label title="([^"]*)"', fila) or re.search(
            r'ajusteDoslineas"[^>]*title="([^"]*)"', fila)
        loc = re.search(r'class="local"[\s\S]*?<span title="([^"]*)"', fila)
        vis = re.search(r'class="visitante"[\s\S]*?<span title="([^"]*)"', fila)
        if loc and vis:
            local, visitante = html.unescape(loc[1]).strip(), html.unescape(vis[1]).strip()
        else:  # evento único: carrera, etapa, torneo
            ev = re.search(r'class="eventoUnico">([\s\S]*?)</span>', fila)
            if not ev:
                continue
            local, visitante = _texto(re.sub(r"<br\s*/?>", " · ", ev[1])), None
        inicio, confirmada = None, True
        sd = re.search(r'itemprop="startDate" content="([^"]+)"', fila)
        if sd:  # la microdata de la portada viene en UTC
            inicio = datetime.fromisoformat(sd[1]).replace(tzinfo=timezone.utc)
        elif dia:
            h = re.search(r'class="hora\s*">\s*(\d{1,2}):(\d{2})', fila)
            confirmada = bool(h)
            hh, mm = (int(h[1]), int(h[2])) if h else (0, 0)
            inicio = madrid_a_utc(dia.replace(hour=hh, minute=mm))
        if not inicio:
            continue
        canales: list[str] = []
        for n in re.findall(r'<li[^>]*title="([^"]*)"', fila):
            c = limpiar_canal(n)
            if c and not _SIN_CANAL.search(c) and c not in canales:
                canales.append(c)
        fuera.append({
            "deporte": deporte,
            "competicion": html.unescape(comp[1]).strip() if comp else comp_pagina,
            "local": local, "visitante": visitante,
            "inicio": inicio.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "horaConfirmada": confirmada,
            "canales": canales,
            "fuente": "futbolenlatv.es", "generadoEn": generado,
        })
    return fuera


# ---------------------------------------------------------------- unión


def clave(p: dict) -> str:
    """Identidad de un partido; en eventos únicos (carrera, etapa) cuenta la competición."""
    n = lambda s: re.sub(r"[^a-z0-9]", "", (s or "").lower())
    comp = "" if p["visitante"] else n(p["competicion"])
    inicio = p.get("inicioFuente") or p["inicio"]  # una hora corregida por la EPG no cambia la identidad
    return f"{p['deporte']}|{comp}|{n(p['local'])}|{n(p['visitante'])}|{inicio[:13]}"


def unir(previo: list[dict], nuevo: list[dict], ahora: datetime, retener_h: int = 12) -> list[dict]:
    """Acumula: lo nuevo manda, pero no se pierden canales ya conocidos ni los
    partidos recientes que la página ya no lista."""
    por = {clave(p): p for p in previo}
    for p in nuevo:
        viejo = por.get(clave(p))
        if viejo and not p["canales"] and viejo["canales"]:
            p = {**p, "canales": viejo["canales"]}
        if viejo:  # el canal exacto ya hallado se conserva si la EPG deja de cubrir el día
            for k in ("canalesExactos", "canalesDescartados"):
                if k in viejo and k not in p:
                    p = {**p, k: viejo[k]}
            if viejo.get("horaCorregida") and viejo.get("inicioFuente") == p["inicio"]:
                p = {**p, "inicio": viejo["inicio"], "inicioFuente": viejo["inicioFuente"],
                     "horaCorregida": True}
        por[clave(p)] = p
    corte = (ahora - timedelta(hours=retener_h)).strftime("%Y-%m-%dT%H:%M:%SZ")
    return sorted((p for p in por.values() if p["inicio"] >= corte),
                  key=lambda p: (p["inicio"], p["deporte"], p["local"]))


def corregir_competicion(partidos: list[dict], de_competicion: list[dict]) -> int:
    """La página de una competición manda sobre la etiqueta de la portada: si los
    mismos dos equipos juegan ese día en una página de competición, se toma su
    nombre (la portada llegó a etiquetar 200 partidos como «UEFA Youth League»)."""
    n = lambda s: re.sub(r"[^a-z0-9]", "", (s or "").lower())
    idx = {(p["deporte"], n(p["local"]), n(p["visitante"]), p["inicio"][:10]): p["competicion"]
           for p in de_competicion if p["competicion"]}
    cambios = 0
    for p in partidos:  # también eventos únicos (sorteos): si no, quedan duplicados con otra etiqueta
        dia = (p.get("inicioFuente") or p["inicio"])[:10]
        comp = idx.get((p["deporte"], n(p["local"]), n(p["visitante"]), dia))
        if comp and comp != p["competicion"]:
            p["competicion"] = comp
            cambios += 1
    return cambios


def generar(destino: Path = AQUI / "guia.json", fuentes=FUENTES) -> dict:
    ahora = datetime.now(timezone.utc)
    marca = ahora.strftime("%Y-%m-%dT%H:%M:%SZ")
    cli = Cliente()
    nuevo: list[dict] = []
    de_competicion: list[dict] = []
    for ruta, deporte in fuentes:
        pag = cli.pagina(ruta)
        if pag:
            n = parsear(pag, deporte, marca, ruta)
            print(f"{ruta}: {len(n)} partidos", file=sys.stderr)
            nuevo += n
            if ruta.startswith("/competicion/"):
                de_competicion += n
    previo: list[dict] = []
    if destino.exists():
        try:
            previo = json.loads(destino.read_text("utf-8")).get("partidos", [])
        except ValueError:
            pass
    if not nuevo:
        raise SystemExit("ninguna fuente respondió: no se toca guia.json")
    corregidas = corregir_competicion(previo + nuevo, de_competicion)
    if corregidas:
        print(f"competición corregida en {corregidas} filas", file=sys.stderr)
    doc = {"version": VERSION, "generadoEn": marca, "fuente": "futbolenlatv.es",
           "partidos": unir(previo, nuevo, ahora)}
    canales_exactos(doc, cli.cache)
    destino.write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n", "utf-8")
    return doc


def canales_exactos(doc: dict, cache: Path) -> None:
    """Cruce con la EPG. Si falla, la guía sale igual (con los exactos ya conocidos)."""
    try:
        datos = epg.descargar(cache)
        if not datos:
            return
        t0 = time.time()
        guia = epg.cargar(datos)
        est = epg.aplicar(doc["partidos"], guia)
        partidos = doc.pop("partidos")  # el bloque de partidos sigue yendo al final
        doc["fuenteCanalesExactos"] = {"nombre": epg.NOMBRE_FUENTE, "url": epg.URL,
                                       "generadaEn": guia.generada}
        doc["partidos"] = partidos
        print(f"EPG ({time.time() - t0:.1f} s): " + json.dumps(est), file=sys.stderr)
    except Exception as e:  # noqa: BLE001 — la EPG es un extra, nunca tumba la guía
        print(f"EPG: cruce omitido ({e!r})", file=sys.stderr)


if __name__ == "__main__":
    d = generar()
    print(f"guia.json: {len(d['partidos'])} partidos", file=sys.stderr)

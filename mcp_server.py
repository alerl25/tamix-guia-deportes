#!/usr/bin/env python3
"""Servidor MCP mínimo (stdio, sin dependencias) sobre guia.json. Solo lee el fichero.

Herramientas: partidos_hoy(deporte?, fecha?) y canales_de_partido(equipo, fecha?).
Registro:  claude mcp add tamix-guia -- python D:\\Proyectos\\tamix-guia-deportes\\mcp_server.py
Utilidad para Alejandro/Claude; la app NO lo usa (lee guia.json por HTTP).
"""
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from cruce import mismo_equipo  # noqa: E402
from generar import madrid_a_utc  # noqa: E402

GUIA = Path(__file__).parent / "guia.json"


def cargar() -> list[dict]:
    return json.loads(GUIA.read_text("utf-8"))["partidos"]


def dia_madrid(p: dict) -> str:
    t = datetime.strptime(p["inicio"], "%Y-%m-%dT%H:%M:%SZ")
    for h in (2, 1):  # inverso de madrid_a_utc
        loc = t.replace(tzinfo=None) + __import__("datetime").timedelta(hours=h)
        if madrid_a_utc(loc) == t.replace(tzinfo=timezone.utc):
            return loc.strftime("%Y-%m-%d")
    return p["inicio"][:10]


def fmt(p: dict) -> str:
    rival = f" - {p['visitante']}" if p["visitante"] else ""
    return f"{p['inicio']} [{p['deporte']}/{p['competicion']}] {p['local']}{rival}: " + (
        ", ".join(p["canales"]) or "sin canal confirmado")


def partidos_hoy(deporte: str = "", fecha: str = "") -> str:
    fecha = fecha or datetime.now().strftime("%Y-%m-%d")
    r = [fmt(p) for p in cargar() if dia_madrid(p) == fecha and (not deporte or p["deporte"] == deporte)]
    return "\n".join(r) or f"Sin partidos en guia.json para {fecha}."


def canales_de_partido(equipo: str, fecha: str = "") -> str:
    r = [fmt(p) for p in cargar()
         if (not fecha or dia_madrid(p) == fecha)
         and (mismo_equipo(p["local"], equipo) or mismo_equipo(p["visitante"] or "", equipo))]
    return "\n".join(r[:20]) or f"Nada para «{equipo}» en guia.json."


HERRAMIENTAS = {
    "partidos_hoy": (partidos_hoy, "Partidos y canales de España de un día (por defecto hoy).",
                     {"deporte": {"type": "string"}, "fecha": {"type": "string", "description": "AAAA-MM-DD, hora de Madrid"}}, []),
    "canales_de_partido": (canales_de_partido, "Canales de España de los partidos de un equipo.",
                           {"equipo": {"type": "string"}, "fecha": {"type": "string"}}, ["equipo"]),
}


def responder(msg: dict) -> dict | None:
    m, i = msg.get("method"), msg.get("id")
    if i is None:
        return None  # notificación
    if m == "initialize":
        res = {"protocolVersion": "2024-11-05", "capabilities": {"tools": {}},
               "serverInfo": {"name": "tamix-guia", "version": "0.1.0"}}
    elif m == "tools/list":
        res = {"tools": [{"name": n, "description": d,
                          "inputSchema": {"type": "object", "properties": pr, "required": rq}}
                         for n, (_, d, pr, rq) in HERRAMIENTAS.items()]}
    elif m == "tools/call":
        p = msg["params"]
        try:
            txt, err = HERRAMIENTAS[p["name"]][0](**p.get("arguments", {})), False
        except Exception as e:
            txt, err = f"Error: {e}", True
        res = {"content": [{"type": "text", "text": txt}], "isError": err}
    else:
        return {"jsonrpc": "2.0", "id": i, "error": {"code": -32601, "message": "método no soportado"}}
    return {"jsonrpc": "2.0", "id": i, "result": res}


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    for linea in sys.stdin:
        if linea.strip():
            r = responder(json.loads(linea))
            if r:
                print(json.dumps(r, ensure_ascii=False), flush=True)

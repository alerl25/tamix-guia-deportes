import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

AQUI = Path(__file__).parent
sys.path.insert(0, str(AQUI.parent))

import cruce  # noqa: E402
import generar  # noqa: E402

HTML = "<h1>La Liga EA Sports hoy en TV - Fútbol hoy</h1>" + (AQUI / "fixtures" / "muestra.html").read_text("utf-8")
PARTIDOS = generar.parsear(HTML, "futbol", "2026-12-01T00:00:00Z", "/competicion/la-liga")


class Parseo(unittest.TestCase):
    def test_cuatro_filas(self):
        self.assertEqual(len(PARTIDOS), 4)

    def test_futbol_utc_y_canales_sin_enlace(self):
        p = PARTIDOS[0]
        self.assertEqual((p["local"], p["visitante"]), ("Real Sociedad", "Real Madrid"))
        self.assertEqual(p["inicio"], "2026-12-02T18:00:00Z")  # 19:00 en Madrid
        self.assertIn("M+ LALIGA", p["canales"])       # canal sin enlace: el parche viejo lo perdía
        self.assertNotIn("M+ LALIGA (M54 O110)", p["canales"])
        self.assertEqual(p["competicion"], "La Liga EA Sports")

    def test_copa(self):
        self.assertEqual(PARTIDOS[1]["canales"], ["M+ LALIGA", "LaLiga TV Bar"])

    def test_baloncesto_fecha_de_cabecera_en_madrid(self):
        p = PARTIDOS[2]
        self.assertEqual(p["inicio"], "2026-12-02T00:00:00Z")  # 01:00 CET
        self.assertEqual(p["canales"], ["NBA League Pass"])

    def test_evento_unico_hora_por_determinar(self):
        p = PARTIDOS[3]
        self.assertIsNone(p["visitante"])
        self.assertFalse(p["horaConfirmada"])
        self.assertIn("Carrera", p["local"])


class Competicion(unittest.TestCase):
    PORTADA = generar.parsear((AQUI / "fixtures" / "portada_cabeceras.html").read_text("utf-8"),
                              "futbol", "2026-12-11T00:00:00Z", "/")

    def test_cabecera_sin_enlace(self):
        # tras «UEFA Youth League» (con enlace) viene «Premier League» solo con escudo y texto:
        # antes se quedaba pegada la etiqueta anterior
        ars = next(p for p in self.PORTADA if p["local"] == "Arsenal")
        self.assertEqual(ars["competicion"], "Premier League")
        self.assertEqual(self.PORTADA[0]["competicion"], "UEFA Youth League")

    def test_la_pagina_de_competicion_manda(self):
        portada = [{**PARTIDOS[0], "competicion": "UEFA Youth League"}]
        n = generar.corregir_competicion(portada, [PARTIDOS[0]])
        self.assertEqual((n, portada[0]["competicion"]), (1, "La Liga EA Sports"))
        otro_dia = [{**PARTIDOS[0], "competicion": "X", "inicio": "2026-12-20T18:00:00Z"}]
        self.assertEqual(generar.corregir_competicion(otro_dia, [PARTIDOS[0]]), 0)


class Fechas(unittest.TestCase):
    def test_horario(self):
        self.assertEqual(generar.madrid_a_utc(datetime(2026, 12, 1, 21)).hour, 20)
        self.assertEqual(generar.madrid_a_utc(datetime(2027, 7, 1, 21)).hour, 19)
        self.assertEqual(generar.madrid_a_utc(datetime(2027, 3, 28, 12)).hour, 10)  # ya verano
        self.assertEqual(generar.madrid_a_utc(datetime(2027, 3, 27, 12)).hour, 11)

    def test_limpiar_canal(self):
        f = generar.limpiar_canal
        self.assertEqual(f("DAZN (Ver en directo)"), "DAZN")
        self.assertEqual(f("M+ Vamos 2 (51)"), "M+ Vamos 2")
        self.assertEqual(f("LALIGA TV Hypermotion (M56 O120): VER PARTIDO"), "LALIGA TV Hypermotion")


class Union(unittest.TestCase):
    def test_conserva_canales_y_poda(self):
        ahora = datetime(2026, 12, 2, 12, tzinfo=timezone.utc)
        viejo = [dict(PARTIDOS[0]), {**PARTIDOS[1], "inicio": "2026-11-30T20:00:00Z"}]
        nuevo = [{**PARTIDOS[0], "canales": []}]
        r = generar.unir(viejo, nuevo, ahora)
        self.assertEqual(len(r), 1)
        self.assertIn("M+ LALIGA", r[0]["canales"])


class Cruce(unittest.TestCase):
    def test_alias(self):
        self.assertTrue(cruce.mismo_equipo("Atlético de Madrid", "At. Madrid") or
                        cruce.mismo_equipo("Atlético de Madrid", "Atlético Madrid"))
        self.assertTrue(cruce.mismo_equipo("Athletic Club", "Athletic Bilbao"))
        self.assertTrue(cruce.mismo_equipo("FC Barcelona", "Barcelona"))
        self.assertTrue(cruce.mismo_equipo("Cádiz CF", "Cadiz"))
        self.assertFalse(cruce.mismo_equipo("Real Madrid", "Real Sociedad"))

    def test_tolerancia_de_hora(self):
        ini = datetime(2026, 12, 2, 18, 15)  # ESPN 15 min tarde
        self.assertIsNotNone(cruce.buscar(PARTIDOS, "Real Sociedad", "Real Madrid", ini))
        self.assertIsNone(cruce.buscar(PARTIDOS, "Real Sociedad", "Real Madrid", datetime(2026, 12, 2, 20, 0)))
        self.assertIsNone(cruce.buscar(PARTIDOS, "Real Madrid", "Real Sociedad", ini))


if __name__ == "__main__":
    unittest.main()

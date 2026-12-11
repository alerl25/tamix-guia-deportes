"""Cruce con la EPG: canal exacto y descartes.

Muestras reales (11-dic-2026): `fixtures/epg_muestra.xml` es un extracto de la EPG
dobleM y `fixtures/eventos_muestra.json` son filas de la guía de futbolenlatv.es.
Los únicos datos inventados están marcados como SINTÉTICO.
"""
import json
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

AQUI = Path(__file__).parent
sys.path.insert(0, str(AQUI.parent))

import cruce  # noqa: E402
import epg  # noqa: E402
import generar  # noqa: E402

GUIA = epg.cargar((AQUI / "fixtures" / "epg_muestra.xml").read_bytes())
EVENTOS = {(p["local"], p["visitante"]): p
           for p in json.loads((AQUI / "fixtures" / "eventos_muestra.json").read_text("utf-8"))}


def cruzar(p):
    return epg.cruzar(p, GUIA)


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # el extracto tiene pocos programas por hora: se rebaja el umbral de cobertura
        cls._min, epg.MIN_PROGRAMAS_HORA = epg.MIN_PROGRAMAS_HORA, 1

    @classmethod
    def tearDownClass(cls):
        epg.MIN_PROGRAMAS_HORA = cls._min


class Carga(Base):
    def test_solo_canales_de_espana_y_nombre_visible(self):
        self.assertIn("Eurosport 2", GUIA.por_canal)
        self.assertIn("M+ Liga de Campeones 4", GUIA.por_canal)
        self.assertNotIn("Eurosport 1 HD", GUIA.por_canal)      # nombre visible, no el id
        self.assertFalse([c for c in GUIA.por_canal if "DAZN" in c and "|" in c])  # DAZN Alemania fuera
        self.assertNotIn("DAZN LALIGA EA SPORTS", GUIA.por_canal)

    def test_desfase_horario(self):
        self.assertEqual(epg._fecha("20261213010000 +0100"), datetime(2026, 12, 13, 0, tzinfo=timezone.utc))
        self.assertEqual(epg._fecha("20270701210000 +0200"), datetime(2027, 7, 1, 19, tzinfo=timezone.utc))


class CanalExacto(Base):
    def test_ufc_solo_hbo_max_va_por_eurosport_2(self):
        r = cruzar(EVENTOS[("C. Oliveira", "D. Lopes")])
        self.assertEqual(r["canalesExactos"], ["Eurosport 2"])
        self.assertEqual(r["canalesDescartados"], [])          # HBO MAX es un servicio

    def test_copa_movistar_generico_a_canal_concreto(self):
        # M+ LaLiga lo repite a las 02:00 (sin DIRECTO): no cuenta
        self.assertEqual(cruzar(EVENTOS[("Zamora", "Real Betis")])["canalesExactos"], ["M+ LaLiga 2"])
        # fútbol en M+ Liga de Campeones N
        self.assertEqual(cruzar(EVENTOS[("CE Europa", "Málaga")])["canalesExactos"],
                         ["M+ Liga de Campeones 2"])

    def test_copa_previa_no_cuenta(self):
        # Movistar Plus emite «DIRECTO Real Ávila - Real Madrid · Previa» a las 20:30 y el
        # partido a las 20:50: solo vale el partido (mismo canal, así que sale una vez)
        r = cruzar(EVENTOS[("Real Ávila", "Real Madrid")])
        self.assertEqual(r["canalesExactos"], ["Movistar Plus"])

    def test_noche_europea_m_liga_de_campeones_4(self):
        self.assertEqual(cruzar(EVENTOS[("Atalanta", "Mjällby AIF")])["canalesExactos"],
                         ["M+ Liga de Campeones 4"])

    def test_titulo_generico_no_descarta(self):
        # la fuente da «M+ Liga de Campeones», que a esa hora solo dice «UEFA Conference League»
        r = cruzar(EVENTOS[("Ajax", "Getafe")])
        self.assertIn("M+ Vamos 2", r["canalesExactos"])
        self.assertIn("LaLiga TV BAR 3", r["canalesExactos"])   # sin DIRECTO pero a su hora
        self.assertEqual(r["canalesDescartados"], [])

    def test_ufc_aunque_la_fuente_de_la_hora_mas_tarde(self):
        # SINTÉTICO: la misma velada con el inicio 1 h más tarde; el bloque en directo de
        # Eurosport 2 (00:00-05:30 UTC) sigue cubriéndolo
        p = {**EVENTOS[("C. Oliveira", "D. Lopes")], "inicio": "2026-12-13T03:00:00Z"}
        self.assertEqual(cruzar(p)["canalesExactos"], ["Eurosport 2"])

    def test_laliga_de_movistar_sin_canal_de_la_app_dazn(self):
        # «DAZN LALIGA EA SPORTS» lista también este partido de Movistar: no es canal de España
        self.assertEqual(cruzar(EVENTOS[("Elche", "Sevilla FC")])["canalesExactos"], ["M+ LaLiga"])

    def test_dazn_premier(self):
        self.assertEqual(cruzar(EVENTOS[("Arsenal", "Bournemouth")])["canalesExactos"], ["DAZN 1"])

    def test_liga_f_no_vale_para_el_masculino(self):
        # SINTÉTICO: partido masculino con los mismos equipos que el Liga F de DAZN 1
        p = {"deporte": "futbol", "competicion": "La Liga EA Sports", "local": "Real Sociedad",
             "visitante": "Atlético de Madrid", "inicio": "2026-12-13T11:00:00Z",
             "horaConfirmada": True, "canales": ["DAZN"]}
        self.assertEqual(cruzar(p)["canalesExactos"], [])
        fem = {**p, "competicion": "Liga F", "local": "Real Sociedad Femenino",
               "visitante": "At. Madrid Femenino"}
        self.assertEqual(cruzar(fem)["canalesExactos"], ["DAZN 1"])

    def test_lf_endesa_es_femenino(self):
        # SINTÉTICO (nombres): M+ Baloncesto emite «Meins Avenida - Azul Marino Mallorca · LF Endesa»
        p = {"deporte": "baloncesto", "competicion": "Liga Endesa", "local": "Avenida",
             "visitante": "Azul Marino Mallorca", "inicio": "2026-12-13T11:00:00Z",
             "horaConfirmada": True, "canales": []}
        self.assertEqual(cruzar(p)["canalesExactos"], [])
        fem = {**p, "competicion": "Liga Femenina Endesa"}
        self.assertEqual(cruzar(fem)["canalesExactos"], ["M+ Baloncesto"])

    def test_otro_deporte_mismos_nombres_no_vale(self):
        # SINTÉTICO: un partido de baloncesto con los nombres del Zamora-Betis de fútbol
        p = {**EVENTOS[("Zamora", "Real Betis")], "deporte": "baloncesto"}
        self.assertEqual(cruzar(p)["canalesExactos"], [])

    def test_sin_hora_o_fuera_de_horizonte_no_dice_nada(self):
        p = EVENTOS[("C. Oliveira", "D. Lopes")]
        self.assertIsNone(cruzar({**p, "horaConfirmada": False}))
        self.assertIsNone(cruzar({**p, "inicio": "2027-02-01T20:00:00Z"}))


class Descartes(Base):
    def test_eurosport_1_con_snooker_frente_a_ufc(self):
        # SINTÉTICO solo en la lista de canales: la fuente real da «HBO MAX»; aquí nombra
        # además Eurosport 1, que a esa hora emite la final de snooker (dato real).
        p = {**EVENTOS[("C. Oliveira", "D. Lopes")], "canales": ["HBO MAX", "Eurosport 1"]}
        r = cruzar(p)
        self.assertEqual(r["canalesExactos"], ["Eurosport 2"])
        self.assertEqual(r["canalesDescartados"], ["Eurosport 1"])

    def test_otro_partido_en_directo_descarta(self):
        # SINTÉTICO: la fuente diría «M+ LaLiga 2» para el Europa-Málaga, pero a esa hora
        # M+ LaLiga 2 emite en directo el Zamora-Betis
        p = {**EVENTOS[("CE Europa", "Málaga")], "canales": ["Movistar+", "M+ LaLiga 2"]}
        self.assertEqual(cruzar(p)["canalesDescartados"], ["M+ LaLiga 2"])

    def test_placeholder_del_canal_no_descarta(self):
        # Teledeporte solo dice «Teledeporte» en bloques de 4 h: no se sabe qué emite
        p = {"deporte": "futbol", "competicion": "Mundial Sub-17", "local": "España",
             "visitante": "Italia", "inicio": "2026-12-13T16:00:00Z", "horaConfirmada": True,
             "canales": ["Teledeporte", "RTVE Play"]}
        self.assertEqual(cruzar(p), {"canalesExactos": [], "canalesDescartados": []})

    def test_servicios_no_son_canales(self):
        for s in ("Movistar+", "Movistar Plus+", "DAZN", "HBO MAX", "Disney+", "RTVE Play"):
            self.assertIsNone(epg.canal_de_fuente(GUIA, s), s)
        self.assertEqual(epg.canal_de_fuente(GUIA, "M+ LALIGA 2"), "M+ LaLiga 2")
        self.assertEqual(epg.canal_de_fuente(GUIA, "DAZN 1 Bar"), None)  # no está en el extracto


class Aplicar(Base):
    def test_campos_nuevos_tras_canales_y_compatibles(self):
        ps = [dict(p) for p in EVENTOS.values()]
        est = epg.aplicar(ps, GUIA)
        self.assertEqual(est["conExacto"], 8)
        ufc = next(p for p in ps if p["local"] == "C. Oliveira")
        claves = list(ufc)
        self.assertEqual(claves[claves.index("canales") + 1], "canalesExactos")
        self.assertNotIn("canalesDescartados", ufc)               # vacío = no se escribe
        self.assertEqual(ufc["canales"], ["HBO MAX"])               # lo de la fuente no se toca

    def test_unir_conserva_exactos_si_la_epg_ya_no_cubre(self):
        viejo = {**EVENTOS[("Zamora", "Real Betis")], "canalesExactos": ["M+ LaLiga 2"]}
        nuevo = {k: v for k, v in viejo.items() if k != "canalesExactos"}
        r = generar.unir([viejo], [nuevo], datetime(2026, 12, 15, 12, tzinfo=timezone.utc))
        self.assertEqual(r[0]["canalesExactos"], ["M+ LaLiga 2"])


class Nombres(unittest.TestCase):
    def test_tolerancia(self):
        n = cruce.nombra
        self.assertTrue(n("DIRECTO Dieciseisavos: Arosa -Atlético T26/27", "At. Madrid"))
        self.assertTrue(n("DIRECTO Dieciseisavos: Saragossa - Barcelona", "Real Zaragoza"))
        self.assertTrue(n("DIRECTO Jornada 6: U. Craiova - Copenhague", "København"))
        self.assertTrue(n("DIRECTO Jornada 6: U. Craiova - Copenhague", "FCU Craiova 1948"))
        self.assertTrue(n("DIRECTO Jornada 6: Gante - Brann", "Gent"))
        self.assertTrue(n("UFC 335: Oliveira vs. Lopes", "C. Oliveira"))
        self.assertTrue(n("Jornada 15: Manchester City - Chelsea", "Manchester City"))
        self.assertFalse(n("Jornada 15: Manchester City - Chelsea", "Manchester United"))
        self.assertFalse(n("Jornada 14: Real Sociedad - Eibar", "Real Madrid"))
        self.assertTrue(n("DIRECTO Jornada 13: Borussia Dortmund- Augsburgo", "Augsburg"))
        self.assertTrue(n("Jornada 15: Crystal Palace - Manchester United", "Manchester Utd."))
        self.assertTrue(n("Jornada 16: Betis - Racing", "Racing Santander"))
        self.assertTrue(n("Jornada 18: Real Madrid - Valencia Basket", "Real Madrid Baloncesto"))


if __name__ == "__main__":
    unittest.main()

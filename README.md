# tamix-guia-deportes

Genera `guia.json`: partidos y **canales de emisión en España**, para que la app Tamix los lea como un JSON estático (sin servidor). Borrador local; nada está publicado.

## Cómo funciona

1. `generar.py` (solo biblioteca estándar) lee páginas de **futbolenlatv.es**: portada (~14 días), páginas de competición (temporada entera) y `/deporte/<x>` (baloncesto, tenis, motociclismo, automovilismo, ciclismo, balonmano, MMA, boxeo).
2. Acumula sobre el `guia.json` anterior (conserva canales ya conocidos y partidos de las últimas 12 h).
3. **Canal exacto** (`epg.py`): baja UNA vez la EPG XMLTV de canales de España (dobleM, ~5,5 MB comprimida, caché 3 h) y, para cada evento con hora confirmada dentro de su horizonte (~7 días), busca el canal cuyo programa a esa hora nombra el evento. Escribe `canalesExactos` y `canalesDescartados` y el nuevo `guia.json`. Si la EPG falla, la guía sale igual (sin campos nuevos, o con los ya conocidos).
4. `.github/workflows/guia.yml` lo ejecuta a diario y cada 3 h y publica en GitHub Pages (CORS abierto).
5. `mcp_server.py` (opcional): servidor MCP local `partidos_hoy` y `canales_de_partido`. Solo para Alejandro/Claude.

Pruebas: `python -m unittest discover -s tests`. Generar: `python generar.py` (tarda ~1,5 min por las pausas; el cruce con la EPG, ~5 s).

## Formato (version 1)

```json
{"version":1,"generadoEn":"2026-12-01T21:00:00Z","fuente":"futbolenlatv.es",
 "partidos":[{"deporte":"futbol","competicion":"La Liga EA Sports","local":"Real Sociedad",
  "visitante":"Real Madrid","inicio":"2026-12-02T18:00:00Z","horaConfirmada":true,
  "canales":["M+ LALIGA","Movistar Plus+"],"fuente":"futbolenlatv.es","generadoEn":"..."}]}
```

### Campos de canal exacto (opcionales, desde dic-2026; `version` sigue en 1)

Ejemplo (la lista `canales` está adaptada: la fuente real da solo «HBO MAX»):

```json
{"local":"C. Oliveira","visitante":"D. Lopes","inicio":"2026-12-13T02:00:00Z",
 "canales":["HBO MAX","Eurosport 1"],"canalesExactos":["Eurosport 2"],"canalesDescartados":["Eurosport 1"]}
```

- `canales`: lo que dice futbolenlatv, sin tocar (a veces solo un servicio: «Movistar+», «DAZN», «HBO MAX»).
- `canalesExactos`: canales de España cuyo programa en la EPG, a la hora del evento, nombra a los **dos** equipos/deportistas (en eventos únicos: el lugar, el mismo deporte y «DIRECTO»), y no es una previa, un resumen, un «Próximo partido» ni una repetición. Nombres tal cual los da la EPG («M+ Liga de Campeones 4», «M+ LaLiga 2», «Eurosport 2», «DAZN 1», «Movistar Plus», «LaLiga TV BAR 3»). Pueden ser varios (simulcast).
- `canalesDescartados`: nombres **de `canales`** que la EPG, a esa hora, muestra con otra cosa concreta: otro partido en directo del mismo deporte, u otro deporte sin nada de este deporte en las 3 h siguientes. Nunca se descarta un servicio (DAZN, Movistar+, HBO MAX...), un título genérico («UEFA Conference League», «Teledeporte», «Programa por determinar») ni una generalista con telediario o serie (sus EPG llegan tarde a los partidos).
- Si un campo no aparece: la EPG no cubre el evento (sin hora confirmada, más de ~7 días, o ya pasado) o no encontró nada. **Ausencia no es «no se emite»**.
- `horaCorregida: true` + `inicioFuente`: la hora de la fuente estaba claramente mal. La EPG da ese mismo día (hora de Madrid), a más de 2 h, un único programa EN DIRECTO que nombra a los dos equipos (puede salir en varios canales a la vez). Entonces `inicio` pasa a la hora de la EPG (es el comienzo de la emisión, unos minutos antes del saque) y `inicioFuente` guarda la original. Si hay dos horas distintas, no se corrige nada. Solo partidos con dos equipos, nunca carreras.
- Cabecera nueva `fuenteCanalesExactos` (`nombre`, `url`, `generadaEn` de la EPG).
- Una vez hallado, `canalesExactos` se conserva en pasadas siguientes aunque la EPG ya no cubra ese día.

`visitante` es `null` en eventos únicos (carrera, etapa); entonces `local` lleva el nombre del evento. `horaConfirmada:false` = la fuente dice «por determinar» (inicio a las 00:00 locales de ese día). `deporte`: futbol, baloncesto, tenis, motociclismo, automovilismo, ciclismo, balonmano, combate. `canales: []` = aún sin cadena confirmada.

## Uso de la fuente y límites (leer)

- **futbolenlatv.es no publica licencia ni API.** Alejandro asume el uso de esta fuente tal cual; **si el sitio lo pide, se retira** (borrar el workflow y la rama `gh-pages`).
- Se respeta `robots.txt` (el generador comprueba cada URL) y se piden ~17 páginas por pasada, con 4 s de pausa, User-Agent claro y caché de 3 h. La portada y `/competicion/*` están permitidas; `/fecha`, `/partido`, `/mes`, `/agenda` y `/baloncesto`, `/tenis`, `/motociclismo`... (raíz) están vetadas y **no se usan**. Se usa `/deporte/<x>`, que robots.txt no veta; es una lectura literal: si el sitio quisiera vetarlo también, quitar esas fuentes de `FUENTES`.
- Su **widget** (`widgets.futbolenlatv.com`) es gratuito y de uso libre para webs, pero solo muestra hoy y mañana y pide el enlace «by www.futbolenlatv.es» (el widget lo trae en el pie). Se descarta como fuente por la cobertura; sirve de respaldo de hoy/mañana. **Atribución recomendada en la app: «Fuente: futbolenlatv.es».**
- Cobertura futura real: el fútbol con canal confirmado es denso ~14 días; más allá, solo lo que ya tiene cadena (jornadas de LaLiga/Segunda/Champions asignadas). Otros deportes llegan a meses vista (MotoGP, F1, ciclismo) o a la temporada (NBA, ACB).
- Horas de `/deporte/*`: hora de Madrid en la página, convertida a UTC con la regla de la UE.
- Competición: en la portada unas cabeceras llevan enlace y otras solo escudo y texto (Premier, Bundesliga...); se leen las dos. Además, si los mismos equipos juegan ese día en una página `/competicion/*`, manda esa etiqueta (antes 200 partidos salían como «UEFA Youth League»).
- Los nombres de canal se limpian («DAZN (Ver en directo)» → «DAZN», sin «(M54 O110)»). Se omiten «Sin TV» y «Canal por confirmar».
- Solo uso personal, sin ánimo de lucro.

### EPG del canal exacto (leer)

- **Fuente: EPG dobleM** — `https://raw.githubusercontent.com/davidmuma/EPG_dobleM/master/guiatv_sincolor.xml.gz` (repo `davidmuma/EPG_dobleM`). XMLTV público pensado para reproductores IPTV; se actualiza 4 veces al día (9, 13, 17, 21 h) con ~7 días de programación de las plataformas españolas (Movistar Plus+ con sus M+ Liga de Campeones 1-13, M+ LaLiga 1-6, DAZN, Eurosport, LaLiga TV, TDT y autonómicas).
- **El repo no publica licencia** (sin licencia = todos los derechos reservados). Se usa igual que futbolenlatv: uso personal, sin ánimo de lucro, solo para **derivar el nombre del canal** (no se republica la EPG) y **si el autor lo pide, se retira** (quitar `canales_exactos()` de `generar.py`). Una descarga por pasada, User-Agent claro, caché de 3 h; si falla, se usa la caché de < 24 h o se sigue sin EPG.
- Se filtran a una **lista cerrada de canales de España** (`_ESPANA` en `epg.py`): la misma EPG trae DAZN Alemania, TNT Sports UK, FOX SPORTS o ESPN de Latinoamérica, que emiten lo mismo y no valen aquí.
- Respaldo documentado, no implementado: **iptv-org/epg** (código Unlicense; sitios `movistarplus.es`, `dazn.com`, `orangetv.orange.es`, `programacion-tv.elpais.com`). No publica guías ya hechas: habría que ejecutar su grabber (Node) contra el endpoint OTT de Movistar canal a canal, más pesado y con un ToS menos claro. Si dobleM desaparece, es el camino.
- Límites conocidos: Movistar mete los partidos en su EPG pocos días antes (los de Copa del 17-dic aún no estaban el 11-dic); la ventana es de ±2 h sobre la hora de futbolenlatv, así que si la fuente trae mal la hora no hay cruce; los eventos únicos (carreras, etapas) solo cruzan por lugar + deporte + DIRECTO.

## Qué debe leer la app (canal exacto)

1. Si hay `canalesExactos`, es la respuesta: buscar esos nombres en la lista IPTV (comparar sin mayúsculas, acentos ni sufijos HD/FHD/4K) y mostrar/sintonizar **ese** canal.
2. `canalesDescartados` es un **veto duro**: esos canales no se ofrecen para ese evento aunque estén en `canales` o casen por nombre.
3. Sin `canalesExactos`: usar `canales` como hasta ahora, quitando los descartados. Un servicio a secas («Movistar+», «DAZN», «HBO MAX») no es un canal: **no adivinar** cuál; mostrar el servicio y, si acaso, «canal por confirmar».
4. Atribución: «Canales: futbolenlatv.es · EPG dobleM».

## Parche para la app

`parche-app.patch` (aplicar con `git apply --ignore-whitespace`; el repo tiene CRLF): lee `guia.json` primero y, si falla o viene vacío, cae a la portada; mantiene la caché de 12 h; arregla también que el parser viejo perdía los canales sin enlace (M+ LaLiga...). Falta poner la URL real de Pages en `GUIA_URL`.

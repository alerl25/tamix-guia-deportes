# tamix-guia-deportes

Genera `guia.json`: partidos y **canales de emisión en España**, para que la app Tamix los lea como un JSON estático (sin servidor). Borrador local; nada está publicado.

## Cómo funciona

1. `generar.py` (solo biblioteca estándar) lee páginas de **futbolenlatv.es**: portada (~14 días), páginas de competición (temporada entera) y `/deporte/<x>` (baloncesto, tenis, motociclismo, automovilismo, ciclismo, balonmano, MMA, boxeo).
2. Acumula sobre el `guia.json` anterior (conserva canales ya conocidos y partidos de las últimas 12 h) y escribe el nuevo.
3. `.github/workflows/guia.yml` lo ejecuta a diario y cada 3 h y publica en GitHub Pages (CORS abierto).
4. `mcp_server.py` (opcional): servidor MCP local `partidos_hoy` y `canales_de_partido`. Solo para Alejandro/Claude.

Pruebas: `python -m unittest discover -s tests`. Generar: `python generar.py` (tarda ~1,5 min por las pausas).

## Formato (version 1)

```json
{"version":1,"generadoEn":"2026-12-01T21:00:00Z","fuente":"futbolenlatv.es",
 "partidos":[{"deporte":"futbol","competicion":"La Liga EA Sports","local":"Real Sociedad",
  "visitante":"Real Madrid","inicio":"2026-12-02T18:00:00Z","horaConfirmada":true,
  "canales":["M+ LALIGA","Movistar Plus+"],"fuente":"futbolenlatv.es","generadoEn":"..."}]}
```

`visitante` es `null` en eventos únicos (carrera, etapa); entonces `local` lleva el nombre del evento. `horaConfirmada:false` = la fuente dice «por determinar» (inicio a las 00:00 locales de ese día). `deporte`: futbol, baloncesto, tenis, motociclismo, automovilismo, ciclismo, balonmano, combate. `canales: []` = aún sin cadena confirmada.

## Uso de la fuente y límites (leer)

- **futbolenlatv.es no publica licencia ni API.** Alejandro asume el uso de esta fuente tal cual; **si el sitio lo pide, se retira** (borrar el workflow y la rama `gh-pages`).
- Se respeta `robots.txt` (el generador comprueba cada URL) y se piden ~17 páginas por pasada, con 4 s de pausa, User-Agent claro y caché de 3 h. La portada y `/competicion/*` están permitidas; `/fecha`, `/partido`, `/mes`, `/agenda` y `/baloncesto`, `/tenis`, `/motociclismo`... (raíz) están vetadas y **no se usan**. Se usa `/deporte/<x>`, que robots.txt no veta; es una lectura literal: si el sitio quisiera vetarlo también, quitar esas fuentes de `FUENTES`.
- Su **widget** (`widgets.futbolenlatv.com`) es gratuito y de uso libre para webs, pero solo muestra hoy y mañana y pide el enlace «by www.futbolenlatv.es» (el widget lo trae en el pie). Se descarta como fuente por la cobertura; sirve de respaldo de hoy/mañana. **Atribución recomendada en la app: «Fuente: futbolenlatv.es».**
- Cobertura futura real: el fútbol con canal confirmado es denso ~14 días; más allá, solo lo que ya tiene cadena (jornadas de LaLiga/Segunda/Champions asignadas). Otros deportes llegan a meses vista (MotoGP, F1, ciclismo) o a la temporada (NBA, ACB).
- Horas de `/deporte/*`: hora de Madrid en la página, convertida a UTC con la regla de la UE.
- Los nombres de canal se limpian («DAZN (Ver en directo)» → «DAZN», sin «(M54 O110)»). Se omiten «Sin TV» y «Canal por confirmar».
- Solo uso personal, sin ánimo de lucro. Otras fuentes consideradas: iptv-org/epg (licencia Unlicense; `movistarplus.es`, `dazn.com`, `orangetv.orange.es`, `programacion-tv.elpais.com`) como respaldo, no implementado.

## Parche para la app

`parche-app.patch` (aplicar con `git apply --ignore-whitespace`; el repo tiene CRLF): lee `guia.json` primero y, si falla o viene vacío, cae a la portada; mantiene la caché de 12 h; arregla también que el parser viejo perdía los canales sin enlace (M+ LaLiga...). Falta poner la URL real de Pages en `GUIA_URL`.

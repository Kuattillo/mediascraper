# Mediascraper

Autoclasificador y scraper de bibliotecas multimedia para **Plex** y **Jellyfin**.
Detecta películas, series, documentales, anime y música en varias ubicaciones de red,
las identifica contra TMDB / IMDb / TVDB y deja cada título en su carpeta oficial,
con metadatos, carátulas y tema musical.

> No borra nada. No renombra nada sin que se lo pidas.

![Biblioteca](docs/biblioteca.png)

## Documentación

- **[Manual de uso](MANUAL.md)** — cada pantalla, el flujo completo y resolución de problemas.

## Qué hace

- **Escanea** varias raíces (NFS, SMB, discos locales) y detecta altas, cambios y bajas.
- **Identifica** con una cadena de fuentes: metadatos locales → IMDb (OMDb) → TVDB → TMDB → TVmaze.
  - Si otro programa ya scrapeó el título (`.plexmatch`, `tvshow.nfo`, `movie.nfo`), **se confía en sus ids**
    en lugar de volver a adivinar.
- **Ordena** con la estructura que Plex y Jellyfin entienden:
  ```
  Película (2024)/Película (2024).mkv
  Serie (2023)/Season 01/Serie - S01E01 - Título del episodio.mkv
  Serie (2023)/Specials/Serie - S00E01.mkv
  Artista/Álbum (1991)/01 - Tema.flac
  ```
- **Escribe** `movie.nfo`, `tvshow.nfo`, NFO por episodio, `poster.jpg`, `fanart.jpg`,
  `landscape.jpg`, `clearlogo.png`, `banner.jpg`, `extrafanart/` y `theme.mp3`.
- **NFO completo**: colección (`<set>`), certificación por edad, tagline, país, estudio,
  edición (*Director's Cut*) y tráiler.
- **Informes**: duplicados con comparación de calidad e inventario exportable en CSV o HTML.
- **Avisa a Plex y Jellyfin** al terminar, para que refresquen la biblioteca.
- **Artwork en español** primero, inglés como respaldo, con selector manual entre TMDB,
  Fanart.tv y TVDB.
- **Biblioteca visual** con carátulas, buscador, abecedario y ficha completa por título
  (reparto con fotos, equipo, temporadas y estado de cada episodio).
- **Tareas** con progreso en directo, ejecución inmediata o en cola, y cancelación.
- **Revisión asistida**: lo pendiente agrupado por título, con asignación de temporada en
  bloque, renumeración, inferencia por numeración absoluta y exclusión por título.
- **Series incompletas** e **integridad de ficheros** (`ffprobe`), con informes guardados.
- **Espacio y calidad** por biblioteca, **búsqueda por reparto o género** y **deshacer por sesión**.
- **Subtítulos en español** desde OpenSubtitles y **avisos por Apprise** al terminar tareas largas.

## Seguridad de los datos

- **Nunca borra** un fichero multimedia.
- **Nunca sobrescribe**: si el destino existe, el fichero se queda donde está y se marca
  `conflict`; si el título ya está en esa biblioteca, se marca `duplicate`.
- Si el destino cae en otro volumen, **copia y conserva el original**.
- **El renombrado nunca es automático**: se ejecuta solo desde un botón, con alcance global,
  por ubicación, por título o por selección.
- Cada ubicación puede marcarse como **«No renombrar»**: allí solo se escriben metadatos.
- Todo movimiento queda en el registro (`ops` + `journal.jsonl`) y se puede **deshacer**.

## Instalación rápida (imagen publicada)

No hace falta compilar ni clonar el código: la imagen se publica en GitHub Container Registry
en cada cambio de `main` y en cada etiqueta de versión.

```bash
curl -O https://raw.githubusercontent.com/Kuattillo/mediascraper/main/docker-compose.prod.yml
curl -O https://raw.githubusercontent.com/Kuattillo/mediascraper/main/.env.example
mv .env.example .env      # revisa PUID/PGID/TZ y las rutas
docker compose -f docker-compose.prod.yml up -d
```

```yaml
services:
  mediascraper:
    image: ghcr.io/kuattillo/mediascraper:latest   # o :1.0.0 para fijar versión
    pull_policy: always
    network_mode: host
    volumes:
      - ./data:/data
      - /mnt/peliculas:/mnt/peliculas
      - /mnt/series:/mnt/series
    restart: always
```

La imagen es multi-arquitectura (`linux/amd64` y `linux/arm64`), lleva `HEALTHCHECK` y las
etiquetas OCI de origen, así que **Dockhand, Portainer, Watchtower o Komodo** detectan las
actualizaciones y pueden redesplegar el stack sin tocar nada.

Para actualizar a mano:

```bash
docker compose -f docker-compose.prod.yml pull
docker compose -f docker-compose.prod.yml up -d
```

## Instalación desde el código

```bash
git clone https://github.com/Kuattillo/mediascraper.git
cd mediascraper
cp .env.example .env      # revisa PUID/PGID/TZ y las rutas
docker compose up -d --build
```

La interfaz queda en `http://IP-DEL-SERVIDOR:8890`.

### compose.yaml de ejemplo (compilando en local)

```yaml
services:
  mediascraper:
    build: .
    image: mediascraper:1.0.0
    container_name: mediascraper
    network_mode: host          # uvicorn escucha en 8890
    environment:
      - PUID=${PUID}
      - PGID=${PGID}
      - TZ=${TZ}
      - MC_LANG=${MC_LANG:-es-ES}
      - MC_FALLBACK_LANG=${MC_FALLBACK_LANG:-en-US}
      - MC_SCAN_INTERVAL=${MC_SCAN_INTERVAL:-1800}
      - MC_AUTH=${MC_AUTH:-}    # "usuario:contraseña" para proteger la UI
    volumes:
      - ./data:/data           # base de datos, registro y ajustes
      - /mnt/peliculas:/mnt/peliculas
      - /mnt/series:/mnt/series
    restart: always
    user: "${PUID}:${PGID}"
```

`.env.example`:

```dotenv
PUID=1000
PGID=1000
TZ=Europe/Madrid
MC_LANG=es-ES
MC_SCAN_INTERVAL=1800
MC_AUTH=
```

Las bibliotecas se declaran después en **Ajustes → Bibliotecas**, indicando ruta, tipo
(`movie`, `series`, `music`) y si el contenido es **infantil o de adultos**.

## Claves de API

Todas son gratuitas. Se pegan en **Ajustes → Claves de API** (quedan en la base de datos)
o se pasan por entorno como `MC_<NOMBRE>_KEY`.

| Servicio | Para qué | Dónde se obtiene |
|---|---|---|
| **TMDB** | Películas, series, reparto, arte en español | https://www.themoviedb.org/settings/api → *API Key (v3 auth)* |
| **TVDB** | Series, títulos y sinopsis en español | https://thetvdb.com/api-information/signup |
| **Fanart.tv** | Logos y fondos adicionales | https://fanart.tv/get-an-api-key/ |
| **OMDb** | Puente con IMDb (miniseries, títulos que TMDB no tiene) | https://www.omdbapi.com/apikey.aspx |
| **OpenSubtitles** (opcional) | Descargar subtítulos en español (necesita usuario y contraseña para descargar) | https://www.opensubtitles.com/es/consumers |
| **Jellyfin** (opcional) | Refrescar la biblioteca tras scrapear | Panel de Jellyfin → Administración → API Keys |
| **Plex** (opcional) | Refrescar la biblioteca tras scrapear | Plex → Ajustes → *Mostrar avanzado* → `X-Plex-Token` (también en la URL de un elemento) |

Plex y Jellyfin se configuran en **Ajustes → Servidores multimedia**, y puedes añadir **varias
instancias de cada uno**. Cada una se prueba antes de guardarse.

Cada clave se **verifica al guardarla**: si el servicio no responde, no se guarda y se te dice
por qué.

Sin TMDB la aplicación funciona en modo degradado: series por TVDB/TVmaze y música por
MusicBrainz, pero sin películas ni reparto.

## Cómo se usa

1. **Bibliotecas** → añade tus rutas, tipo de contenido y audiencia.
2. **Escanear** → indexa los ficheros. **Analizar** → los identifica.
3. **Calcular plan** → propone destino para cada fichero.
4. Revisa en **Biblioteca** (carátulas, ficha, reparto) y corrige lo que haga falta.
5. Cuando estés conforme, **Renombrar…** con el alcance que elijas.

El planificador automático (cada 30 min) solo escanea, identifica y planifica: **nunca
renombra**.

## Reanálisis y correcciones

- `POST /api/run` con `{"steps":["match","plan"]}` reprocesa pendientes.
- `POST /api/reset` con `{"what":"planned"}` desplanifica, con `{"what":"queue"}` vacía la cola.
- La ficha de cada título permite **Refrescar datos**, **Re-identificar** (buscador de
  candidatos) e **Ignorar título**.

## API

| Método | Ruta | Uso |
|---|---|---|
| GET | `/api/status` | estado, contadores, claves, bibliotecas |
| GET | `/api/library` | rejilla (`kind`, `lib`, `audience`, `missing`, `q`) |
| GET | `/api/title/{id}` | ficha completa con reparto y episodios |
| POST | `/api/run` | lanza `scan`/`match`/`plan` (+`queue`) |
| POST | `/api/apply` | renombra (`all`, `library`, `audience`, `titles`) |
| POST | `/api/episodes/scrape` | metadatos de episodios concretos |
| GET | `/api/artwork/pending` | carpetas con arte incompleto |
| POST | `/api/artwork/fetch` | descarga el arte que falte |
| GET | `/api/jobs` | tareas en curso, progreso y cancelación |
| GET | `/api/play/{id}` | streaming con `Range` (para vista previa) |
| GET | `/api/duplicates` | duplicados con comparación de calidad |
| GET | `/api/review` | pendiente agrupado por título |
| POST | `/api/review/season` | asignar temporada a un lote |
| GET | `/api/gaps` | series incompletas |
| GET | `/api/stats/libraries` | espacio y calidad por biblioteca |
| POST | `/api/subtitles` | descargar subtítulos en español |
| GET | `/api/export` | inventario en CSV o HTML |

## Identificación: orden de fuentes

```
metadatos locales (.plexmatch / tvshow.nfo / movie.nfo)
      ↓ si no hay
IMDb  (OMDb: título → imdbID → TMDB por imdb_id)
      ↓
TVDB  (búsqueda en español)
      ↓
TMDB / TVmaze
      ↓
MusicBrainz (música)
```

Los nombres de fichero se interpretan de forma tolerante: `S01E02`, `T03E05`, `1x02`,
`Capítulo 7`, carpetas `S01`, `Temporada 3`, `3ª Temporada`, `Show S04`, y como último
recurso el número inicial del fichero o su posición entre los no numerados.

## Estructura

```
app/
  config.py     ajustes, esquema SQLite, bibliotecas
  parse.py      parser de nombres de release
  template.py   plantillas de renombrado y tokens
  providers.py  TMDB, IMDb/OMDb, TVDB, Fanart, MusicBrainz, TVmaze, AniList
  localmeta.py  lectura de .plexmatch / NFO de otros scrapers
  scan.py       recorrido de bibliotecas
  match.py      identificación y caché
  plan.py       rutas destino
  apply.py      mover/renombrar, NFO, artwork, journal, undo
  theme.py      theme.mp3
  artwork.py    propuestas de carátulas
  jobs.py       tareas concurrentes con cancelación
  main.py       API FastAPI + planificador
  static/       interfaz web
```

## Temas

La interfaz usa el mismo sistema de diseño que otros proyectos del autor:
**claro / oscuro / OLED** y 11 colores de acento, guardados en `localStorage`.

## Publicación de cambios

El repositorio se mantiene desde una clave SSH de despliegue con permiso de escritura
(*Settings → Deploy keys → Allow write access*). No depende de tokens personales ni de la
doble verificación de la cuenta.

## Contacto

¿Dudas, fallos o sugerencias? Escríbeme por cualquiera de estas vías:

[![Telegram](https://img.shields.io/badge/Telegram-%40Kuatto-26A5E4?logo=telegram&logoColor=white)](https://t.me/Kuatto)
[![Email](https://img.shields.io/badge/Email-kuatto%40gmail.com-EA4335?logo=gmail&logoColor=white)](mailto:kuatto@gmail.com)

## Créditos

Este proyecto ha sido **desarrollado mediante Hermes Agent y DeepSeek** siguiendo la metodología
*Vibe Coding*: el autor describe el comportamiento deseado y el agente escribe, prueba y despliega
el código, con revisión humana en cada paso.

El sistema de atmósferas visuales (Aurora, Cine ámbar, Seda, Obsidiana, Medianoche, Esmeralda…) y
el lenguaje de cristal esmerilado están portados del proyecto **Pulse Core**.

## Licencia

MIT. Ver [LICENSE](LICENSE).

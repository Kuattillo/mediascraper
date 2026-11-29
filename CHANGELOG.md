# Cambios

## 1.2.0 — 2026-11-29

### Metadatos
- **Colecciones**: se lee `belongs_to_collection` de TMDB y se escribe `<set>` en el NFO.
- **NFO completo**: tagline, certificación por edad, país, estudio, edición y tráiler.
- **Ediciones**: detecta *Director's Cut*, *Extended*, *Uncut*, *Remastered* en el nombre y lo refleja en el NFO.
- **Extrafanart y landscape**: `landscape.jpg` y `extrafanart/fanartN.jpg` para la ficha de Jellyfin.
- **Numeración absoluta**: convierte `12` a `T2E02` usando los recuentos de episodios de TMDB.

### Biblioteca
- **Duplicados con calidad**: informe por título con resolución, fuente, códec y tamaño, más una recomendación de cuál conservar (no se toca nada).
- **Informe exportable**: inventario completo en CSV o HTML.
- **Tráilers** (opcional): descarga el tráiler de YouTube como `Nombre-trailer.mp4`.

### Integración
- **Aviso a Plex y Jellyfin** al terminar de scrapear, para que refresquen la biblioteca.
- **Validación de claves**: al guardar cada API key se prueba contra su servicio y solo se guarda si responde.

### Interfaz
- Nombres más claros: Identificar, Planificar, Procesar ubicación, Pendientes, Historial, Quitar plan, Excluir título.
- Ajustes con Plex (URL y token), tráilers y cookies de YouTube.

## 1.1.0 — 2026-11-29

### Distribución
- Imagen publicada en GitHub Container Registry: `ghcr.io/kuattillo/mediascraper`.
- `docker-compose.prod.yml` para desplegar sin compilar, con `pull_policy: always`.
- Construcción automática multi-arquitectura (amd64/arm64) en cada push a `main` y en cada tag.
- `HEALTHCHECK` y etiquetas OCI para que Dockhand, Portainer o Watchtower detecten versiones nuevas.
- Manual de uso (`MANUAL.md`) y capturas en `docs/`.

## 1.0.0 — 2026-11-29

Primera versión pública.

### Identificación
- Cadena de fuentes: metadatos locales (`.plexmatch`, `tvshow.nfo`, `movie.nfo`) → IMDb vía OMDb → TVDB → TMDB → TVmaze.
- Artwork en español con respaldo en inglés (TMDB, Fanart.tv, TVDB) y selector manual.
- Parser tolerante: `S01E02`, `T03E05`, `1x02`, `Capítulo 7`, carpetas `S01` / `Temporada 3` / `3ª Temporada` / `Show S04`,
  y orden por número inicial o posición para ficheros sin numerar.
- Puntuación por cobertura de longitud: evita falsos positivos por subcadena.

### Organización
- Estructura Plex/Jellyfin con `Season NN` y `Specials`.
- `movie.nfo`, `tvshow.nfo`, NFO por episodio, `poster.jpg`, `fanart.jpg`, `clearlogo.png`, `banner.jpg`, `theme.mp3`.
- Plantillas de renombrado editables con tokens (`{title}`, `{year}`, `{resolution}`, `{source}`, `{vcodec}`, `{acodec}`, `{lang}`…).

### Seguridad
- Nunca borra ni sobrescribe: `conflict` y `duplicate` quedan intactos.
- El renombrado es siempre manual, con alcance global, por ubicación, por título o por selección.
- Ubicaciones marcables como «No renombrar» (solo metadatos).
- Registro de operaciones con deshacer.

### Interfaz
- Biblioteca visual con carátulas, buscador, abecedario y ficha con reparto, equipo y estado por episodio.
- Tareas concurrentes con progreso en directo y cancelación.
- Temas claro / oscuro / OLED y 11 acentos.
